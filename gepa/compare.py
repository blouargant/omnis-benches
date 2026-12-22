#!/usr/bin/env python3
"""Measure a hand-written text against the shipped one on the held-out tasks.

  compare.py <run.json> --dry-run            check the texts, print sizes and call counts (no model call)
  compare.py <run.json> --model <ref>        run the rounds of that model (resumable), write the report

The run config is an optimize.py one plus `candidate` ({component: file under
gepa/}), `targets` (held-out task ids the change is predicted to fix) and
`rounds` ({model: n}). A round runs both texts `repeat_heldout` times per task;
the order of the two texts swaps every round. Nothing is written to omnis.
"""
import argparse
import datetime
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import optimize  # noqa: E402
from gepa_omnis import components, guards  # noqa: E402
from gepa_omnis.ledger import Ledger  # noqa: E402
from gepa_omnis.verdict import suite_mean  # noqa: E402

GAIN, TASK_DROP = 0.05, 0.20


def diff_interval(base, cand, level=0.90, n=4000, seed=0):
    """Bootstrap interval of (candidate - shipped) suite mean, repeats resampled within each task."""
    rng = random.Random(seed)

    def draw(by_task):
        return sum(sum(rng.choices(v, k=len(v))) / len(v) for v in by_task.values()) / len(by_task)
    d = sorted(draw(cand) - draw(base) for _ in range(n))
    cut = (1 - level) / 2
    return d[int(cut * n)], d[min(int((1 - cut) * n), n - 1)]


def real_drop(b, c):
    """The task falls by 20 points or more, and by more than twice the standard
    error (rates smoothed, so 5/5 is not read as certain)."""
    drop = sum(b) / len(b) - sum(c) / len(c)
    var = sum((p := (sum(v) + 1) / (len(v) + 2)) * (1 - p) / len(v) for v in (b, c))
    return drop >= TASK_DROP - 1e-9 and drop > 2 * var ** 0.5


def decide(base, cand, targets):
    """better: gain >= 5 points, interval above 0, and no task really drops.
    worse: interval below 0, or a real drop. Else same."""
    rate = {t: (sum(base[t]) / len(base[t]), sum(cand[t]) / len(cand[t])) for t in base}
    gain = suite_mean(cand) - suite_mean(base)
    lo, hi = diff_interval(base, cand)
    drops = sorted(t for t in rate if real_drop(base[t], cand[t]))
    hit = [t for t in rate if t in targets]
    verdict = ("worse" if hi < 0 or drops else "better" if gain >= GAIN and lo > 0 else "same")
    return {"verdict": verdict, "gain": gain, "lo": lo, "hi": hi, "drops": drops, "rate": rate,
            "target_gain": sum(rate[t][1] - rate[t][0] for t in hit) / len(hit) if hit else None}


def merge(rounds):
    base, cand = {}, {}
    for r in rounds:
        for store, side in ((base, "base"), (cand, "cand")):
            for task, passes in r[side].items():
                store.setdefault(task.rsplit(":", 1)[-1], []).extend(passes)
    return base, cand


def shipped(cfg):
    """The shipped texts at `omnis_ref`, the build under test: the omnis working
    tree may have moved on (even to the candidate itself)."""
    with tempfile.TemporaryDirectory() as tmp:
        tar = subprocess.run(["git", "-C", cfg["omnis_src"], "archive", cfg["omnis_ref"], "registry"],
                             check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=tar, check=True)
        return components.read_seed(Path(tmp), cfg["components"], None)


def load(path):
    cfg = optimize.load_config(path)
    prep = optimize.prepare(cfg)
    prep["seeds"] = shipped(cfg)
    cand = {c: (HERE / f).read_text(encoding="utf-8") for c, f in cfg["candidate"].items()}
    if set(cand) != set(prep["seeds"]):
        raise SystemExit("`candidate` must name exactly the run's components")
    ids = {i.task_id for i in prep["split"]["heldout"]}
    if set(cfg["targets"]) - ids:
        raise SystemExit(f"unknown target tasks: {sorted(set(cfg['targets']) - ids)}")
    return cfg, prep, cand


def dry_run(cfg, prep, cand):
    ok = True
    for c, text in cand.items():
        seed = prep["seeds"][c]
        found = guards.leaks(text, prep["deny"])
        same = text.strip() == seed.strip()
        ok = ok and not found and not same and not guards.too_long(text, seed)
        print(f"{c}: {len(seed)} -> {len(text)} chars ({len(text) / len(seed) - 1:+.1%}); "
              f"scenario names: {found or 'none'}; changed: {not same}")
    n = len(prep["split"]["heldout"])
    for m, r in cfg["rounds"].items():
        k = r * cfg["repeat_heldout"]
        print(f"{m}: {n} tasks x {k} runs x 2 texts = {n * k * 2} evaluations")
    return ok


def run(cfg, prep, cand, model):
    out = HERE / "out" / cfg["name"]
    out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out / "ledger.jsonl")
    one = dict(cfg, verdict_models=[model], info_models=[])
    done = []
    for i in range(cfg["rounds"][model]):
        path = out / f"round-{model}-{i}.json"
        if not path.exists():
            first, second = (cand, prep["seeds"]) if i % 2 else (prep["seeds"], cand)
            a, b = optimize._heldout_phase(one, dict(prep, seeds=first), out, ledger, second)
            a, b = ({t: v for d in s.values() for t, v in d.items()} for s in (a, b))
            path.write_text(json.dumps({"base": b if i % 2 else a, "cand": a if i % 2 else b}))
        done.append(json.loads(path.read_text()))
    base, new = merge(done)
    d = decide(base, new, cfg["targets"])
    date = datetime.date.today().isoformat()
    lines = [f"# {cfg['name']} on `{model}` ({date})", "",
             f"Verdict: **{d['verdict']}** — {d['gain'] * 100:+.1f} points "
             f"(90 % interval {d['lo'] * 100:+.1f} to {d['hi'] * 100:+.1f}); "
             f"target tasks {d['target_gain'] * 100:+.1f}. Spend so far: ${ledger.spent():.2f}.", "",
             "| task | target | shipped | candidate |", "|---|---|---|---|"]
    lines += [f"| {t} | {'yes' if t in cfg['targets'] else ''} | {sum(base[t])}/{len(base[t])} | "
              f"{sum(new[t])}/{len(new[t])} |" for t in sorted(base)]
    path = HERE.parent / "reports" / f"{cfg['name']}-{model}-{date}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"report: {path}\nverdict: {d['verdict']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("config")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--model")
    a = ap.parse_args()
    cfg, prep, cand = load(a.config)
    if a.dry_run:
        raise SystemExit(0 if dry_run(cfg, prep, cand) else 1)
    if a.model not in cfg["rounds"]:
        raise SystemExit(f"--model must be one of {sorted(cfg['rounds'])}")
    run(cfg, prep, cand, a.model)


if __name__ == "__main__":
    main()
