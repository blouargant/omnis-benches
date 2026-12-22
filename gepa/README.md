# gepa — evolve omnis agent texts with GEPA

Runs [GEPA](https://github.com/gepa-ai/gepa) ("reflective prompt evolution")
on the texts an omnis agent runs on, scored by the scripted squad-bench
suites. Design: `../omnis/docs/superpowers/specs/2026-11-23-gepa-prompt-evolution-design.md`;
plan: `docs/superpowers/plans/2026-11-23-gepa-optimizer.md`.

## What it does

1. Reads the seed texts from the omnis checkout (`omnis_src`, default `../omnis`).
2. Starts `workers` bench servers (`squad-bench/setup-ab.sh`, `MODEL=tiered`),
   each with its own `fake_subagents.py`: the leader runs on the search model,
   its sub-agents are scripted.
   Optional before the search (both off by default):
   - `"synth": {"n": 9, "k": 5}` — task synthesis: the seed runs once on train,
     the reflection model (ledger kind `synth`) writes `n` new scripted tasks per
     agent that failed, in three versions (rule applies / does not apply / edge
     case); a filter rejects any task that shares an 8-word phrase with a train, val or
     held-out task (the generator sees the train examples' shape only, not their
     replies or patterns), hits the denylist, has an invalid script or no
     required fact / `expect_fake` gate, or dates a reply; the seed runs the rest
     `k` times and only tasks that both passed and failed join **train** (never
     val or held-out). Kept in `out/<name>/synth-tasks.json` (resume reuses it).
   - `"target_flips": true` — the seed runs `flip_k` times on train (after
     synthesis when both are on) and GEPA trains on the flipping tasks only.
3. GEPA evaluates candidates on the `train` and `val` tasks of `suites.json`:
   each candidate is written into the servers' user layer and hot-reloaded (a
   reload that does not take stops the run). Proposals come from the reflection
   model (`premium`) and are refused when they drop a rule of `keep/`, name a
   scenario detail, or grow past +30 % of the seed.
4. Stops at `max_metric_calls` or at `search_share` (default half) of `ceiling_usd`,
   whichever first; the rest is kept for the held-out check, which aborts if it
   reaches the ceiling. A task that fails twice for infrastructure reasons
   (bench, gateway, fake server) stops the run: fix and resume.
5. Runs the seed and the best candidate on the **held-out** tasks, on every
   model of the run (`repeat_heldout` times) — scripted tasks on fake
   sub-agents, the others (e.g. `tasks-leader-real.json`) on the real squad — and decides: adopt when no
   (agent, model) falls below the seed's 90 % bootstrap interval and one
   rises above it.
6. Writes `reports/gepa-<name>-<date>.md` and `gepa/out/<name>/best.patch`.
   **Nothing is applied to omnis**: review the patch and commit it by hand.

## Components

| Name | Text |
|---|---|
| `instruction:<agent>` | `registry/agents/<agent>/instruction.md` |
| `turn_reminder:<agent>` | `turn_reminder` of that agent's `agent.json` |
| `skill:<name>` | body of `registry/skills/<name>/SKILL.md` |
| `prompt:<id>` | omnis `prompt_overrides.json` (an omnis ref with `GET /api/prompts`); seed and reach come from that route, read from a throwaway server at `prepare`; the report shows the text diff and the patch leaves it out (the defaults live in Go) |

Every agent a component reaches needs an entry in `suites.json` with a
held-out set (or be listed in the run's `heldout_ok_missing`); otherwise the
run refuses to start.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r gepa/requirements.txt pytest
set -a; . ./.env; set +a
.venv/bin/python gepa/optimize.py denylist  gepa/runs/leader-system.json   # what proposals may not say
.venv/bin/python gepa/optimize.py calibrate gepa/runs/leader-system.json   # cost per evaluation
.venv/bin/python gepa/optimize.py run       gepa/runs/leader-system.json   # resumable: same command
```

`gepa/out/<name>/` holds the GEPA checkpoints, `ledger.jsonl` (dollars, kept
across a resume), `records.jsonl` (every bench record), `proposals.jsonl` (every
proposal and why it was refused), `run.log`, `best.json`, `best.patch`.

Tests: `.venv/bin/python -m pytest gepa -q` (no network).

## Campaigns of arms (`arms.py`)

`arms.py <campaign.json> [--only <arm>] [--parallel N]` runs phase B of the Rayo study
(`gepa/runs/campaign-rayo.json`): each arm adds feature keys to the target run
configs and runs `optimize.cmd_run` `runs` times per target, in-process, into
`gepa/out/<target>-<arm>-r<i>/` (a finished run's `result.json` is reused, so a
campaign resumes). After an arm, `campaign.decide_feature` compares its mean
held-out gain on `verdict_model` (candidate − seed, in points) and its cost per
run with the **reference arm** — vanilla, or the last arm whose feature was
kept: kept at ≥ +5 points on every target and ≤ 1.5× the cost, dropped at ≤ 0
on every target, undecided otherwise. A feature not kept is off for the arms
that follow. The arm's table is written (or replaced) in the `report`.

Budget: every ledger under `gepa/out/rayo-*` counts against `budget_usd`; a run
is not started when `run_estimate_usd` does not fit, and a started run's
`ceiling_usd` is the smaller of its config's and what is left.
`--only <arm>` runs one arm; earlier arms must already have their results.
`--parallel N` runs the missing runs of an arm N at a time, each in its own
process (`--unit <target>:<i>`, log in `gepa/out/<run>.arms.log`) on its own
ports (`port_base` + slot × 200); keep N × `workers` within the provider's
concurrency (Verda: 6, so `--parallel 2` with 3 workers). Runs started
together split what is left of the study budget (each ceiling ≤ remaining / N).
The arm is decided once all its runs have a result.

Result of the Rayo study (2026-12, `reports/gepa-rayo-phaseB-2026-12.md`): no
feature beat vanilla at 2 runs per target; `+rule` was 21 % cheaper for the
same gain, `+diagnose` gave the lowest gain (within noise).

## Measuring a hand-written text (`compare.py`)

`compare.py <run.json> --dry-run`, then `--model <ref>`: the shipped text against
one written by hand (`candidate` in the config, files in `gepa/harvest/`) on the
held-out tasks, no search. Rounds alternate the order of the two texts and are
kept in `gepa/out/<name>/round-*.json`, so a stopped run resumes. Report:
`reports/<name>-<model>-<date>.md`. First use:
`docs/superpowers/plans/2026-12-22-harvest-convergent-rules.md`.

## Other config keys and commands

- `"merge": "overlays/verda"` — a config dir laid under each worker's overlay
  (here: the Verda provider + `verda-ds` model).
- `"verdict_models"` — the models whose held-out rows decide adoption (default:
  every model not in `info_models`); `"info_models"` — models measured and
  reported only.
- `"mode": "rule"` — the proposer makes one ADD / NARROW / REMOVE rule edit per
  proposal instead of rewriting the text (length cap: parent + 400 chars per
  proposal, so the text can grow by that much at each accepted step).
- `"diagnose": {"reviewer": {model spec}, "offline": false}` — before
  reflection, the first wrong step of each failed record is diagnosed on the
  reflection model and checked by the reviewer (after a denylist guard); a
  kept cause is appended to that record's feedback, every record still reaches
  the proposer. At most `max_per_step` (6) diagnoses per reflection step
  (ledger kinds `diagnose`, `review`; kept rate in the report).
- `optimize.py headroom <run.json> [--k 5]` — runs the seed `k` times on each
  split and writes `reports/gepa-headroom-<name>-<date>.md` (mean, flipping
  tasks, whether the target has room to improve). Resumes per split.
