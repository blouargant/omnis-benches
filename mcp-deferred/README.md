# mcp-deferred — a 90-tool fake MCP server for measuring deferred MCP tools

- `fakemcp/` — stdio MCP server "forge" (90 GitHub-like tools, ~23k declaration tokens;
  `gen_tools.py` regenerates `tools.json`). `get_repository_audit_code` returns a code only it knows.
  Build offline: `cd fakemcp && GOPROXY=off GOFLAGS=-mod=mod go build -o fakemcp .`
  (go.mod/go.sum copied from the omnis checkout so every version resolves from the module cache).
- `make_overlay.sh OUT` — user-layer overlay mounting it on the System leader. Use it as
  `OVERLAY=OUT prompt-size/run.sh <omnis> out` (fixed prompt) or `OVERLAY=OUT MODEL=ref:balanced
  squad-bench/setup-ab.sh …` then `bench.py --tasks tasks-mcp-deferred.json --nonce`.
- `summarize.py` — one line per run of those records.

Results: `reports/mcp-deferred-2026-11-30.md`.
