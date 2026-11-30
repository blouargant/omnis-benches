#!/usr/bin/env bash
# Build the user-layer overlay that mounts the fake "forge" MCP server (90
# tools) on the System leader: make_overlay.sh OUT_DIR   (builds fakemcp too).
# The overlay is a $HOME/.omnis-shaped dir: mcp_config.json + a leader overlay.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "${1:?out dir}" && cd "$1" && pwd)
if [ ! -x "$HERE/fakemcp/fakemcp" ]; then
  # No network: every version must resolve from the module cache.
  (cd "$HERE/fakemcp" && GOPROXY=off GOFLAGS=-mod=mod go build -o fakemcp .)
fi
mkdir -p "$OUT/registry/agents/leader"
python3 - "$OUT" "$HERE/fakemcp/fakemcp" <<'PY'
import json, sys
out, bin_ = sys.argv[1:]
json.dump({"servers": {"forge": {"command": bin_}}}, open(f"{out}/mcp_config.json", "w"), indent=1)
json.dump({"mcp_servers": ["forge"]}, open(f"{out}/registry/agents/leader/agent.json", "w"), indent=1)
PY
echo "$OUT"
