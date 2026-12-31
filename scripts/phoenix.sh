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

# `env -i`: Phoenix gets these settings and none of ours, so no endpoint, key or proxy.
exec env -i HOME="$HOME" PATH="$PATH" \
  PHOENIX_WORKING_DIR="$data" \
  PHOENIX_HOST=127.0.0.1 PHOENIX_PORT="${1:-6006}" PHOENIX_GRPC_PORT="${2:-4317}" \
  PHOENIX_TELEMETRY_ENABLED=false PHOENIX_ALLOW_EXTERNAL_RESOURCES=false PHOENIX_DISABLE_AGENT_ASSISTANT=true \
  uvx --python 3.12 --from arize-phoenix==23.5.0 phoenix serve
