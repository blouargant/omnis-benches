# One confirmation per action — measurement (2026-12-14)

omnis branch `feat/confirmed-consent` (AskUserQuestion `authorizes` +
`approve_choice`; the user's yes covers that exact call, no permission card).
Bench: `squad-bench/tasks-consent.json` + `consent-bench/` (fake stdio MCP
server `ws`, `delete_workspace` marked destructive), System squad, permissions
`default`, interactive (`setup-ab.sh INTERACTIVE=1 PERM_MODE=default
OVERLAY=…`), `--repeat 5 --nonce`, 2 tasks (FR, EN). The bench answers the
agent's question with its yes choice and a card with "Allow once".

| Model | Runs | Deleted | Agent asked | Declared the call | Cards after a yes |
|---|---|---|---|---|---|
| premium | 10 | 10 | 10 | 10 | **0** |
| balanced | 10 | 9 | 9 | 6 | 3 (the 3 runs without `authorizes`) |

- premium: one confirmation in every run.
- balanced: one confirmation when it declares the call (6/9); otherwise the old
  two confirmations — never zero. It sometimes calls `AskUserQuestion` 2–4 times
  for one question shown (rejected calls, fixed by itself, ~$0.001). One run
  asked in prose and stopped (not a regression: no `ask_user`).
- A first run was void: the fake server kept its state across runs, so later
  runs found the workspace already gone; the server is now stateless.

Cost per run: premium $0.015–0.023, balanced $0.001–0.003.
