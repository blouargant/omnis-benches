# Advised leader (DeepSeek + Sonnet advisors) on TB4 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Harbor variant `advised` with four arms (S, D, A, A′), run on TB4 to tell whether a DeepSeek leader with Sonnet advisors reaches Sonnet's score for ≤ 50 % of its cost.

**Architecture:** `make_sysconf.py` gains an `advised` variant that writes four new agents (`adv_lead`, `adv_planner`, `adv_checker`, `adv_mentor`) and a two-provider `models.json` (Verda for DeepSeek, the gateway for Sonnet). `omnis_harbor/agent.py` and `run.sh` pass the arm (`advisors`, `leader_model`) and the gateway credentials; `usage.py` / `summarize.py` report cost per agent and advisor calls. omnis is not modified.

**Tech Stack:** Python 3 stdlib (tests: `python3 -m unittest discover -s harbor`), Harbor 0.24 (agent.py only), bash.

**Spec:** `docs/superpowers/specs/2026-12-14-advised-leader-design.md`

## Global Constraints

- Nothing changes in the omnis repo; omnis built from a pinned ref as today.
- No secret on disk or argv: providers name env vars (`OPENAI_BASE_URL`/`OPENAI_API_KEY` for Verda, `ADVISOR_BASE_URL`/`ADVISOR_API_KEY` for the gateway); values come from the host env.
- DeepSeek: Verda model `deepseek-4-1-flash-1017`, prices $/M 0.075 in / 0.3 out / 0.003 cache, context 229376, max output 32768.
- Sonnet: copy of the shipped `premium` entry (`claude-sonnet-5-5`, 2.1 / 10.5 / 0.21 cache, context 1000000, max output 64000, `prompt_profile: light`) on provider `advisor`.
- 1 h per task: `AGENT_TIMEOUT_MULT=0.125`.
- Task set: `cargo-flight-dispatch,fin-saccr-rwa,production-planning,sound-change-cascade`, k=3.
- Verda: at most 6 trials in parallel across all running jobs.
- Budget: $100 for the whole campaign, tuning runs included.
- Decision rule (fixed): A or A′ wins if Σchecks ≥ 95 % of S's Σchecks AND total cost ≤ 50 % of S's; prefer A′ if both win and it is cheaper.

## Review Focus

- `ADVISOR_*` unset on the host while `variant=advised` → a clear error before any trial starts, not a silent fall-back to Verda for Sonnet (test in Task 3).
- Arm S (leader on Sonnet) must make zero Verda calls and be priced at Sonnet prices; a leaderless squad must price its single member (test in Task 1, `agent_prices`).
- The read-only advisors' `Bash` inside the Harbor container: Landlock may be refused by the container's seccomp profile; then only allowlisted read-only commands run. Check in the Task 5 smoke that `adv_checker` can run at least `cat`/`python3 -c` in `/tmp`.
- An advisor named in the leader's instruction or reminder but not mounted (S/D) would invite hallucinated calls: S/D instructions and agent.json must carry no advisor text (test in Task 1).
- A trial with zero advisor calls in A/A′ must be visible in the summary (advisor columns show 0, not "-") (test in Task 4).

---

### Task 1: `advised` variant in make_sysconf

**Files:**
- Modify: `harbor/make_sysconf.py`
- Test: `harbor/test_harbor_adapter.py` (new class `AdvisedTest`)

**Interfaces:**
- Produces:
  - `ADVISORS = ("none", "full", "advice")`, `LEADER_MODELS = ("deepseek", "sonnet")`; `"advised"` added to `VARIANTS` (not to `CODING_VARIANTS`).
  - `advised_models(shipped: dict, *, deepseek_model: str, in_price: float, out_price: float, cache_price: float | None, context_length: int, max_output_tokens: int) -> dict` — providers `bench` (`OPENAI_BASE_URL`/`OPENAI_API_KEY`) and `advisor` (`ADVISOR_BASE_URL`/`ADVISOR_API_KEY`); models `deepseek` (provider `bench`) and `sonnet` (= `shipped["models"]["premium"]` with `provider_ref: "advisor"`); every name in `_TIERS` aliased to the `deepseek` entry; `override_model_enabled: False`, `override_model_ref: ""`, `embed_model_ref: ""`, `eval_model_ref: "deepseek"`.
  - `build(..., advisors: str = "none", leader_model: str = "deepseek")` — used only when `variant == "advised"`; `BENCH_VARIANT` reads `advised+<advisors>+<leader_model>`.

- [ ] **Step 1: Write the failing tests** (`AdvisedTest`; reuse `_src_tar`, extend its fake `config/models.json` with a `premium` entry)

```python
def test_models_two_providers_no_secret_no_override(self):
    m = make_sysconf.advised_models({"models": {"premium": PREMIUM}}, deepseek_model="ds",
        in_price=0.075, out_price=0.3, cache_price=0.003, context_length=229376, max_output_tokens=32768)
    self.assertEqual(m["providers"]["advisor"], {"kind": "openai_compat", "base_url": "ADVISOR_BASE_URL", "api_key": "ADVISOR_API_KEY"})
    self.assertEqual(m["models"]["sonnet"]["provider_ref"], "advisor")
    self.assertEqual(m["models"]["sonnet"]["prompt_profile"], "light")
    self.assertEqual(m["models"]["deepseek"]["provider_ref"], "bench")
    self.assertEqual(m["models"]["premium"]["model"], "ds")   # tiers -> deepseek
    self.assertFalse(m["override_model_enabled"])

def test_arm_A_squad_and_agents(self):   # advisors="full", leader_model="deepseek"
    # agents.json: router_squad "none", start_squad "advised",
    #   squad {"name": "Advised", "leader": "adv_lead", "members": ["adv_planner","adv_checker","adv_mentor"]}
    # adv_lead: model_ref "deepseek", leader True, tools ["fs","planning","bg","tests"], turn_reminder mentions all three
    # adv_planner/adv_checker: model_ref "sonnet", read_only True, tools ["fs"]
    # adv_mentor: model_ref "sonnet", tools ["fs","bg","tests"], no read_only
def test_arm_Aprime_mentor_is_read_only(self):   # advisors="advice": adv_mentor read_only True, tools ["fs"]; reminder says to apply its answer yourself
def test_arms_S_and_D_are_alone_and_never_name_advisors(self):
    # leader_model "sonnet"/"deepseek", advisors "none": squad leader "none", members ["adv_lead"],
    # adv_lead leader False, no turn_reminder key, "adv_" absent from instruction.md,
    # adv_planner/adv_checker/adv_mentor absent from agents.json "agents"
def test_agent_prices_leaderless_and_sonnet(self):
    # usage.agent_prices(out) for arm S: adv_lead -> (2.1, 10.5, 0.21); for arm A: adv_lead -> (0.075, 0.3, 0.003), adv_checker -> (2.1, 10.5, 0.21)
def test_bad_arm_rejected(self):   # build(..., "advised", ..., advisors="x") raises ValueError
```

- [ ] **Step 2: Run** `python3 -m unittest discover -s harbor -k Advised` — expect FAIL (`advised_models` not defined).

- [ ] **Step 3: Implement.** `advised_models` as above. In `build`, when `variant == "advised"`: ignore the `models` argument's override logic (caller passes `advised_models(...)`), patch agents.json via `patch_agents(a, "advised", advisors=...)` (router off, start squad `advised`, append the four/one agent names and the `Advised` squad; drop curator/reflector and the turn budget as today), and write `registry/agents/adv_*/{agent.json,instruction.md}`. Instruction texts are module constants:
  - `ADV_LEAD_BASE` — domain-neutral TB4 worker (adapt `LEAN_INSTRUCTION`: understand the task and its files first; produce exactly the deliverables asked, at the paths asked; verify against every stated requirement; no LSP/team text).
  - `ADV_TEAM_FULL` / `ADV_TEAM_ADVICE` — appended to `ADV_LEAD_BASE` in A / A′: one bullet per advisor, plus "an advisor sees nothing but your request: give it the full task statement, the file paths, and what you tried". A′'s mentor bullet: "returns how to solve it; you apply it".
  - `ADV_REMINDER_FULL` / `ADV_REMINDER_ADVICE` — the leader's `turn_reminder`: planner first on a multi-step task; checker before declaring done, then fix its findings; mentor after two failed attempts at the same step (A: it does the step; A′: it says how, you do it).
  - `ADV_PLANNER`, `ADV_CHECKER`, `ADV_MENTOR_FULL`, `ADV_MENTOR_ADVICE` — one paragraph each matching the spec roles (planner: numbered plan with the check each step must pass, never edits; checker: re-reads deliverables, runs checks in `/tmp` copies, returns findings with evidence + one-line fix, or `OK`; mentor A: does the sub-task in the workspace and reports what it changed and verified; mentor A′: read-only, returns a worked solution precise enough to apply).

- [ ] **Step 4: Run** `python3 -m unittest discover -s harbor` — expect all PASS.

- [ ] **Step 5: Commit** `git add harbor/make_sysconf.py harbor/test_harbor_adapter.py && git commit -m "feat(harbor): advised variant (DeepSeek leader + Sonnet advisors)"`

### Task 2: advisor calls and cost per agent in usage.py

**Files:**
- Modify: `harbor/omnis_harbor/usage.py`
- Test: `harbor/test_harbor_adapter.py` (`UsageTest`)

**Interfaces:**
- Produces:
  - `parse_events` result gains `"tool_counts": dict[str, int]` (every `before_tool` by `payload["tool"]`) and `"advisor_calls": dict[str, list[float]]` (for tools whose name starts with `adv_` and is not `adv_lead`: seconds since the first record's `timestamp`, ISO-8601).
  - `cost_split(agents: dict, prices: dict, default: tuple) -> dict[str, float]` — USD per agent (same `cost` rule).

- [ ] **Step 1: Write failing tests**: `test_tool_counts_and_advisor_offsets` (three records: first at t0, `before_tool` `adv_planner` at t0+10 s, `before_tool` `Bash` at t0+20 s → `tool_counts == {"adv_planner": 1, "Bash": 1}`, `advisor_calls == {"adv_planner": [10.0]}`); `test_cost_split_sums_to_cost_by_agent`.
- [ ] **Step 2: Run** `python3 -m unittest discover -s harbor -k Usage` — FAIL.
- [ ] **Step 3: Implement** in `parse_events` / new `cost_split`; keep `"tool_calls"` unchanged.
- [ ] **Step 4: Run** the whole suite — PASS.
- [ ] **Step 5: Commit** `feat(harbor): tool counts, advisor call times, cost per agent`.

### Task 3: wire the arm through agent.py and run.sh

**Files:**
- Modify: `harbor/omnis_harbor/agent.py`, `harbor/run.sh`
- Test: `harbor/test_harbor_adapter.py` (next to `test_judge_env`, same skip-if-no-harbor pattern)

**Interfaces:**
- Consumes: `make_sysconf.advised_models`, `build(..., advisors, leader_model)`, `usage.cost_split`, `parse_events()["tool_counts"/"advisor_calls"]`.
- Produces:
  - `OmnisOptions.variant` accepts `"advised"`; new fields `advisors: Literal["none","full","advice"] = "none"`, `leader_model: Literal["deepseek","sonnet"] = "deepseek"`.
  - `advisor_env(opts, environ=None) -> dict[str, str]` — `{ADVISOR_BASE_URL, ADVISOR_API_KEY}` from the host env when `variant == "advised"`, `{}` otherwise; raises `ValueError` naming the missing variable(s).
  - metadata keys `advisors`, `leader_model`, `cost_by_agent` (from `cost_split`), `tool_counts`, `advisor_calls`.
  - `run.sh`: `ADVISORS=none|full|advice`, `LEADER=deepseek|sonnet`; when `VARIANT=advised`, export `ADVISOR_BASE_URL`/`ADVISOR_API_KEY` from the current `OPENAI_*` **before** the `PROVIDER_URL` overwrite; pass `--ak advisors=… --ak leader_model=…`; job name gets `-adv$ADVISORS-$LEADER`.

- [ ] **Step 1: Failing tests**: `test_advisor_env_required_for_advised` (missing → `ValueError` mentioning `ADVISOR_API_KEY`; set → both returned; `variant="full"` → `{}`).
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.** `prepare`: for `advised`, `models = make_sysconf.advised_models(shipped, deepseek_model=model, …)` (read shipped `models.json` from `src.tar`); add `advisors`, `leader_model` to the cache key and sysconf dir name. `_env`: `**advisor_env(self.options)`. `_squad_env`: `advised` → `{"OMNIS_START_SQUAD": "advised"}`. `populate_context_post_run`: `advised` prices per agent like `tiered`.
- [ ] **Step 4: Run** the suite — PASS; `bash -n harbor/run.sh`.
- [ ] **Step 5: Commit** `feat(harbor): advised arm options, gateway credentials for the advisors`.

### Task 4: summarize leader vs advisors

**Files:**
- Modify: `harbor/summarize.py`
- Test: `harbor/test_harbor_adapter.py` (`SummarizeTest`)

**Interfaces:**
- Consumes: metadata `cost_by_agent`, `tool_counts`, `advisor_calls`.
- Produces: `trial_row` keys `lead_usd` (cost of `adv_lead`, else of the variant's leader if present), `advisors_usd` (sum of `adv_planner/adv_checker/adv_mentor`), `adv_calls: {"planner": n, "checker": n, "mentor": n}` — all 0 when metadata has the keys and no call; `None` when the trial is not `advised`. `totals` gains `lead_usd`, `advisors_usd`, `adv_calls` sums.

- [ ] **Step 1: Failing tests**: `test_advised_row_splits_cost_and_counts_calls`; `test_advised_row_with_no_advisor_call_shows_zeros`.
- [ ] **Step 2: Run** — FAIL. **Step 3:** implement + one printed column `adv p/c/m`. **Step 4:** suite PASS.
- [ ] **Step 5: Commit** `feat(harbor): summarize advisor cost and calls`.

### Task 5: README + live smoke (tuning run, not counted)

**Files:** Modify `harbor/README.md` (an "Advised leader" section: arms, knobs `ADVISORS`/`LEADER`, providers, the example commands below).

- [ ] **Step 1:** Write the README section; commit `docs(harbor): advised arms`.
- [ ] **Step 2: Smoke A, k=1, production-planning:**
  `PROVIDER_URL=https://inference.verda.com/v1 PROVIDER_KEY_VAR=VERDA_KEY MODEL=openai/deepseek-4-1-flash-1017 IN_PRICE=0.075 OUT_PRICE=0.3 CACHE_PRICE=0.003 AGENT_TIMEOUT_MULT=0.125 ADVISORS=full LEADER=deepseek JOB_NAME=adv-tune-1 ./harbor/run.sh tb4 advised production-planning`
  (launched with Bash `run_in_background`). Pass = trial completes; the summary shows ≥ 1 advisor call; `adv_lead` priced at DeepSeek and advisors at Sonnet prices (recompute one agent's cost by hand); `adv_checker` ran a `Bash` command without a sandbox refusal (grep the event log).
- [ ] **Step 3:** If no advisor was called, reword `ADV_REMINDER_*` and repeat (≤ 3 tuning runs, record each wording and outcome in the report draft). Commit any wording change.

### Task 6: Step 0 — S and D (gate)

- [ ] **Step 1:** Launch S and D together (background), k=3, 4 tasks, `CONCURRENCY=2` each, same Verda/timeout knobs as Task 5, `ADVISORS=none LEADER=sonnet JOB_NAME=adv-S` and `LEADER=deepseek JOB_NAME=adv-D`.
- [ ] **Step 2:** `python3 harbor/summarize.py harbor/jobs/adv-S harbor/jobs/adv-D --jsonl reports/advised-leader-tb4-2026-12.jsonl`. Record Σchecks, total cost, cost per trial, spend so far (Tasks 5–6).
- [ ] **Step 3: Gate.** Continue only if S's Σchecks exceed D's by ≥ 10 % of the checks total AND projected A + A′ cost (24 trials, each priced at S's mean cost per trial: an upper bound, since an advised trial is DeepSeek plus some Sonnet calls) fits within what is left of $100. Otherwise write the report section "Step 0" and stop: report to the user (with proposed replacement tasks from the TB4 `full` list when the gap is the problem).

### Task 7: Campaign A and A′, report

- [ ] **Step 1:** Launch A and A′ together (background), k=3, `CONCURRENCY=3` each (6 Verda in total), `ADVISORS=full|advice LEADER=deepseek JOB_NAME=adv-A|adv-Aprime`. Record Verda output speed per trial (from the event log: output tokens / model-call time) for all arms.
- [ ] **Step 2:** Summarise into the same JSONL. Apply the decision rule; note "delegation did not happen" when most A/A′ trials have zero advisor calls.
- [ ] **Step 3:** Write `reports/advised-leader-tb4-2026-12.md`: arms, settings, per-task and total checks / cost (leader vs advisors), advisor call counts and timing, tuning runs, spend, verdict under the fixed rule, noise caveat (k=3). Add a line to the root CLAUDE.md Layout/harbor section, commit `report: advised leader on TB4`.
- [ ] **Step 4:** Memory note in the omnis project memory + `MEMORY.md` pointer.
