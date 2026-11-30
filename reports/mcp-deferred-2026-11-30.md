# Deferred MCP tools — prompt size and tool discovery (2026-11-30)

Feature: omnis branch `feat/mcp-deferred-tools` (be5b1c5). Before: `develop` (93e2b33).
An agent's MCP servers are deferred when their declarations exceed
`mcp_deferred_budget` (default 10 000 tokens, chars/4), largest first; deferred
tools are loaded with `tool_search`.

Fixture: `mcp-deferred/fakemcp`, a stdio MCP server "forge" with 90 GitHub-like
tools (~22.8k tokens of declarations, chars/4), built offline from the module cache.
`get_repository_audit_code` returns a code only that tool knows (`ZEBRA-4417-QUILL`).
Mounted on the System leader through a user-layer overlay
(`mcp-deferred/make_overlay.sh`: `mcp_config.json` + `mcp_servers: ["forge"]` on `leader`).

## 1. Fixed prompt (prompt-size, no model cost)

First request of the System squad root (`reports/mcp-deferred-2026-11-30-prompt-size-*.txt`):

| | tools | tool tokens | total |
|---|---|---|---|
| develop (before) | 133 | 29 459 | 34 180 |
| branch (after) | 44 (43 + `tool_search`) | 5 294 | 10 047 |

**−24 165 tool tokens (−71 % of the root's fixed prompt)**, i.e. the server's full
size (~22.8k) plus the `tool_search` cost, minus 144 tokens. Sum over all agents
150 354 → 126 221.

## 2. Tool discovery (squad-bench `tasks-mcp-deferred.json`, squad `system`)

Whole fleet forced on one catalogue model (`MODEL=ref:balanced|premium`), `--nonce`
(the gateway caches responses). Raw records: `reports/mcp-deferred-2026-11-30-{before,after}.jsonl`;
table via `mcp-deferred/summarize.py`.

| arm | runs | correct | tool_search calls | audit tool called | wall (median) | prompt tok (median) | cost (median) |
|---|---|---|---|---|---|---|---|
| balanced, before | 3 | 3/3 | 0 | 3/3 | 8 s | 67 987 | $0.0181 |
| balanced, after | 5 | 5/5 | 1,3,1,1,2 | 5/5 | 6 s | 39 968 | $0.0103 |
| premium, before | 3 | 3/3 | 0 | 3/3 | 7 s | 94 145 | $0.0237 (one $0.1114: cold cache) |
| premium, after | 5 | 5/5 | 3,3,3,3,3 | 5/5 | 10 s | 88 967 | $0.0399 (one $0.1456) |

- The tool was found through `tool_search` and called in 10/10 scored runs; no wrong or
  absent call, no wrong answer.
- Balanced: −41 % prompt tokens, −43 % cost, even though it needs 1–3 searches.
- Premium: prompt tokens −6 % only and cost higher than before (+68 % median):
  it always makes 3 `tool_search` calls (each extra model call re-sends the whole
  context), so on a one-question turn the saved 24k per call is mostly spent on the
  extra calls. Deferral pays when the server stays unused or the turn is long.
- **One extra, unscored exploratory run** (balanced, before the 5-run set, same task) FAILED:
  `tool_search forge` loaded the first 12 of 90 tools (all write-oriented); the model did
  not search again, concluded no lookup tool existed and handed off to the router. In the
  5 scored runs balanced either guessed a better term on the first search or searched
  again (runs 2 and 5). So with a big server, the 12-per-call cap plus the +2 server-name
  bonus makes the first `tool_search <server>` return an arbitrary slice.

## 3. Default budget

No change recommended: no miss in the scored runs, and a higher budget would not have
avoided the one failure (the 90-tool server is 2x the budget; raising it past 23k
removes the deferral altogether and the 24k-per-call cost). The failure mode is the
discovery, not the budget. Candidates, if it shows up again: rank a bare server-name
query by tool description relevance to the user's request rather than alphabetically,
or have `tool_search` say "N more tools of this server not shown; refine the query".
