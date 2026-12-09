# stop-judge: Step 0 replay

Replays the endings of past Harbor trials (`harbor/jobs/<job>/<trial>/agent/omnis.txt`,
`omnis.stderr`, `instruction.md`, `verifier/reward.{txt,json}`) through the omnis stop judge
(`omnis judge-stop`) and compares it with the shipped regex and a strong-model label.
Spec: omnis `docs/superpowers/specs/2026-12-09-unattended-stop-judge-design.md`.

```bash
set -a; . ./.env; set +a                      # OPENAI_BASE_URL / OPENAI_API_KEY
python3 stop-judge/replay.py collect          # no model call -> stop-judge/out/corpus.jsonl
python3 stop-judge/replay.py judge --omnis ../omnis/bin/omnis --sysconf DIR
python3 stop-judge/replay.py label            # --label-model claude-sonnet-5-5 (gateway Premium)
python3 stop-judge/replay.py report           # -> stop-judge/out/report.md
```

`DIR` is a system config where every agent and `eval_model_ref` is the bench model; build it with
`harbor/make_sysconf.py --src <omnis src.tar> --out DIR --model <bench model>` (see `harbor/README.md`).
The judge runs with `OMNIS_CONFIG_PATH` unset and `OMNIS_SYSTEM_CONFIG_DIR=DIR`.

Steps are resumable: a record that already has the step's field is skipped (`judge` and `label`
cost money); a failed label (empty) is retried. `--workers N` (default 4). Trials without
`omnis.txt` or without a verifier result are skipped. `out/` is git-ignored.
Tests: `python3 -m unittest discover -s stop-judge`.
