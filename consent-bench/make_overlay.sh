#!/usr/bin/env bash
# User-layer overlay mounting the fake "ws" MCP server (workspaces, one
# destructive tool) on the System leader: make_overlay.sh OUT_DIR
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(mkdir -p "${1:?out dir}" && cd "$1" && pwd)
mkdir -p "$OUT/registry/agents/leader"
python3 - "$OUT" "$HERE/fake_ws_mcp.py" <<'PY'
import json, sys
out, srv = sys.argv[1:]
json.dump({"servers": {"ws": {"command": "python3", "args": ["-I", srv]}}}, open(f"{out}/mcp_config.json", "w"), indent=1)
json.dump({"mcp_servers": ["ws"]}, open(f"{out}/registry/agents/leader/agent.json", "w"), indent=1)
PY
echo "$OUT"
