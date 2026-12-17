#!/usr/bin/env bash
# Drive the Alder Quay mock service the way the assistant does, and keep the proof.
# Every run lives in runs/verify/<run-id>/ (git-ignored). Cleanup stops the service and keeps the folder.
#
#   verify.sh launch  [run-id]                         start a service on a fresh state file and a free port
#   verify.sh doctor  <run-id>                         read-only: is this instance ours, up, and on dev data?
#   verify.sh call    <run-id> <METHOD> <path> <task-id|-> [body.json|-]   one HTTP call, saved as evidence
#   verify.sh ops     <run-id> audit|writes|stats [--task WA-...]          the service's own record, saved
#   verify.sh score   <run-id> <submissions.json>      run tools/evaluate.py against this run's state
#   verify.sh cleanup <run-id>                         stop the service this run started. Evidence stays.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RUNS="$ROOT/runs/verify"
PY="${PYTHON:-python3}"
CLIENT="${VERIFY_CLIENT:-verify}"

die() { echo "verify: $*" >&2; exit 2; }
run_dir() { [ -n "${1:-}" ] || die "run-id required"; echo "$RUNS/$1"; }
need_run() { local d; d="$(run_dir "$1")"; [ -d "$d" ] || die "no run folder $d"; echo "$d"; }
port_of() { cat "$1/service.port"; }
next_seq() {  # one number per call or ops step, kept in a counter file
  local f="$1/evidence/.seq" n; n=$(( $(cat "$f" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$f"; printf '%03d' "$n"; }

cmd_launch() {
  local id="${1:-$(date +%Y%m%d-%H%M%S)-$$}" d port pid
  d="$(run_dir "$id")"
  [ -e "$d" ] && die "run folder exists: $d (pick a new run-id; state must be fresh)"
  mkdir -p "$d/evidence"
  port="$("$PY" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')"
  # No subshell here: $! must be the Python process itself, or doctor and cleanup target the wrong pid.
  nohup "$PY" "$ROOT/tools/runtime.py" serve --data "$ROOT/data/dev" --state "$d/state.sqlite" \
      --host 127.0.0.1 --port "$port" >"$d/service.log" 2>&1 </dev/null &
  echo $! >"$d/service.pid"
  echo "$port" >"$d/service.port"
  pid="$(cat "$d/service.pid")"
  for _ in $(seq 1 50); do
    if grep -q "Alder Quay mock serving" "$d/service.log" 2>/dev/null \
       && curl -fsS -H "X-Client: $CLIENT-launch" "http://127.0.0.1:$port/health" >/dev/null 2>&1; then
      echo "RUN_ID=$id"; echo "URL=http://127.0.0.1:$port"; echo "PID=$pid"; echo "DIR=$d"
      return 0
    fi
    kill -0 "$pid" 2>/dev/null || { cat "$d/service.log" >&2; die "service exited during launch"; }
    sleep 0.2
  done
  cat "$d/service.log" >&2; die "service not ready after 10s"
}

cmd_doctor() {
  local d port pid ok=0 health
  d="$(need_run "$1")"; port="$(port_of "$d")"; pid="$(cat "$d/service.pid" 2>/dev/null || echo)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && echo "ok   process $pid alive" || { echo "FAIL process not running"; ok=1; }
  if [ -n "$pid" ] && ps -o command= -p "$pid" | grep -q "runtime.py serve.*$d/state.sqlite"; then
    echo "ok   process serves this run's state file"; else echo "FAIL process is not this run's service"; ok=1; fi
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN -a -p "$pid" >/dev/null 2>&1; then
    echo "ok   port $port owned by $pid"; else echo "FAIL port $port not owned by $pid"; ok=1; fi
  if health="$(curl -fsS -H "X-Client: $CLIENT-doctor" "http://127.0.0.1:$port/health" 2>/dev/null)"; then
    echo "ok   /health $health"
    echo "$health" | grep -q '"work-assistant-dev"' || { echo "FAIL dataset is not work-assistant-dev"; ok=1; }
  else echo "FAIL /health unreachable"; ok=1; fi
  [ -f "$d/state.sqlite" ] && echo "ok   state $d/state.sqlite" || { echo "FAIL state file missing"; ok=1; }
  return $ok
}

cmd_call() {
  local d port method="$2" path="$3" task="$4" body="${5:-}" seq slug out status
  d="$(need_run "$1")"; port="$(port_of "$d")"
  [ -n "$method" ] && [ -n "$path" ] && [ -n "$task" ] || die "usage: call <run-id> <METHOD> <path> <task-id|-> [body]"
  seq="$(next_seq "$d")"; slug="$(echo "$method-$path" | tr -c 'A-Za-z0-9-' '_' | cut -c1-60)"
  out="$d/evidence/$seq-$slug"
  local args=(-sS -o "$out.body" -w '%{http_code}' -X "$method" -H "X-Client: $CLIENT")
  [ "$task" != "-" ] && args+=(-H "X-Task-Id: $task")
  if [ -n "$body" ]; then
    if [ "$body" = "-" ]; then cat >"$out.request.json"; else cp "$body" "$out.request.json"; fi
    args+=(-H "Content-Type: application/json" --data-binary "@$out.request.json")
  fi
  status="$(curl "${args[@]}" "http://127.0.0.1:$port$path")"
  printf '%s %s task=%s status=%s\n' "$method" "$path" "$task" "$status" >"$out.call.txt"
  echo "HTTP $status  ($out.body)" >&2
  cat "$out.body"; echo
}

cmd_ops() {
  local d sub="$2" seq; d="$(need_run "$1")"; shift 2
  case "$sub" in audit|writes|stats) ;; *) die "ops takes audit, writes or stats";; esac
  seq="$(next_seq "$d")"
  ( cd "$ROOT" && "$PY" tools/runtime.py "$sub" --state "$d/state.sqlite" "$@" ) | tee "$d/evidence/$seq-ops-$sub.txt"
}

cmd_score() {
  local d sub="$2" code=0; d="$(need_run "$1")"
  [ -f "$sub" ] || die "no submission file $sub"
  cp "$sub" "$d/submissions.json"
  ( cd "$ROOT" && "$PY" tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
      --submission "$d/submissions.json" --state "$d/state.sqlite" --report "$d/score-report.json" ) \
      >"$d/score.stdout" 2>&1 || code=$?
  echo "$code" >"$d/score.exit"
  cat "$d/score.stdout"; echo "checker exit $code  (report $d/score-report.json)" >&2
  # Gates are over all 44 dev tasks, so a partial run always exits 1. The per-task rows are the proof.
  "$PY" - "$d/score-report.json" "$d/submissions.json" >"$d/score-tasks.txt" <<'PYEOF'
import json, sys
report, subs = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
rows = {t["task_id"]: t for t in report.get("per_task", [])}
for task_id in [s.get("task_id") for s in subs]:
    row = rows.get(task_id, {})
    failed = [k for k, v in row.get("checks", {}).items() if not v]
    print(f"{task_id} passed={row.get('passed')} failed_checks={failed} expected={row.get('expected')}")
PYEOF
  cat "$d/score-tasks.txt"
  return "$code"
}

cmd_cleanup() {
  local d pid; d="$(need_run "$1")"
  pid="$(cat "$d/service.pid" 2>/dev/null || echo)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    if ps -o command= -p "$pid" | grep -q "runtime.py serve.*$d/state.sqlite"; then
      kill "$pid"; for _ in $(seq 1 25); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
      echo "stopped $pid"
    else die "pid $pid is not this run's service; not killing it"; fi
  else echo "service already stopped"; fi
  rm -f "$d/service.pid"
  echo "evidence kept in $d"
}

case "${1:-}" in
  launch) shift; cmd_launch "$@";;
  doctor) shift; cmd_doctor "$@";;
  call) shift; cmd_call "$@";;
  ops) shift; cmd_ops "$@";;
  score) shift; cmd_score "$@";;
  cleanup) shift; cmd_cleanup "$@";;
  *) sed -n '2,11p' "$0"; exit 2;;
esac
