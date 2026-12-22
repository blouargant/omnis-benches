import json
from pathlib import Path

import compare

T, F = [True], [False]


def test_decide():
    base = {"a": T * 5 + F * 35, "b": T * 40}
    up = compare.decide(base, {"a": T * 30 + F * 10, "b": T * 40}, ["a"])
    assert up["verdict"] == "better" and up["target_gain"] > 0.6
    assert compare.decide(base, base, ["a"])["verdict"] == "same"
    drop = compare.decide(base, {"a": T * 40, "b": T * 30 + F * 10}, ["a"])
    assert drop["verdict"] == "worse" and drop["drops"] == ["b"]     # a gain does not hide a drop


def test_small_sample_drop_is_not_called():
    assert not compare.real_drop(T * 6 + F * 4, T * 4 + F * 6)
    assert compare.real_drop(T * 20, T * 13 + F * 7)


def test_run_swaps_order_and_resumes(tmp_path, monkeypatch):
    calls = []

    def phase(cfg, prep, out, ledger, best):
        calls.append((prep["seeds"]["x"], best["x"], cfg["verdict_models"]))
        res = lambda t: {("ag", "m"): {"f.json:t1": T * 5 if t["x"] == "new" else F * 5}}
        return res(prep["seeds"]), res(best)
    monkeypatch.setattr(compare.optimize, "_heldout_phase", phase)
    monkeypatch.setattr(compare, "HERE", tmp_path / "gepa")
    (tmp_path / "reports").mkdir()
    cfg = {"name": "n", "rounds": {"m": 2}, "targets": ["t1"]}
    for _ in range(2):
        compare.run(cfg, {"seeds": {"x": "old"}}, {"x": "new"}, "m")
    assert [c[:2] for c in calls] == [("old", "new"), ("new", "old")]    # second run() resumed
    for i in (0, 1):
        r = json.loads((tmp_path / f"gepa/out/n/round-m-{i}.json").read_text())
        assert r["base"]["f.json:t1"] == F * 5 and r["cand"]["f.json:t1"] == T * 5
    assert "**better**" in next((tmp_path / "reports").iterdir()).read_text()


def test_shipped_harvest_configs_are_valid():
    here = Path(__file__).resolve().parent
    for name in ("harvest-k8s", "harvest-coding"):
        cfg, prep, cand = compare.load(here / "runs" / f"{name}.json")
        assert compare.dry_run(cfg, prep, cand)
