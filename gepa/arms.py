#!/usr/bin/env python3
"""Phase B of the Rayo study: run the arms of a campaign and decide each feature.

  arms.py <campaign.json> [--only <arm>]

campaign.json = {"targets": [run configs], "arms": [{"name", "features": {...}}],
                 "runs": 2, "budget_usd": 150, "run_estimate_usd": 5,
                 "verdict_model": "verda-ds", "report": "reports/gepa-rayo-phaseB-2026-12.md"}

Arms run in order; each run is `optimize.cmd_run` in-process on the target config
with the active features merged in, written to gepa/out/<target>-<arm>-r<i>/.
A finished run (its result.json) is never re-run, so an interrupted campaign
resumes. A feature the rule did not keep is off for the arms that follow. The
study budget covers every ledger under gepa/out/rayo-*: a run is not started
when the estimate does not fit, and a started run's ceiling is capped by what
is left. Needs the credentials in the environment (`set -a; . ./.env; set +a`).
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gepa_omnis import campaign as C  # noqa: E402
from gepa_omnis.ledger import Ledger  # noqa: E402

OUT = HERE / "out"
DEFAULT_REPORT = HERE.parent / "reports" / "gepa-rayo-phaseB-2026-12.md"


def _path(p, base):
    p = Path(p)
    return p if p.is_absolute() else (base / p)


def _load_targets(camp, base):
    import optimize
    return [optimize.load_config(_path(t, base)) for t in camp["targets"]]


def _run_one(tcfg, arm_name, i, feats, budget, estimate, run_fn, arm_features):
    rname = f"{tcfg['name']}-{arm_name}-r{i}"
    out = OUT / rname
    res_path = out / "result.json"
    if res_path.exists():
        return json.loads(res_path.read_text(encoding="utf-8"))
    led = out / "ledger.jsonl"
    already = Ledger(led).spent() if led.exists() else 0.0
    if already == 0.0 and not budget.allow(estimate):
        raise SystemExit(f"study budget: ${budget.remaining():.2f} left of ${budget.total:.0f}, a run is "
                         f"estimated at ${estimate:.2f}: not starting {rname}")
    if already > 0.0 and budget.remaining() <= 0:
        raise SystemExit(f"study budget of ${budget.total:.0f} spent: not resuming {rname}")
    cfg = dict(tcfg, **feats)
    cfg["name"] = rname
    cfg["ceiling_usd"] = C.run_ceiling(tcfg["ceiling_usd"], budget, already)
    print(f"arms: {rname} (ceiling ${cfg['ceiling_usd']:.2f}, features {sorted(feats)})", file=sys.stderr)
    res = run_fn(cfg)
    out.mkdir(parents=True, exist_ok=True)
    stored = {**res, "arm": arm_name, "target": tcfg["name"], "run": i,
              "features": feats, "arm_features": arm_features}
    res_path.write_text(json.dumps(stored, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return stored


def run_campaign(camp, run_fn, only=None, base=HERE.parent):
    arms = camp["arms"]
    names = [a["name"] for a in arms]
    if only is not None and only not in names:
        raise SystemExit(f"--only {only!r}: no such arm (arms: {', '.join(names)})")
    last = names.index(only) if only is not None else len(arms) - 1
    runs = int(camp.get("runs", 2))
    model = camp.get("verdict_model", "verda-ds")
    estimate = float(camp.get("run_estimate_usd", 5))
    budget = C.Budget(OUT, camp.get("budget_usd", 150))
    report = _path(camp["report"], base) if camp.get("report") else DEFAULT_REPORT
    targets = _load_targets(camp, base)

    summaries, decisions = {}, {}
    for idx, arm in enumerate(arms[:last + 1]):
        name = arm["name"]
        feats = C.base_features(arms, idx, decisions)
        feats.update(arm.get("features") or {})
        execute = only is None or name == only
        by_target = {}
        for tcfg in targets:
            results = []
            for i in range(1, runs + 1):
                if not execute and not (OUT / f"{tcfg['name']}-{name}-r{i}" / "result.json").exists():
                    raise SystemExit(f"arm {name!r} has no result for {tcfg['name']} run {i}: "
                                     f"run it before --only {only}")
                results.append(_run_one(tcfg, name, i, feats, budget, estimate, run_fn,
                                        arm.get("features") or {}))
            by_target[tcfg["name"]] = C.summarize_arm(results, model)
        summaries[name] = by_target
        ref = C.reference_arm(arms, idx, decisions)
        decision = None
        if ref is not None and arm.get("features"):
            decision = C.decide_feature(summaries[ref], by_target)
            decisions[name] = decision
        if execute:
            C.write_arm_block(report, name, C.arm_table(name, by_target, ref, decision))
            print(f"arms: {name} -> {decision or 'baseline'}", file=sys.stderr)
    return {"summaries": summaries, "decisions": decisions, "spent": budget.spent()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("campaign")
    ap.add_argument("--only", help="run this arm only (earlier arms must have their results)")
    a = ap.parse_args()
    import optimize
    camp = json.loads(Path(a.campaign).read_text(encoding="utf-8"))
    res = run_campaign(camp, optimize.cmd_run, only=a.only)
    print(json.dumps({"decisions": res["decisions"], "spent": round(res["spent"], 2)}, indent=1))


if __name__ == "__main__":
    main()
