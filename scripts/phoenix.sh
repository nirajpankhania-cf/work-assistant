#!/bin/sh
# Opens the dashboard for traces on this machine (ARCHITECTURE.md §7.2, D-90).
set -eu

case "${1:-}" in
-h | --help)
  cat <<'HELP'
Usage: scripts/phoenix.sh [port] [gRPC port]      Default: 6006 4317

Starts Phoenix at http://127.0.0.1:6006 until Ctrl-C. Then send it a finished run from a second terminal:
  uv run assistant trace replay --out <the output folder of the run>

The first start downloads Phoenix, which takes about 650 MB on disk. Later starts need no network.
Only this machine can reach it, it has no login, and it is told to call nothing on the internet.
Its data stays in .state/phoenix. Delete that folder to start with an empty dashboard.
HELP
  exit 0
  ;;
esac

data="$(cd "$(dirname "$0")/.." && pwd -P)/.state/phoenix"
mkdir -p "$data"
cd "$data" # so that it finds no .env and no project of ours

version=23.5.0
tool="--python 3.12 --from arize-phoenix==$version"

# `env -i`: Phoenix gets these settings and none of ours, so no endpoint, key or proxy.
set -- env -i HOME="$HOME" PATH="$PATH" \
  PHOENIX_WORKING_DIR="$data" \
  PHOENIX_HOST=127.0.0.1 PHOENIX_PORT="${1:-6006}" PHOENIX_GRPC_PORT="${2:-4317}" \
  PHOENIX_TELEMETRY_ENABLED=false PHOENIX_ALLOW_EXTERNAL_RESOURCES=false PHOENIX_DISABLE_AGENT_ASSISTANT=true \
  uvx

# Without `--offline`, uvx asks pypi.org at a start even when everything is here. So first ask it what is here.
offline=--offline
failed=0
said="$("$@" --offline $tool python -V 2>&1)" || failed=$?
if [ "$failed" -ne 0 ]; then
  case "$said" in
  *"network was disabled"* | *"Network connectivity is disabled"* | *"offline mode"*)
    offline=
    echo "Phoenix $version is not on this machine yet. Downloading it, about 650 MB on disk."
    ;;
  *)
    echo "$said" >&2
    exit "$failed"
    ;;
  esac
fi
exec "$@" $offline $tool phoenix serve
