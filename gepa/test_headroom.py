import json

import optimize
from gepa_omnis import headroom


def test_summarize():
    s = headroom.summarize({"a": [True] * 5, "b": [False] * 5, "c": [True, True, False, False, False]})
    assert s["always"] == ["a"] and s["never"] == ["b"] and s["flips"] == ["c"]
    assert abs(s["mean"] - (1 + 0 + 0.4) / 3) < 1e-9


def test_qualifies():
    f = ["x", "y", "z"]
    assert not headroom.qualifies({"mean": 0.29, "flips": f})
    assert headroom.qualifies({"mean": 0.3, "flips": f})
    assert not headroom.qualifies({"mean": 0.86, "flips": f})
    assert not headroom.qualifies({"mean": 0.5, "flips": f[:2]})


def test_write(tmp_path):
    sp = {"train": {"summary": headroom.summarize({"a": [True, False]}), "cost": 1.0, "evaluations": 2}}
    p = headroom.write(tmp_path / "r", tmp_path / "o", "n", "2026-12-20", 5, "m", sp, 1.0)
    assert p.name == "gepa-headroom-n-2026-12-20.md" and "0.5000" in p.read_text()
    assert json.loads((tmp_path / "o" / "headroom.json").read_text())["splits"]["train"]["qualifies"] is False


def test_measure_splits_scripted_and_real(monkeypatch):
    class It:
        def __init__(s, t, fake): s.task = {"fake": 1} if fake else {}; s.agent = "a"; s.id = t
    calls = []
    monkeypatch.setattr(optimize, "_heldout", lambda ad, its, c, k: {i.id: [True] * k for i in its})
    res = optimize._headroom_split([It("s", True), It("r", False)], lambda items, fake: _Ctx(calls, fake),
                                   {"x": "y"}, 3, ["a"])
    assert res == {"s": [True] * 3, "r": [True] * 3}
    assert calls == [True, False]


class _Ctx:
    def __init__(self, calls, fake): calls.append(fake)
    def __enter__(self): return object()
    def __exit__(self, *a): return False


def test_splits_persist_and_resume(tmp_path):
    def res(s):
        return {"summary": headroom.summarize({"a": [True, False]}), "cost": 1.0, "evaluations": 2}
    seen = []

    def boom(s):
        seen.append(s)
        if s == "val":
            raise RuntimeError("infra")
        return res(s)
    try:
        optimize._headroom_splits(["train", "val", "heldout"], boom, tmp_path)
        assert False
    except RuntimeError:
        pass
    assert list(json.loads((tmp_path / "headroom.json").read_text())["splits"]) == ["train"]
    seen.clear()
    out = optimize._headroom_splits(["train", "val", "heldout"], lambda s: (seen.append(s), res(s))[1], tmp_path)
    assert seen == ["val", "heldout"] and list(out) == ["train", "val", "heldout"]
