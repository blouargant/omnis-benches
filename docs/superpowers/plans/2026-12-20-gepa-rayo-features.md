# GEPA tool: Rayo features, phases 0 and B — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Rayo's ideas to the GEPA tool as switchable features and measure each one, cumulatively, on our own suites with DeepSeek 4.1 Flash (Verda) as the agent under test.

**Architecture:** Every feature is a key of the run config (`gepa/runs/*.json`), off by default, so `vanilla` stays byte-identical to today's tool. A small campaign runner (`gepa/arms.py`) runs each arm twice per target and applies the decision rule. Measurement steps are tasks of their own, run after the feature they measure.

**Tech Stack:** Python 3 stdlib (squad-bench, arms runner), `gepa==0.1.4` in `gepa/.venv` (as today), pytest for `gepa/`, unittest for `squad-bench/`.

**Spec:** `../omnis/docs/superpowers/specs/2026-12-20-gepa-rayo-features-design.md`. Phase A gets its own plan once phase B has decided which features survive.

## Global Constraints

- Agent under test: `deepseek-4-1-flash-1017` on `https://inference.verda.com/v1`, key env var `VERDA_KEY` (root `.env`); prices $0.075 / $0.30 / cached $0.003 per M tokens. At most 6 concurrent Verda calls.
- Reflection / proposal model: `premium` (gateway), unchanged. Diagnosis reviewer: `kimi-k3-1-pro` on Verda ($1.9 / $9.5 per M).
- Held-out verdict on DeepSeek-Verda only; a winning candidate also runs once on `premium`, reported as information, never deciding.
- Budget: $150 for phase 0 + phase B together (enforced by the campaign runner across runs).
- Decision rule per feature: kept if mean held-out gain ≥ +5 points over the previous arm on both targets and cost ≤ 1.5× the previous arm; dropped if gain ≤ 0 on both; undecided otherwise. Dropped and undecided features are off for the following arms.
- Arms, in order: `vanilla`, `+flips`, `+synth`, `+rule`, `+diagnose`, `+replay`; 2 tool runs per arm per target.
- Phase 0 keeps a target when its seed score is in [0.3, 0.85] with ≥ 3 flip tasks (0 < pass rate < 1 over k=5).
- Existing guards (denylist, keep rules, length) stay on in every arm. Nothing is applied to omnis.
- Credentials only from the root `.env`; jobs launched with `run_in_background`, never detached.
- No calendar date in a scripted sub-agent reply (existing test rule).

## Review Focus

- Verda rate-limits or overloads (HTTP 429/5xx) under parallel workers: must surface as infrastructure failures that stop and resume the run, never as agent failures that lower a score. Test in Task 1.
- The campaign ceiling: a run started with $3 left of the $150 must not start; a run that would end past it must stop at it. Test in Task 4.
- Flip targeting with fewer flip tasks than `reflection_minibatch_size`: falls back to the full train set with a logged warning instead of crashing GEPA. Test in Task 5.
- A synthesised task that copies wording of a held-out task, or that names a held-out scenario detail: rejected before it is ever run. Test in Task 6.
- A rule-mode proposal that returns the parent text plus nothing, or several rules at once: refused like any other guarded proposal. Test in Task 7.

---

### Task 1: Verda models in the bench workers, and verdict models

**Files:**
- Create: `gepa/overlays/verda/models.json`
- Modify: `gepa/optimize.py` (`DEFAULTS`, `_workers`, `_heldout_phase`), `gepa/gepa_omnis/worker.py` (`Worker.__init__`, `build_base`), `gepa/gepa_omnis/llm.py`, `gepa/gepa_omnis/verdict.py`
- Test: `gepa/test_worker.py`, `gepa/test_verdict.py`, `gepa/test_optimize.py`, new `gepa/test_llm.py`

**Interfaces:**
- Produces: run-config keys `merge` (dir, relative to `gepa/`, merged into each worker's base overlay), `verdict_models` (list, default = `models`), `info_models` (list, default `[]`); `Worker(..., merge=None)`; `llm.from_spec(spec: dict, ledger, kind) -> Chat` where `spec = {"model", "base_url", "key_env", "prices": [in, out]}`; `verdict.decide(base, cand, info=())` with `info` = models whose rows get `"verdict": "info"` and never count.

- [ ] **Step 1:** Write `gepa/overlays/verda/models.json`: provider `verda` (`openai_compat`, base URL above, `api_key: "VERDA_KEY"`) and model `verda-ds` (`deepseek-4-1-flash-1017`, `prompt_cache: false`, prices above, `context_length: 229376`).
- [ ] **Step 2: Failing tests.** `test_build_base_merges_overlay`: with `merge=<tmp dir holding models.json>` both the fake path and the no-fake path of `build_base` produce a `models.json` containing `verda-ds`. `test_decide_ignores_info_models`: base/cand on `("leader","verda-ds")` same and `("leader","premium")` worse ⇒ `adopt` false on default, but with `info=("premium",)` the premium row reads `"info"` and `adopt` depends on verda only. `test_from_spec_reads_key_env`: key read from the named env var, ledger charged with the spec prices. `test_verda_429_is_infra`: a worker whose bench returns records with `status: "error"` for a 429 makes `OmnisAdapter._run_item` raise `score.InfraError` after two attempts.
- [ ] **Step 3:** Run `cd gepa && ../gepa/.venv/bin/python -m pytest -q test_worker.py test_verdict.py test_llm.py test_optimize.py` — expect the new tests to fail.
- [ ] **Step 4:** Implement. The no-fake `build_base` path deep-merges the overlay like `fake_overlay.build_overlay(merge=...)` does (reuse `fake_overlay.deep_merge`). `_heldout_phase` loops over `verdict_models + info_models`; `cmd_run` passes `info=info_models` to `decide`.
- [ ] **Step 5:** Tests pass; whole `gepa` suite still passes.
- [ ] **Step 6:** Live check: a throwaway worker with `merge: overlays/verda`, leader `model_ref: verda-ds`, one task of `tasks-leader-fake.json`; the record's `models` block shows `in_per_m 0.075`. Paste the line in the commit message.
- [ ] **Step 7:** Commit `feat(gepa): run leaders on Verda models; info-only verdict models`.

### Task 2: Phase 0 — `headroom` command

**Files:**
- Create: `gepa/gepa_omnis/headroom.py`
- Modify: `gepa/optimize.py` (new subcommand `headroom`)
- Test: new `gepa/test_headroom.py`

**Interfaces:**
- Consumes: `OmnisAdapter`, `suites.items`, `_heldout` (Task 1 config).
- Produces: `headroom.summarize(by_task: dict[str, list[bool]]) -> {"mean": float, "flips": [task], "always": [task], "never": [task]}`; `headroom.qualifies(summary) -> bool` (mean in [0.3, 0.85] and len(flips) ≥ 3); `optimize.py headroom <run.json> [--k 5]` runs the seed k times on train+val+heldout of every target, writes `reports/gepa-headroom-<name>-<date>.md` (per split: mean, flips, cost per evaluation) and `gepa/out/<name>/headroom.json`.

- [ ] **Step 1: Failing tests** for `summarize` (a 5/5 task in `always`, 0/5 in `never`, 2/5 in `flips`, mean over tasks) and `qualifies` (0.29 no, 0.3 with 3 flips yes, 0.86 no, 2 flips no).
- [ ] **Step 2:** Run them, expect failure. **Step 3:** Implement. **Step 4:** Tests pass.
- [ ] **Step 5:** Commit `feat(gepa): headroom command for phase 0`.

### Task 3: Run phase 0

- [ ] **Step 1:** Write `gepa/runs/rayo-system.json`, `rayo-k8s.json`, `rayo-coding.json`: components `instruction:<leader>` + `turn_reminder:<leader>` (leader, k8s_leader, coder), `models: ["verda-ds"]`, `info_models: ["premium"]`, `merge: "overlays/verda"`, `workers: 3`, `heldout_ok_missing` for k8s/coding until Task 4b.
- [ ] **Step 2:** `set -a; . ./.env; set +a; gepa/.venv/bin/python gepa/optimize.py headroom gepa/runs/rayo-<x>.json` for each, launched with `run_in_background`. Also probe TB4 in-target tasks with `harbor/run.sh tb4 general <in-target list>` (`PROVIDER_URL`/`PROVIDER_KEY_VAR=VERDA_KEY`, `ATTEMPTS=3`), music-harmony excluded — probe only, no GEPA target.
- [ ] **Step 3:** Record in `reports/gepa-rayo-phaseB-2026-12.md` (section "Phase 0"): headroom per suite, which targets qualify, phase-0 spend. If fewer than two targets qualify, stop and report to the user before Task 4.
- [ ] **Step 4:** Commit the run configs and the report.

### Task 4: Held-out sets and the campaign runner

**Files:**
- Create: `squad-bench/tasks-leader-fake-heldout-k8s.json` (≥ 8 tasks), `squad-bench/tasks-leader-fake-heldout-coding.json` (≥ 8), `squad-bench/tasks-leader-fake-heldout-system.json` (≥ 6, added to System's held-out); `gepa/arms.py`; `gepa/gepa_omnis/campaign.py`
- Modify: `gepa/suites.json`; drop the `heldout_ok_missing` entries from the run configs
- Test: `gepa/test_suites.py`, new `gepa/test_campaign.py`

**Interfaces:**
- Produces: `campaign.decide_feature(prev: dict[target, Arm], cur: dict[target, Arm]) -> "kept"|"dropped"|"undecided"` with `Arm = {"gain": float points, "cost": float, "adopt": int}` (gain = mean over the arm's runs of held-out candidate − seed on `verda-ds`); `campaign.Budget(path, total=150).allow(estimate) -> bool` (sums every ledger under `gepa/out/rayo-*`); `arms.py <campaign.json>` where `campaign.json = {"targets": [run configs], "arms": [{"name", "features": {...}}], "runs": 2, "budget_usd": 150}`, runs arms in order, writes per-run `gepa/out/<target>-<arm>-r<i>/`, appends the arm table to the phase-B report, and switches off a feature the rule did not keep.

- [ ] **Step 1:** Write the held-out tasks in the existing format (see `tasks-leader-fake-k8s.json`): evidence reachable only by the sub-agent, plausible for it, no calendar dates, no wording shared with train/val tasks. Each checks one behaviour the train set targets (delegation, fan-out, stop after two, honest "unverified", no invented cause).
- [ ] **Step 2: Failing tests.** `test_heldout_disjoint`: for every agent in `suites.json`, no held-out task id or 8-word phrase appears in its train/val tasks; every scripted reply passes `fake_subagents.validate_script`. `test_decide_feature`: +6/+7 points at 1.2× cost ⇒ kept; +6/+2 ⇒ undecided; −1/0 ⇒ dropped; +8/+8 at 1.6× cost ⇒ undecided. `test_budget_refuses_past_total`: ledgers summing $147 and an estimate of $5 ⇒ `allow` false.
- [ ] **Step 3:** Run, expect failure. **Step 4:** Implement (`arms.py` calls `optimize.cmd_run` in-process with the arm's feature keys merged into the target config and a per-run `ceiling_usd` = min(config ceiling, remaining budget)). **Step 5:** Tests pass.
- [ ] **Step 6:** Seed-only check of the new held-out sets on `verda-ds` (k=3, `optimize.py headroom`): each set must have a seed mean ≤ 0.85, else rewrite tasks. Add the numbers to the report.
- [ ] **Step 7:** Commit `feat(gepa): held-out sets for k8s/coding leaders; campaign runner`.

### Task 4b: Run `vanilla`

- [ ] `gepa/.venv/bin/python gepa/arms.py gepa/runs/campaign-rayo.json --only vanilla` (`run_in_background`) on the qualifying targets; the report gains the vanilla row (adopt, gain, cost). Commit the report.

### Task 5: Flip targeting (`target_flips`)

**Files:** Create `gepa/gepa_omnis/flips.py`; modify `gepa/optimize.py` (`cmd_run`, before `gepa.optimize`); test `gepa/test_flips.py`.

**Interfaces:**
- Consumes: `headroom.summarize`.
- Produces: config key `target_flips: true` (+ `flip_k`, default 5); `flips.select(items, by_task, min_size) -> (selected_items, warning|None)`; the k seed runs are charged to the run's ledger; the flip set is written to `gepa/out/<name>/flips.json` and listed in the report.

- [ ] **Step 1: Failing tests:** `test_select_keeps_only_flips`; `test_select_falls_back_when_too_few` (2 flips, `min_size=3` ⇒ all items + a warning string).
- [ ] **Step 2–4:** fail, implement, pass. **Step 5:** Commit `feat(gepa): target flipping train tasks`.
- [ ] **Step 6:** Run arm `+flips`; the runner applies the rule against `vanilla`; commit the report.

### Task 6: Task synthesis (`synth`)

**Files:** Create `gepa/gepa_omnis/synth.py`; modify `gepa/optimize.py`, `gepa/gepa_omnis/suites.py` (accept an absolute task file path); test `gepa/test_synth.py`.

**Interfaces:**
- Produces: config keys `synth: {"n": int, "k": 5}`; `synth.prompt(failures: list[str], examples: list[dict]) -> str` (asks for tasks in three versions — rule applies / does not apply / edge case — as squad-bench JSON with `fake` scripts, never naming examples' hosts, files or values); `synth.parse(reply) -> list[dict]`; `synth.overlaps(task, items, n=8) -> bool` (shared n-word phrase with any given task's prompts or scripted replies); `synth.filter(tasks, heldout_items, deny) -> (kept, rejected_with_reason)` (overlap, denylist hit, invalid script via `fake_subagents.validate_script`); after the k seed runs, `headroom.summarize` keeps tasks that both pass and fail. Kept tasks are written to `gepa/out/<name>/synth-tasks.json` and appended to the train items only.

- [ ] **Step 1: Failing tests:** `test_overlap_rejects_copied_phrase` (an 8-word span from a held-out prompt ⇒ rejected), `test_filter_rejects_denylisted_name`, `test_filter_rejects_bad_script`, `test_parse_reads_task_list` (fenced JSON list ⇒ tasks with ids `synth-<n>`), `test_synth_never_in_val_or_heldout`.
- [ ] **Step 2–4:** fail, implement (generation uses the reflection model, charged as `synth`), pass. **Step 5:** Commit `feat(gepa): synthesise discriminating train tasks`.
- [ ] **Step 6:** Run arm `+synth`; report lists generated / rejected (by reason) / kept counts; commit.

### Task 7: Rule mode (`mode: "rule"`)

**Files:** Modify `gepa/gepa_omnis/proposer.py` (second template, mode switch), `gepa/gepa_omnis/guards.py`; test `gepa/test_proposer.py`, `gepa/test_guards.py`.

**Interfaces:**
- Produces: config key `mode: "rewrite" | "rule"` (default `rewrite`); `RULE_TEMPLATE` asking for exactly one operation — `ADD: <rule>`, `NARROW: <old> => <new>`, or `REMOVE: <old>` — each rule one sentence stating its condition and the failure it comes from; `proposer.apply_rule_op(text, op) -> str`; `guards.one_rule(parent, child) -> str|None` (refusal reason when the child differs from the parent by more than one sentence added, replaced or removed). In rule mode the length guard is `len(child) ≤ len(parent) + 400` instead of 1.3× the seed. Acceptance stays GEPA's (minibatch then val), so budget matches the other arms.

- [ ] **Step 1: Failing tests:** `test_apply_add_appends_sentence`, `test_apply_narrow_replaces_exact_sentence`, `test_narrow_missing_sentence_refused`, `test_one_rule_refuses_two_additions`, `test_rule_mode_refuses_unchanged`.
- [ ] **Step 2–4:** fail, implement, pass. **Step 5:** Commit `feat(gepa): one-rule proposal mode`.
- [ ] **Step 6:** Run arm `+rule`; commit the report.

### Task 8: Diagnosis with an independent reviewer (`diagnose`)

**Files:** Create `gepa/gepa_omnis/diagnose.py`; modify `gepa/gepa_omnis/adapter.py` (`make_reflective_dataset`), `gepa/optimize.py`; test `gepa/test_diagnose.py`.

**Interfaces:**
- Consumes: `llm.from_spec` (Task 1) for the reviewer.
- Produces: config key `diagnose: {"reviewer": {model spec for kimi-k3-1-pro}, "offline": false}`; `diagnose.first_wrong_step(record, feedback) -> {"step": str, "cause": str}` (reflection model reads the record's tool calls, sub-agent requests and answer); `diagnose.review(cause, record) -> bool` (reviewer answers CONFIRM or REJECT; anything else counts as REJECT); confirmed causes are appended to the row's `Feedback` as `Confirmed cause: …`; rejected ones are dropped and counted. `offline: true` writes causes to `gepa/out/<name>/causes.jsonl` and uses none (for a later human review).

- [ ] **Step 1: Failing tests** with stub LLMs: confirmed cause appears in the feedback; rejected cause does not; a reviewer reply "maybe" counts as reject; offline mode adds nothing and writes the file; reviewer cost charged as `review`.
- [ ] **Step 2–4:** fail, implement, pass. **Step 5:** Commit `feat(gepa): confirmed failure diagnosis`.
- [ ] **Step 6:** Run arm `+diagnose`; report includes the confirm rate; commit.

### Task 9: Tool replay — feasibility, then build only if squad-bench can do it

- [ ] **Step 1:** List the external calls made by the real-squad held-out tasks (`tasks-leader-real.json`) from their records (`leader_tools`, `subagent_tools`): which are web, MCP, Bash reads.
- [ ] **Step 2:** Check whether squad-bench alone can record and replay them: sub-agents are already scriptable (`fake_subagents.py`); for root tools, check whether omnis honours an HTTP(S) proxy env var for `WebFetch`/`WebSearch` (grep `../omnis/core/tools/web.go` for `ProxyFromEnvironment`), and whether an MCP server stand-in (like `mcp-deferred/`) can replay recorded responses.
- [ ] **Step 3:** Write the finding in the report: what can be replayed from squad-bench, what needs omnis support (a finding, not built here). If something replayable covers the real-squad held-out tasks, build it as `squad-bench/replay.py` (record mode writes `replay/<task>.jsonl`; replay mode serves them) with a unittest that a recorded response comes back byte-identical, then run arm `+replay` and measure held-out variance (spread over 5 seed runs, with and without replay). Otherwise mark `+replay` not run.
- [ ] **Step 4:** Commit.

### Task 10: Phase B conclusion

- [ ] **Step 1:** Complete `reports/gepa-rayo-phaseB-2026-12.md`: the arm table per target (adopt, gain with spread, cost, model calls), each feature's verdict, total spend against $150, the frozen feature set for phase A, and any candidate that passed with its `premium` info row.
- [ ] **Step 2:** Update `omnis-benches/CLAUDE.md` and `gepa/README.md` (new keys, `headroom`, `arms.py`).
- [ ] **Step 3:** Commit; report to the user with the phase A budget request.
