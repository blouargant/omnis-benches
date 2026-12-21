#!/usr/bin/env python3
"""Phase B of the Rayo study: run the arms of a campaign and decide each feature.

  arms.py <campaign.json> [--only <arm>] [--parallel N]

With --parallel N, the missing runs of an arm (one per target and repetition)
run N at a time, each in its own process (`--unit <target>:<i>`) on its own
ports (the target's port_base + slot * PORT_STEP); the arm is decided once all
of them have their result. N x the targets' workers must stay within the
provider's concurrency (Verda: 6, so N=2 with 3 workers).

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
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gepa_omnis import campaign as C  # noqa: E402
from gepa_omnis.ledger import Ledger  # noqa: E402

OUT = HERE / "out"
DEFAULT_REPORT = HERE.parent / "reports" / "gepa-rayo-phaseB-2026-12.md"
PORT_STEP = 200     # a slot's ports: 3 workers use 6, the prompt catalogue worker index 90 uses +180


def _path(p, base):
    p = Path(p)
    return p if p.is_absolute() else (base / p)


def _load_targets(camp, base):
    import optimize
    return [optimize.load_config(_path(t, base)) for t in camp["targets"]]


def _run_one(tcfg, arm_name, i, feats, budget, estimate, run_fn, arm_features, port_offset=0, share=1):
    rname = f"{tcfg['name']}-{arm_name}-r{i}"
    out = OUT / rname
    res_path = out / "result.json"
    if res_path.exists():
        return json.loads(res_path.read_text(encoding="utf-8"))
    led = out / "ledger.jsonl"
    already = Ledger(led).spent() if led.exists() else 0.0
    if already == 0.0 and not budget.allow(estimate * share):
        raise SystemExit(f"study budget: ${budget.remaining():.2f} left of ${budget.total:.0f}, a run is "
                         f"estimated at ${estimate:.2f}: not starting {rname}")
    if already > 0.0 and budget.remaining() <= 0:
        raise SystemExit(f"study budget of ${budget.total:.0f} spent: not resuming {rname}")
    cfg = dict(tcfg, **feats)
    cfg["name"] = rname
    cfg["port_base"] = int(tcfg.get("port_base", 18900)) + port_offset
    cfg["ceiling_usd"] = C.run_ceiling(tcfg["ceiling_usd"], budget, already, share)
    print(f"arms: {rname} (ceiling ${cfg['ceiling_usd']:.2f}, features {sorted(feats)})", file=sys.stderr)
    res = run_fn(cfg)
    out.mkdir(parents=True, exist_ok=True)
    stored = {**res, "arm": arm_name, "target": tcfg["name"], "run": i,
              "features": feats, "arm_features": arm_features}
    res_path.write_text(json.dumps(stored, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return stored


def _launch(campaign_path, arm, unit, slot, share):
    """Run one unit in a child process; its log goes next to the run's output."""
    tname, i = unit
    log = OUT / f"{tname}-{arm}-r{i}.arms.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(Path(__file__).resolve()), str(campaign_path), "--only", arm,
           "--unit", f"{tname}:{i}", "--port-offset", str(slot * PORT_STEP),
           "--budget-share", str(share)]
    with log.open("a") as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode


def _run_parallel(missing, parallel, launch):
    """Run the units N at a time; a unit keeps the slot it was given (distinct ports)."""
    free = list(range(parallel))
    import threading
    lock = threading.Lock()

    def one(unit):
        with lock:
            slot = free.pop(0)
        try:
            return unit, launch(unit, slot)
        finally:
            with lock:
                free.append(slot)
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        codes = list(pool.map(one, missing))
    failed = [f"{t}:{i} (exit {c})" for (t, i), c in codes if c != 0]
    if failed:
        raise SystemExit("arms: runs failed: " + ", ".join(failed) + " (see gepa/out/*.arms.log)")


def run_campaign(camp, run_fn, only=None, base=HERE.parent, unit=None, port_offset=0,
                 parallel=1, launch=None, share=1):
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
        if execute and unit is not None:
            tcfg = next((t for t in targets if t["name"] == unit[0]), None)
            if tcfg is None:
                raise SystemExit(f"--unit {unit[0]}: no such target")
            _run_one(tcfg, name, unit[1], feats, budget, estimate, run_fn,
                     arm.get("features") or {}, port_offset, share)
            return {"summaries": summaries, "decisions": decisions, "spent": budget.spent()}
        if execute and parallel > 1:
            missing = [(t["name"], i) for t in targets for i in range(1, runs + 1)
                       if not (OUT / f"{t['name']}-{name}-r{i}" / "result.json").exists()]
            if missing:
                n_share = min(parallel, len(missing))
                if not budget.allow(estimate * n_share):
                    raise SystemExit(f"study budget: ${budget.remaining():.2f} left of ${budget.total:.0f}, "
                                     f"{n_share} runs at ${estimate:.2f}: not starting arm {name}")
                _run_parallel(missing, parallel, lambda u, s, n=name, k=n_share: launch(n, u, s, k))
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
    ap.add_argument("--parallel", type=int, default=1, help="runs of an arm at a time (own processes)")
    ap.add_argument("--unit", help=argparse.SUPPRESS)          # <target>:<i>, used by --parallel
    ap.add_argument("--port-offset", type=int, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--budget-share", type=int, default=1, help=argparse.SUPPRESS)
    a = ap.parse_args()
    import optimize
    camp = json.loads(Path(a.campaign).read_text(encoding="utf-8"))
    unit = None
    if a.unit:
        if not a.only:
            raise SystemExit("--unit needs --only")
        t, _, i = a.unit.rpartition(":")
        unit = (t, int(i))
    res = run_campaign(camp, optimize.cmd_run, only=a.only, unit=unit, port_offset=a.port_offset,
                       parallel=a.parallel, share=a.budget_share,
                       launch=lambda arm, u, s, k: _launch(a.campaign, arm, u, s, k))
    print(json.dumps({"decisions": res["decisions"], "spent": round(res["spent"], 2)}, indent=1))


if __name__ == "__main__":
    main()
