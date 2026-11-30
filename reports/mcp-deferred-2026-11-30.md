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
| balanced, after | 5 | 5/5 | 1,3,1,1,2 | 5/5 | 6 s | 39 968 | $0.0109 |
| premium, before | 3 | 3/3 | 0 | 3/3 | 7 s | 94 145 | $0.0237 (one $0.1114: cold cache) |
| premium, after | 5 | 5/5 | 3,3,3,3,3 | 5/5 | 10 s | 88 967 | $0.0399 (one $0.1456) |

- The tool was found through `tool_search` and called in 10/10 scored runs; no wrong or
  absent call, no wrong answer.
- Balanced: −41 % prompt tokens, −40 % cost, even though it needs 1–3 searches.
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

## After the search fix (omnis 9da49b9)

`tool_search` changes: a server-name-only query loads nothing and lists that server's
deferred tool names; the server-name bonus only counts for keyword matches; truncated
results are named in the note. Same setup (fleet forced on one model, `--nonce`).
Raw records: `reports/mcp-deferred-2026-11-30-after-fix.jsonl` (task `mcp-audit-code`) and
`…-after-fix-server-name.jsonl` (task `mcp-audit-code-server-name`: "Use the forge MCP
server to find the audit code of acme/ledger.", added to `tasks-mcp-deferred.json` to push
a bare server-name search).

**Prompt size** (`…-prompt-size-after-fix.txt`): System root tool tokens 5 324 (44 tools)
vs 5 294 on be5b1c5 and 29 459 on develop; sum over agents 126 262. Unchanged.

**Caveat on the cost/prompt columns.** "prompt" sums cached and uncached input tokens, and
the first run of an arm often hits a cold gateway cache (premium: $0.08-0.15 vs ~$0.02-0.04
warm), which skews a median. Below, "warm" excludes runs costing more than 2x the arm's
cheapest run (cold-cache outliers); both medians are given.

| arm | runs | correct | tool_search per run | prompt median | cost median (all / warm) | wall median |
|---|---|---|---|---|---|---|
| balanced, before (develop) | 3 | 3/3 | 0,0,0 | 67 987 | $0.0181 / $0.0181 | 8 s |
| balanced, be5b1c5 | 5 | 5/5 | 1,3,1,1,2 | 39 968 | $0.0109 / $0.0109 | 6 s |
| balanced, 9da49b9 | 5 | 5/5 | 1,1,1,1,2 | 40 528 | $0.0077 / $0.0077 | 5 s |
| premium, before | 3 | 3/3 | 0,0,0 | 94 145 | $0.0237 / $0.0237 (n=2) | 7 s |
| premium, be5b1c5 | 5 | 5/5 | 3,3,3,3,3 | 88 967 | $0.0399 / $0.0364 (n=3) | 10 s |
| premium, 9da49b9 | 5 | 5/5 | 2,2,2,2,2 | 61 647 | $0.0217 / $0.0217 (n=4) | 7 s |
| balanced, 9da49b9, server-name prompt | 3 | 3/3 | 2,1,5 | 44 019 | $0.0094 / $0.0094 | 5 s |
| premium, 9da49b9, server-name prompt | 3 | 3/3 | 2,2,2 | 61 532 | $0.0218 / $0.0216 (n=2) | 6 s |

(Before-premium has one cold run at $0.1114, after-premium two at $0.0794/$0.1456.
Prompt medians are unaffected by cold runs in practice: they vary by < 1 % within an arm
except balanced be5b1c5, whose 63k runs are the 3-4 call ones.)

Findings: 15/15 correct on 9da49b9 across both prompts, the audit tool called once in every run.
Premium needs 2 searches instead of 3: prompt -35 % vs develop (and -31 % vs be5b1c5), warm cost
-8 % vs develop (was +54 % warm on be5b1c5). Balanced: prompt -40 %, cost -57 % vs develop.
The failure of the earlier exploratory run (a bare server-name search returning an arbitrary
12 tools, then giving up) did not recur in the 6 server-name runs; one balanced run needed 5
searches but found the tool. Small samples (3-5 runs), one task, one fixture.
