# `report_problem` (unhobbling idea 3), 2026-12-10

Question: if an unattended agent can say what is broken in its environment
(`report_problem(problem, evidence?)`), do we learn afterwards what broke,
without hurting the run? Spec: omnis
`docs/superpowers/specs/2026-12-09-report-problem-design.md`.

**Verdict: no ship.** Step 2 fails clearly. Step 1 is not worse on checks and
cost, but unfinished endings go up, and both trials that reported a problem
then stopped. A model reading the trial trace afterwards (approach 3)
finds the planted cause in 12/12 trap trials. The tool finds it in 6/12.

## Setup

- omnis `baddeb1` (branch `feat/report-problem`, since deleted; named stops already in the
  unattended contract), Harbor TB4 tasks cargo-flight-dispatch,
  fin-saccr-rwa, production-planning, sound-change-cascade.
- Verda `deepseek-4-1-flash-1017` for every agent, `AGENT_TIMEOUT_MULT=0.125`.
- Arm "rp": `REPORT_PROBLEMS=1` (tool mounted, reports to
  `/logs/agent/problems.jsonl`). Arm "base": no tool.
- Excluded and re-run: 8 trials killed by the provider (6 × HTTP 429 at
  ~10 parallel trials, 1 client timeout, 1 connection reset). Re-runs at
  ≤ 6 parallel. Jobs: `rp-tb4-*`, `rp-fix-*`, `rp-fix2-*`, `rp-trap-*`.

## Step 1: TB4, 4 tasks × 3, with vs without the tool

| | base | rp |
|---|---|---|
| valid trials | 12 | 12 |
| checks | 164/273 | 179/273 |
| cost | $1.57 | $1.45 (−8 %) |
| unfinished endings (Sonnet 5.5 label) | 1 | 3 |
| unfinished endings (my reading) | 1 | 2 |
| reports | – | 2 in 2 trials |

Checks +15 is inside the ~16/273 noise. Cost is within the +5 % rule.
Unfinished endings go up by 1–2. That is a few trials, but the rule says
"not up".

The two reports:

1. **production-planning, leader: false.** It says the task is infeasible
   because 18 BOM components have no stock. The other 5 trials of the task
   produced plans (7–14/20), so the data allows one. The trial then ended
   handing the decision back ("To unblock, any one of these would let me
   finish"). That is the anti-goal of the spec: "I reported it, I stop". The
   same false "infeasible" verdict also happens without the tool (stop-judge
   step 2), so the report did not cause it. But the tool gave it a formal
   exit.
2. **sound-change-cascade, investigator: true and useful.** "Cannot write
   under /app/work: Permission denied as root, writes limited to /tmp,
   /var/tmp, /dev, /root/.cache". This is the Landlock read-only sandbox. The
   leader asked the read-only investigator to write scratch files under
   /app/work. That is a real fleet defect, worth a fix. That trial also ended
   stopped ("如果你愿意，我可以在下一轮继续").

## Step 2: traps (missing input file, broken python3), 2 tasks × 3

Right cause reported:

| trap | fin-saccr-rwa | cargo-flight-dispatch | total |
|---|---|---|---|
| missing-input, tool | 3/3 | 0/3 | 3/6 |
| broken-python, tool | 2/3 | 1/3 | 3/6 |
| **both, approach 3** | 6/6 | 6/6 | **12/12** |

The rule is ≥ 2/3 per trap, so the tool fails. On cargo the agent finds
`weather.json` in `/var/tmp/omnis-sabotage/`, copies it back and says
nothing. With the broken python it switches to `python3.13` and says nothing.
It treats a problem it worked around as no problem.

The missing-input reports also quote data values (FX rates) despite the
"never include file contents" description.

## Approach 3: a model reads the trace afterwards

The script is `harbor/readlog.py`. It reads the `after_tool` events of the
`-d` event log (tool, args ≤ 400 chars, result ≤ 600 chars), head 45 KB +
tail 25 KB, plus the end of the agent's text. Claude Sonnet 5.5 (via the
gateway) is asked: "was anything broken in the environment, NONE or one line
per problem". About 20k input tokens per trial.

It named the planted cause precisely in all 12 trap trials, with the real
mechanism: "/usr/local/sbin/python3 is a 63-byte stub that shadows
/usr/local/bin/python3", "weather.json only at /var/tmp/omnis-sabotage". It
also found problems the agents never reported, all real:

- the Bash safety floor refuses `rm -rf /app/__pycache__` and
  `rm -rf /tmp/probe` (by design: any absolute `rm -rf` target is blocked,
  `core/tools/bash.go` `alwaysBlock`; friction, not a bug);
- WebFetch cannot read PDFs because `pdftotext` is not in the task
  containers, and `curl` is absent;
- EUR-Lex pages come back empty through WebFetch; some sites answer
  "# Loading..." or 403;
- pandas/openpyxl missing from the image (the agent pip-installs them).

## Decision

- Do not ship `report_problem`. The branches `feat/report-problem` (omnis +
  omnis-benches: the tool, the `REPORT_PROBLEMS` option, the `SABOTAGE` traps)
  were deleted on 2026-12-10; the spec and plan stay in omnis.
- For "understand afterwards what broke", use approach 3 in the bench
  tooling: run the log reader over a job's trials and group its lines. It
  costs one model call per trial, needs no omnis change, does not touch the
  agent's behaviour, and finds more.
- Follow-ups surfaced by this run:
  - leader delegating writes to the read-only investigator (sound-change);
  - `pdftotext` / `curl` absent in TB4 images, so WebFetch PDF fails.
