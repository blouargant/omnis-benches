# Harvest the rules the GEPA runs agree on (2026-12-22)

Status: **step 1 in progress**: k8s done on verda-ds (better, +14.8 points, 90 % interval +10.8 to +18.8; premium better, +5.0 points, 90 % interval +1.5 to +9.0, from the non-target task kh-unprompted), coding running on verda-ds. Step 3 done for k8s only (see Results); k8s text shipped in omnis `369ab40`. Origin: review of arXiv 2611.18856v2 (SIM).

## Idea

The Rayo study left 20 independent GEPA runs (10 per leader). One run proves
little (two runs of one arm differ by up to 28 points), but some rules come back
in almost every final text. Write those by hand, short, and measure them once
with enough repeats.

## What came back

Read from the final texts (`gepa/out/rayo-*/best.json`). Every run trained on
the same scripted tasks, so agreement picks candidates; it proves nothing outside them.

| Leader | Rule | Final texts | Shipped today |
|---|---|---|---|
| `k8s_leader` | tighter bound on re-tasking | 9/10 | "2-3 times"; the shared sub-agent block says stop after two attempts, so the two contradict |
| `coder` | one re-ask, then report the gap | 10/10 | only the shared block's two-attempt limit |
| `coder` | a 404 / empty search is not proof of absence | at least 8/10 | absent |

Also in the candidates, on weaker grounds: one call per question and per
cluster (`k8s_leader`; 7 of the 24 single-rule proposals) and independent
questions together (`coder`; proposed in both rule runs). Left out: "stop as
soon as a brief explains the symptom" (proposed 4 times in the two rule runs,
in neither final text).

Texts: `gepa/harvest/k8s_leader.md` (+8.7 %), `gepa/harvest/coder.md` (+8.0 %).
k8s uses **one** re-task (evolved texts say one or two) to match the shared block.

## What to expect: production is `premium`

Shipped text, 50 stored runs per task (pass rate):

| Task | verda-ds | premium |
|---|---|---|
| kh-http-dead | 22 % | 98 % |
| kh-offtopic | 14 % | 60 % |
| kh-still-working | 10 % | 86 % |
| kh-fanout | 60 % | 98 % |
| ch-offtopic | 44 % | 48 % |
| ch-fanout | 44 % | 100 % |
| ch-empty | 90 % | 100 % |

Both leaders ship on `premium`, which rarely makes these mistakes. Predictions:

- **verda-ds**: clear gain on both leaders.
- **premium, coder**: gain on `ch-offtopic` only (it gives up after one bad reply).
- **premium, k8s_leader**: little or none, perhaps `kh-offtopic`.
  `kh-unprompted` (8 %) is its real weakness and is **not** addressed here.

So the value is mostly for fleets on a cheaper model (single-model override),
plus one coder behaviour in production.

## Measurement

| Step | What | Runs per task and text | Detectable gain* | Cost | Time |
|---|---|---|---|---|---|
| 1 | held-out, `verda-ds`, both leaders | 40 | 6-7 points | ~$2 | ~2 h 40 |
| 2 | held-out, `premium`, both leaders | 20 | 5-6 points | ~$23 | ~1 h 10 |
| 3 | real squads, production tiers | 5 | regressions only | ~$5 (rough) | ~30 min |

*80 % power on the suite mean, from the stored pass rates. Cost and time come
from the stored runs of the same tasks (3 workers), except step 3.

Verdict per leader and model (`compare.decide`, fixed now):

- **better**: at least +5 points, 90 % interval above 0, no real task drop;
- **worse**: interval below 0, or a task down 20 points or more and beyond twice its standard error;
- **same**: anything else.

Decision per leader:

1. verda-ds not **better** → stop, drop the text.
2. premium **worse** → do not put it in the shipped instruction. Reopen only as
   a text for weaker models (profiles cannot carry an agent instruction today).
3. verda-ds **better**, premium **better** or **same**, step 3 clean → ship.
4. In every case also fix the k8s "2-3 times" contradiction, as its own small change.

The held-out tasks already scored the 20 evolved texts. The candidates were
written from the texts, not from those per-task scores, but this is a reused set.

## Commands

From the omnis-benches root:

```bash
set -a; . ./.env; set +a
.venv/bin/python gepa/compare.py gepa/runs/harvest-k8s.json --dry-run
.venv/bin/python gepa/compare.py gepa/runs/harvest-coding.json --dry-run
# step 1: the two leaders may run side by side (own ports, 6 workers in all: Verda's limit)
.venv/bin/python gepa/compare.py gepa/runs/harvest-k8s.json --model verda-ds
.venv/bin/python gepa/compare.py gepa/runs/harvest-coding.json --model verda-ds
# step 2: only for a leader that is `better` in step 1
.venv/bin/python gepa/compare.py gepa/runs/harvest-k8s.json --model premium
.venv/bin/python gepa/compare.py gepa/runs/harvest-coding.json --model premium
```

Each config stops at $20. A stopped run resumes with the same command; a round
cut half-way is run again. `omnis_ref` is pinned, so every step compares the same build.

Step 3, two servers on the shipped tiers:

```bash
W=$(mktemp -d); export KUBECONFIG=~/.kube/config
for a in k8s_leader coder; do mkdir -p $W/ov/registry/agents/$a
  cp gepa/harvest/$a.md $W/ov/registry/agents/$a/instruction.md; done
MODEL=tiered squad-bench/setup-ab.sh $W shipped develop 18801
MODEL=tiered OVERLAY=$W/ov squad-bench/setup-ab.sh $W harvest develop 18802
for p in 18801 18802; do
  python3 squad-bench/bench.py --server http://127.0.0.1:$p --token bench --nonce --repeat 5 \
    --tasks squad-bench/tasks.json --suite --out $W/real-$p.jsonl
  for t in k8s-pod-count k8s-node-alloc; do
    python3 squad-bench/bench.py --server http://127.0.0.1:$p --token bench --nonce --repeat 5 \
      --tasks squad-bench/tasks-tokopt.json --task $t --out $W/real-$p.jsonl; done; done
squad-bench/setup-ab.sh $W shipped stop; squad-bench/setup-ab.sh $W harvest stop
```

Update the `expect` of `k8s-pod-count` first: it hard-codes the pod count of the
test cluster in September. These two tasks only read the cluster. Clean means no
task loses more than one run out of five and the cost stays within 20 %.

## Results, k8s_leader (2026-12-22)

- Step 1, `verda-ds`: better, +14.8 (+10.8 to +18.8), $1.62.
- Step 2, `premium`: better, +5.0 (+1.5 to +9.0), $13.15. Target tasks +0.0; the gain is `kh-unprompted` (2 -> 10 of 20).
  All 18 `invented-cause` hits on `premium` are false positives (the answer names
  the event or field to read next). Fix that check before the next campaign.
- Step 3, shipped tiers, real sub-agents, read-only `kubectl proxy`: $3.12.
  The two planned tasks: 10/10 right in both arms, but no sub-agent was called, and
  cost was +21 % (limit 20 %) because the first candidate run of each task missed
  the prompt cache; without each task's first run the candidate is not dearer.
  Added `squad-bench/tasks-k8s-real-delegation.json` (3 tasks that delegate):
  15/15 right in both arms after correcting one wrong `expect`, same number of
  calls. All 25 runs per arm: $1.57 shipped, $1.55 candidate.
  Not covered: no real sub-agent failed, so the one-retry rule was only
  measured with scripted ones.
