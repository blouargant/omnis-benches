# Prompt profiles — step 0

Do strong models need omnis's loud scaffold texts? Step 0 compares the
**current** texts with a **light** set on `premium` and `balanced`, with the
existing tools only, before any profile code is built. Design: omnis
`docs/superpowers/specs/2026-12-09-prompt-profiles-design.md` ("Measurement").

## The light set

`squad-bench/profiles/light/` is an omnis user-layer overlay (`OVERLAY=` of
`setup-ab.sh`, `--merge` of `fake_overlay.py`, `OVERLAY=` of `prompt-size/run.sh`):

- `prompt_overrides.json`: `memory.reminder` empty (the per-message memory
  reminder is dropped), and `memory.rules`, `block.choice`, `block.subagents`
  reworded at normal volume: same rules, same reasons, no capitals or emphasis.
- `registry/agents/leader/agent.json`: `{"turn_reminder": ""}` (the System
  leader's per-message reminder is dropped).

An empty override drops a scaffold only on the omnis branch
`feat/prompt-profiles` (commit 52c5e0b or later): build that ref. `batchCallsRule`
(inside `contract.root`) is not part of the light set.

## The four arms

| Arm | Model | Texts | setup-ab.sh |
|---|---|---|---|
| P-cur | premium | current | `MODEL=ref:premium` |
| P-light | premium | light | `MODEL=ref:premium OVERLAY=squad-bench/profiles/light` |
| B-cur | balanced | current | `MODEL=ref:balanced` |
| B-light | balanced | light | `MODEL=ref:balanced OVERLAY=squad-bench/profiles/light` |

From the `omnis-benches` root, credentials loaded (`set -a; . ./.env; set +a`),
omnis at `../omnis` (the branch `feat/prompt-profiles` is a ref there):

```bash
W=$(mktemp -d); REF=feat/prompt-profiles; L=squad-bench/profiles/light
MODEL=ref:premium                squad-bench/setup-ab.sh $W P-cur   $REF 18811
MODEL=ref:premium  OVERLAY=$L    squad-bench/setup-ab.sh $W P-light $REF 18812
MODEL=ref:balanced               squad-bench/setup-ab.sh $W B-cur   $REF 18813
MODEL=ref:balanced OVERLAY=$L    squad-bench/setup-ab.sh $W B-light $REF 18814
```

Check each arm before trusting it: the `models` block of a record must carry
the arm's prices (the single-model override took), and on a light arm
`curl -s -H 'Authorization: Bearer bench' http://127.0.0.1:18812/api/prompts`
must show the four overrides.

## Benches (3 runs per task per arm)

For each arm `A` on port `P`:

```bash
S=http://127.0.0.1:$P
python3 squad-bench/bench.py --server $S --token bench --tasks squad-bench/tasks-prompt-ab.json \
  --suite --repeat 3 --nonce --out runs-pp-ab.jsonl
python3 squad-bench/bench.py --server $S --token bench --tasks squad-bench/tasks-leader-real.json \
  --suite --repeat 3 --nonce --out runs-pp-leader-real.jsonl
python3 squad-bench/memory_bench.py --server $S --token bench --repeat 3 --squad system \
  --label $A --out runs-pp-memory.jsonl
python3 squad-bench/memory_quality.py --server $S --token bench --repeat 3 \
  --label $A --out runs-pp-memory-quality.jsonl
```

`--nonce` defeats the gateway response cache; the memory benches use a fresh
collection name per run, which does the same. `--squad system` pins the memory
sessions to the System leader, so the light `memory.rules` is measured on the
agent whose `turn_reminder` was dropped (the router would send "remember…" to the
Helper); `memory_quality.py` has no squad option and runs routed. bench.py
records carry no label: tag the file per arm (`runs-pp-ab-$A.jsonl`) or keep one
file per arm.

### Leader vs scripted sub-agents (`-fake`, `-direct`)

The fakes need `MODEL=tiered` and `fake_overlay.py` (see README-leader-fake.md).
The arm is "leader on X, sub-agents scripted"; `--merge` adds the light set to
the overlay (the leader file keeps its `model_ref` and gains `turn_reminder: ""`).
The fake server holds one scenario at a time: run the arms one after the other.

```bash
python3 squad-bench/fake_subagents.py 18770 &
F=investigator,summariser,helper,linux_admin
for X in premium balanced; do
  python3 squad-bench/fake_overlay.py --sys ../omnis --fake $F --port 18770 \
    --leader leader --leader-model $X --out $W/fake-$X-cur
  python3 squad-bench/fake_overlay.py --sys ../omnis --fake $F --port 18770 \
    --leader leader --leader-model $X --merge $L --out $W/fake-$X-light
done
# one arm at a time, e.g. P-light:
MODEL=tiered OVERLAY=$W/fake-premium-light squad-bench/setup-ab.sh $W F-P-light $REF 18821
for T in tasks-leader-fake.json tasks-leader-fake-direct.json; do
  python3 squad-bench/bench.py --server http://127.0.0.1:18821 --token bench \
    --tasks squad-bench/$T --suite --repeat 3 --nonce --fake http://127.0.0.1:18770 \
    --out runs-pp-fake-P-light.jsonl
done
squad-bench/setup-ab.sh $W F-P-light stop
```

### Fixed prompt (`prompt-size/`)

The model does not matter there (every agent is on the `probe` model): two runs.

```bash
prompt-size/run.sh ../omnis/.claude/worktrees/prompt-profiles out-pp-cur
OVERLAY=$PWD/squad-bench/profiles/light \
  prompt-size/run.sh ../omnis/.claude/worktrees/prompt-profiles out-pp-light
```

It counts only the first request's system text and tool declarations, so it
cannot see the two dropped reminders: report their static size separately
(characters of `memory.reminder` and the leader's `turn_reminder` × user messages).

Stop the arms: `squad-bench/setup-ab.sh $W <arm> stop`.

## Runs and rule details (fixed before running)

3 runs per task per arm (known run-to-run spread; 2 is too few). Quality is
judged **per task on the median of its runs**. Cost gain is judged on the
real-model benches pooled (`prompt-ab`, `leader-real`, memory); on the fake
benches, where sub-agent cost is scripted, the gain is judged on leader tool
calls and leader tokens. A gain in tool calls does not count if cost rises.

## Decision rule (copied from the spec, fixed before running)

- **Go** if P-light is not worse than P-cur on quality (correct / facts /
  memory score within one task or one point per bench) **and** is cheaper by
  ≥10 % in cost or tool calls, paired.
- **Stop** if P-light is worse on quality or gains under 10 %: record it in
  the backlog; nothing is built.
- B-light vs B-cur decides **whether profiles are needed at all**: if
  B-light is also not worse, change the defaults for everyone instead of
  building profiles (simpler); if B-light is worse, build profiles.
