# Advised leader: a cheap leader with Sonnet advisors (TB4)

Date: 2026-12-14. Status: design, awaiting approval.

## Intent

Test whether a **DeepSeek leader** that holds the tools and can call three
**Sonnet 5.5 advisors** on demand reaches **Sonnet quality for less money**.
The advisors:

- **planner**: breaks the task into a plan;
- **checker** (reviewer): validates the work or a draft before the leader
  declares it done;
- **mentor**: takes over a sub-task the leader judges too hard for itself.

Success, as the user put it: "qualité Sonnet moins cher". The arm that matters
is all-Sonnet; DeepSeek alone is the floor.

## Goals, non-goals, anti-goals

- Goal: one Harbor arm set on TB4, measured with k=3, that answers "does the
  advised DeepSeek leader score like Sonnet at a clearly lower cost?", plus
  whether advice alone (A′) is enough.
- Goal: see whether and when the leader calls each advisor (counts, timing).
- Non-goal: shipping anything in omnis. Everything lives in omnis-benches
  (rule: a sub-agent is added to omnis only after it is measured).
- Non-goal: GAIA or coding benches (second bench, GAIA, only if TB4 is
  conclusive).
- Anti-goal: an arm comparison where the arms differ in anything but the
  leader's model and the advisors (same instruction, tools, task set, k,
  time window).
- Anti-goal: a verdict read off noise. The decision rule is fixed before the
  runs (below).

## What exists (grounding)

- `harbor/run.sh` + `harbor/make_sysconf.py` build an omnis system layer per
  run; `TIERED=1` keeps per-agent `model_ref`s and `omnis_harbor/usage.py`
  already prices each agent at its own model (`agent_prices`,
  `cost_by_agent`).
- `PROVIDER_URL` / `PROVIDER_KEY_VAR` point the bench provider at Verda;
  `JUDGE_URL` / `JUDGE_KEY_VAR` already give a second model its own provider
  (env-var names in `models.json`, values from the host env only). The advisor
  provider follows the same pattern.
- The TB4 set used in recent studies: `cargo-flight-dispatch`,
  `fin-saccr-rwa`, `production-planning`, `sound-change-cascade` (273 checks
  at k=3; `music-harmony` excluded on the user's request). DeepSeek 4.1 Flash
  on Verda scored 180–196/273 for $0.8–1.1 per arm there.
- Known risk: weak leaders rarely delegate unprompted (`balanced` 1/25 before
  a `turn_reminder`; the `premium` coder never delegated in 18 TB trials).
  The `turn_reminder` agent field is what made delegation happen.

## Approaches considered

1. **Bench-only arm in Harbor (chosen).** New agents and an arm defined in the
   system layer `make_sysconf.py` builds; omnis unchanged. Fast, reversible,
   consistent with "measure before shipping".
2. **Ship an "Advised" squad in the omnis registry.** Usable in production
   right away, but premature before measurement. Rejected.
3. **Mentor as advice only** is kept as an extra arm (A′), not an approach.

## Arms

All arms: same TB4 task set, k=3, same leader instruction body and tools, same
shipped omnis contract (batch rule, named unattended stops), Verda for
DeepSeek, the ChapsVision gateway for Sonnet 5.5 (`premium`).

| Arm | Leader | Advisors |
|---|---|---|
| **S** | Sonnet 5.5, alone | none |
| **D** | DeepSeek 4.1 Flash, alone | none |
| **A** | DeepSeek 4.1 Flash | planner, checker, mentor (mentor with tools) |
| **A′** | DeepSeek 4.1 Flash | planner, checker, mentor without tools (advice only) |

"Alone" = leaderless squad, the leader with no sub-agent and no advisor
section in its instruction.

## Agents

**Leader** (all arms). Based on the shipped `coder` agent: its tools
(`fs`, `planning`, `bg`, `tests`; the deferred `lsp`/`ast_grep`/`worktree`
groups may stay deferred) and its instruction, with the team section removed.
In A / A′ the team section is replaced by an **advisors section** that says
what each advisor is for and that each call must carry the full task
statement, the relevant file paths and what was tried, because an advisor sees
nothing else. A / A′ also set a `turn_reminder` on the leader (e.g. "multi-step
task → ask the planner first; before declaring done → ask the checker; two
failed attempts at the same step → hand that step to the mentor"). The exact
wording is the builder's; it is a lever and may be tuned on one task before
the campaign (see Step 0).

**planner** (Sonnet 5.5, `read_only: true`). Reads the task and the workspace
(`Read`/`Grep`/`Glob`, sandboxed `Bash`), returns a numbered plan with the
checks each step must pass. Never edits.

**checker** (Sonnet 5.5, `read_only: true`). Given the task statement and what
the leader produced, re-reads the deliverables, runs checks in `/tmp` copies,
and returns findings (each with evidence and a one-line fix) or "OK". Not the
shipped code `reviewer` (code-oriented, `review` skill): a general-purpose
instruction for TB4's non-code deliverables.

**mentor** (Sonnet 5.5). Arm A: the leader's tools, does the delegated
sub-task itself in the workspace and reports what it changed and verified.
Arm A′: no tools (or read-only reading tools only, the builder's call, stated
in the report); returns a worked solution / precise instructions the leader
then executes.

All three: `resumable_sessions` on (shipped default), no `max_tool_calls`
initially; turn budget off as in other Harbor runs.

## Models and providers

- `models.json` holds two providers: `bench` (Verda, as today via
  `PROVIDER_URL`) and `advisor` (gateway: env-var names such as
  `ADVISOR_BASE_URL` / `ADVISOR_API_KEY`, set by `run.sh` from the host's
  gateway variables before `PROVIDER_URL` overwrites `OPENAI_*`, like the
  judge).
- Catalogue entries: `deepseek` (Verda `deepseek-4-1-flash-1017`, Verda
  prices) and `sonnet` (gateway `premium` model, its shipped prices including
  the cache-read price). Single-model override off; each agent names its
  `model_ref`.
- Arm S runs the leader on `sonnet` through the gateway; no Verda call.
- Each trial's cost is the sum per agent at its own prices (existing
  `usage.py` path); the report splits leader vs advisors.

## Run settings (calls made by the designer, check them)

- **Time cap: 1 h per task** (`AGENT_TIMEOUT_MULT=0.125`), as in the recent
  TB4 studies. Keeps S affordable and the campaign short.
- **Same leader in every arm** (the `coder`-based leader above), not the
  `general` (router) variant. The earlier DeepSeek numbers (180–196/273) came
  from `general`, so they are an indication only; step 0 measures D afresh.
- **Prompt profiles as in production**: the `sonnet` entry keeps
  `prompt_profile: light` (as shipped `premium`), `deepseek` stays `guided`.
  S is "Sonnet as it runs in production"; the Sonnet advisors get light too.
  This is the one difference between arms beyond model and advisors, and it is
  deliberate.
- **Aggregation for the decision rule**: sum of checks over all trials of the
  task set, total cost over the same trials (per-task numbers reported beside).

- **Budget: $100 for the whole campaign** (user's ceiling), step 0 and the
  turn_reminder tuning included. After step 0, project the campaign cost from
  S's measured cost per trial; if it exceeds what is left of the $100, stop
  and report before running A / A′.

## Step 0 — is there a gap to close?

Run **S and D** first on the four tasks, k=3. If S's checks are not clearly
above D's (gap smaller than ~10 % of the checks, i.e. within the one-trial
swing seen before), A cannot show anything on this set: stop and report
to the user (a gate: no task re-selection sweep without their go). The
report proposes TB4 tasks from the `full` list, runnable locally, likely to
separate S and D. This step also prices S per trial for the budget.

During step 0 the builder may tune the leader's `turn_reminder` on one task
(A, k=1) until the leader actually calls advisors; that tuning run is not
counted.

## Campaign

- A and A′ (and S, D if step 0 changed the task set) at k=3, arms
  **interleaved** in the same time window (DeepSeek throughput varies by
  provider and hour); record provider output speed per trial. Verda: at most
  6 parallel trials.
- Per trial: checks, resolved, cost (leader / each advisor), calls per
  advisor and at which point of the trial, wall time, unfinished endings.
- `harbor/summarize.py` gains the per-agent split and advisor call counts if
  it lacks them.

## Decision rule (fixed before the runs)

- **A (or A′) wins** if its checks are ≥ 95 % of S's checks **and** its cost
  is ≤ 50 % of S's cost.
- Between A and A′: prefer A′ if it meets the rule and costs less.
- If A beats D but misses S: report the cost/quality point; no ship.
- If the leader calls no advisor in most trials, the result is "delegation
  did not happen", not "advisors don't help".
- With k=3 a difference under ~5 % of the checks is noise; the report says so.

## Deliverables

- omnis-benches: the arm(s) in `make_sysconf.py` / `run.sh` (+ unit tests),
  agent definitions, README section, a report
  `reports/advised-leader-tb4-2026-12.md`, a memory note.
- Nothing in omnis.

## Left to the builder

- Arm / variable names (`ADVISED=full|advice`, `LEADER=sonnet|deepseek`, or a
  new variant).
- Exact instructions of the three advisors and the leader's advisors section
  and `turn_reminder`, within the roles above.
- Whether A′'s mentor keeps read-only reading tools.
