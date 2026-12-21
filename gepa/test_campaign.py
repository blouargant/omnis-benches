import json

import pytest

from gepa_omnis import campaign as C


def arm(gain, cost=1.0, adopt=0):
    return {"gain": gain, "cost": cost, "adopt": adopt}


def test_decide_feature():
    prev = {"k8s": arm(0, 1.0), "coding": arm(0, 1.0)}
    assert C.decide_feature(prev, {"k8s": arm(6, 1.2), "coding": arm(7, 1.2)}) == "kept"
    assert C.decide_feature(prev, {"k8s": arm(6, 1.0), "coding": arm(2, 1.0)}) == "undecided"
    assert C.decide_feature(prev, {"k8s": arm(-1, 1.0), "coding": arm(0, 1.0)}) == "dropped"
    assert C.decide_feature(prev, {"k8s": arm(8, 1.6), "coding": arm(8, 1.6)}) == "undecided"


def test_decide_feature_is_relative_to_previous_arm():
    prev = {"k8s": arm(10, 2.0), "coding": arm(4, 2.0)}
    assert C.decide_feature(prev, {"k8s": arm(15, 3.0), "coding": arm(9, 3.0)}) == "kept"
    assert C.decide_feature(prev, {"k8s": arm(12, 2.0), "coding": arm(9, 2.0)}) == "undecided"


def _ledger(path, *usd):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        for u in usd:
            f.write(json.dumps({"ts": 0, "usd": u, "kind": "eval"}) + "\n")


def test_budget_refuses_past_total(tmp_path):
    _ledger(tmp_path / "rayo-k8s" / "headroom-ledger.jsonl", 100.0)
    _ledger(tmp_path / "rayo-k8s-vanilla-r1" / "ledger.jsonl", 40.0, 7.0)
    _ledger(tmp_path / "other-run" / "ledger.jsonl", 500.0)        # not part of the study
    b = C.Budget(tmp_path, total=150)
    assert b.spent() == pytest.approx(147.0)
    assert b.remaining() == pytest.approx(3.0)
    assert b.allow(5) is False
    assert b.allow(3) is True


def test_run_ceiling_is_capped_by_remaining_budget(tmp_path):
    _ledger(tmp_path / "rayo-k8s" / "headroom-ledger.jsonl", 140.0)
    b = C.Budget(tmp_path, total=150)
    assert C.run_ceiling(25, b, already=0.0) == pytest.approx(10.0)
    # a resumed run keeps what it already spent in its own ceiling
    _ledger(tmp_path / "rayo-k8s-vanilla-r1" / "ledger.jsonl", 4.0)
    assert C.run_ceiling(25, b, already=4.0) == pytest.approx(10.0)
    assert C.run_ceiling(5, b, already=4.0) == pytest.approx(5.0)


def test_gain_points_on_verdict_model():
    rows = [{"agent": "coder", "model": "verda-ds", "base_mean": 0.6, "cand_mean": 0.72},
            {"agent": "coder", "model": "premium", "base_mean": 0.9, "cand_mean": 0.5}]
    assert C.gain_points(rows, "verda-ds") == pytest.approx(12.0)
    assert C.gain_points([], "verda-ds") is None


def test_summarize_arm():
    runs = [{"adopt": True, "rows": [{"model": "verda-ds", "base_mean": 0.5, "cand_mean": 0.6}], "spent": 2.0},
            {"adopt": False, "rows": [{"model": "verda-ds", "base_mean": 0.5, "cand_mean": 0.5}], "spent": 4.0}]
    a = C.summarize_arm(runs, "verda-ds")
    assert a["gain"] == pytest.approx(5.0) and a["cost"] == pytest.approx(3.0) and a["adopt"] == 1
    assert a["gains"] == [pytest.approx(10.0), pytest.approx(0.0)]


def test_active_features_drop_unkept():
    arms = [{"name": "vanilla", "features": {}},
            {"name": "+flips", "features": {"target_flips": True}},
            {"name": "+synth", "features": {"synth": {"n": 8}}},
            {"name": "+rule", "features": {"mode": "rule"}}]
    decisions = {"+flips": "kept", "+synth": "undecided"}
    assert C.base_features(arms, 3, decisions) == {"target_flips": True}
    assert C.reference_arm(arms, 3, decisions) == "+flips"
    assert C.reference_arm(arms, 2, decisions) == "+flips"
    assert C.reference_arm(arms, 1, {}) == "vanilla"
    assert C.reference_arm(arms, 0, {}) is None


def test_arm_block_replaces_previous_block(tmp_path):
    rep = tmp_path / "r.md"
    rep.write_text("# Report\n\nintro\n")
    C.write_arm_block(rep, "vanilla", "table v1")
    C.write_arm_block(rep, "+flips", "table f")
    C.write_arm_block(rep, "vanilla", "table v2")
    text = rep.read_text()
    assert text.count("<!-- arm:vanilla -->") == 1 and "table v2" in text and "table v1" not in text
    assert text.index("table v2") < text.index("table f")
