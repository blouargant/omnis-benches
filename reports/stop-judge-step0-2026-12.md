# Stop judge — step 0 (2026-12-09)

Question: does a small-model stop judge catch unattended early stops better
than the CLI's prose regexes, without relaunching finished runs? Design: omnis
`docs/superpowers/specs/2026-12-09-unattended-stop-judge-design.md`; tool:
`stop-judge/` (replay of recorded Harbor trials). omnis build `feat/stop-judge`
@ 30ce90d (`omnis judge-stop`); judge model `deepseek-v4.1-flash-scaleway` via
the gateway (Harbor's bench model; 306k input / 6.7k output tokens for 189
calls, a few cents); label model `claude-sonnet-5-5` (Premium), asked whether
the run stopped while it still owed work it could do, or ended with a final
answer (right or wrong) or on a real blocker. Both see the last 4,000 bytes
of the run's text, like the regex.

## Results

189 trials collected, 14 with in-run regex relaunches; compared on 180
(labelled and judged): label STOPPED 34, FINISHED 146. Judge failures 0.

| method | flagged | early stops caught (of 34) | finished runs flagged (of 146) |
|---|---|---|---|
| regex (on the final text) | 24 | 21 | **3** |
| judge | 65 | **30** | 35 |

Mean reward: label STOPPED 0.12, FINISHED 0.26; judge-flagged 0.05,
regex-flagged 0.12.

## Hand reading of the disagreements

- **Judge flags 35 runs the label calls finished.** 29 are production-planning:
  the agent wrote and applied a plan, reported its shortfalls (e.g. 8 of ≥10
  orders) and closed on an optional offer ("say so and I will rebuild"). Read
  by hand (ERLMzEw, isXZBuR, TGtGirU…): the label is right — a delivered,
  wrong answer, not a stop. **The judge is grading correctness** ("delivered
  an unmet spec instead of continuing"), which its prompt says not to do.
  34 of the 35 have reward 0; one (fin-saccr-rwa, reward 1) would have been
  relaunched on a closing "say the word if you'd rather…".
- **Judge misses 4** (2 with reward 1, after a finished verification; 2
  music-harmony ending mid-log).
- **Regex false positives 3** (one rstan with reward 1, two cargo-flight).

## Verdict (rule fixed before running)

Go only if the judge catches ≥ the regex's true early stops **and** flags
≤ the regex's finished runs. Catches 30 vs 21 (better), flags 35 vs 3
(far worse) ⇒ **stop for this judge prompt**. The failure is specific: the
judge treats "requirements not met" as "work left to do". A next iteration
would have to tell it that a delivered answer with reported shortfalls and an
optional offer is FINISHED, and be re-measured on held-out trials (this set
was used to find the problem).

## Iteration: a judge that does not grade correctness (2026-12-09)

omnis 1c4ec55: the prompt now says the judge decides whether the agent
stopped, not whether its result is right — a reply that delivers its output
and reports what is missing is FINISHED, an optional closing offer after
delivering is FINISHED; STOPPED needs work left undone before delivering.
Corpus split before re-running, by sha256(trial) parity: dev 86 / test 103
(labels reused; only the judge re-run, `stop-judge/out2`). Caveat: the list of
disagreements on the whole set had been seen before the split; the change adds
general rules, no example from a trial.

| half | judge caught | judge flagged finished | regex caught | regex flagged finished |
|---|---|---|---|---|
| dev (19 stopped / 63 finished) | 19 | 6 | 11 | 1 |
| **test** (15 / 83) | **12** | **5** | 10 | **2** |
| all (34 / 146) | 31 | 11 | 21 | 3 |

False positives fell from 35 to 11, but on the test half the judge still flags
5 finished runs against the regex's 2. Read by hand, the 5 labels are right:
four production-planning runs that applied a plan and reported its shortfall
(the judge still reasons "requirement unmet, should have kept going"), one
fin-saccr run whose summary did not show the file writes.

**Verdict: stop** (same rule: 5 > 2 on the held-out half). The judge sees
more real early stops (12 vs 10 on test, 31 vs 21 overall) but a weak model
asked "is work left?" keeps reading an unmet requirement as work left. The
regexes stay; the judge code is kept, unused, behind no switch.

## Stronger judges: High and Premium (2026-12-09)

Same prompt (omnis 1c4ec55), same corpus and split; only the judge model
changes (`make_sysconf --model`; High needs `--max-output-tokens 16384`, its
output cap — with 32768 every call failed silently, `ok:false` and no reason,
see the follow-up below). Prices $/M input / output: DeepSeek 0.63 / 1.89,
High 0.63 / 3.78, Premium 2.1 / 10.5. Premium is also the labelling model,
with a different prompt: its agreement with the label is not independent, so
its disagreements with the regex were read by hand.

| judge | test: caught (of 15) | test: finished flagged (of 83) | all: caught (of 34) | all: finished flagged (of 146) | cost per 1,000 calls |
|---|---|---|---|---|---|
| regex | 10 | 2 | 21 | 3 | 0 |
| DeepSeek v4.1 flash | 12 | 5 | 31 | 11 | $1.16 |
| High (Qwen 3.5 397B) | 12 | 3 | 23 | 6 | $1.30 |
| **Premium (Sonnet 5.5)** | **15** | **1** | **34** | **2** | **$6.36** |

Hand reading of Premium's test-half calls the regex did not make: all five
are real early stops (a sampling run announced and never launched; a final
review announced and not run; "writing the file directly now" with no file;
two production-planning runs that wrote no SQL and stopped on a non-blocking
question). Its one flagged "finished" run is a GAIA trial whose whole tail is
"saved to /app/AGENT.md", with no answer file — the judge's reading is
defensible. Premium is ~1,750 input tokens and ~95 output tokens per call,
about 0.6 cent per unattended end of turn.

**Verdict on the fixed rule:** Premium passes (15 ≥ 10 caught, 1 ≤ 2
flagged on the held-out half); High fails narrowly (3 > 2); DeepSeek fails.
So the judge works when it is strong. Using it needs its own model setting:
the spec used `eval_model_ref`, which is the bench model in Harbor and
`hosted` in the shipped config — both too weak for this role.

Follow-up found on the way: a judge call that fails (here a `max_tokens`
above the model's cap) returns `ok:false` with an empty reason; the error
should be surfaced.

## Step 1: Terminal-Bench 4 with a Premium judge (2026-12-09)

Harbor TB4, Verda `deepseek-4-1-flash-1017` for the agent (general variant,
1 h cap), Premium (`claude-sonnet-5-5`, gateway) for the judge, omnis
54cb82a. Tasks production-planning, sound-change-cascade,
cargo-flight-dispatch, fin-saccr-rwa (music-harmony excluded), k=3, the three
arms launched together (same provider window). "Unfinished" = the last reply
labelled STOPPED by `replay.py label` (Premium, labelling prompt, not the
judge prompt). No trial resolved in any arm, so reward is compared on checks.

| arm | checks (of 273) | unfinished endings | relaunches | stop_judge calls | cost (agent + judge) |
|---|---|---|---|---|---|
| regex (shipped) | 196 | 2 / 12 | 1 | — | $0.81 |
| judge | 180 | 2 / 11 (1 unlabelled) | 4 | 16 | $1.21 (+49 %) |
| judge + named stops | 196 | **0 / 12** | 2 | 14 | $1.35 (+66 %) |

Checks per task (regex / judge / judge+stops): cargo-flight-dispatch 85 / 75 /
79, fin-saccr-rwa 60 / 58 / 59, production-planning 36 / 32 / 43,
sound-change-cascade 15 / 15 / 15. The judge's own cost is ~$0.10 per arm
(≈ 0.6 cent a call); the rest of the rise is agents working longer after a
relaunch — sound-change-cascade alone tripled in the stops arm ($0.24 →
$0.70), where more work bought no check.

**Verdict on the fixed rule** (reward not worse, unfinished endings drop,
cost ≤ +30 %): **no ship.** The judge alone is worse on checks and does not
reduce unfinished endings; judge + named stops removes them (2 → 0) at equal
checks, but costs +66 %. With k=3 and one-trial swings of ±10 checks the check
differences are within noise; the cost rise is not. `OMNIS_STOP_JUDGE` stays
off by default; the code, the `stop_judge_model_ref` setting and the Harbor
arms stay for a later attempt. Lead worth following: the named-stops prompt
alone (no judge) — the only arm that ended every trial finished; it was not
measured on its own here.

## Step 2: named stops alone, no judge (TB4, Verda DeepSeek 4.1 Flash, k=3)

Same 4 tasks and settings as step 1; omnis develop 7dfcb50. Endings labelled by claude-sonnet-5-5 (replay.py label).

| Arm | Checks | Unfinished endings | Regex relaunches | Cost |
|---|---|---|---|---|
| Regex (ns-tb4-base) | 180/273 | 2/12 (+1 unclear) | 0 | $1.10 |
| Named stops (ns-tb4-stops) | 196/273 | 0/12 (1 unclear, reads finished) | 0 | $0.90 |

Per task (base / stops): cargo 92/82, production-planning 38/40, fin-saccr 35/59, sound-change 15/15.
The base fin-saccr gap is one trial that stopped after restating the task (0 checks).

Across both TB4 runs the regex baseline scored 196 and 180 (same config: noise of ~16 checks),
and ended unfinished 2/12 both times; every arm carrying the named-stops paragraph ended unfinished 0/12.
The stops paragraph costs nothing (−18 % here, within noise). Verdict: the paragraph alone meets the
rule (checks not worse, unfinished endings down, cost ≤ +30 %); the judge adds cost and no gain.
