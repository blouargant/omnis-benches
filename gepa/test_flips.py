from types import SimpleNamespace as NS

from gepa_omnis import flips


def _items(n):
    return [NS(task_file="t.json", task_id=f"x{i}") for i in range(n)]


def test_select_keeps_only_flips():
    items = _items(4)
    by = {"t.json:x0": [True] * 5, "t.json:x1": [True, False], "t.json:x2": [False] * 5,
          "t.json:x3": [False, True, True]}
    sel, warn = flips.select(items, by, 2)
    assert [i.task_id for i in sel] == ["x1", "x3"] and warn is None


def test_select_falls_back_when_too_few():
    items = _items(4)
    by = {"t.json:x0": [True, False], "t.json:x1": [True, False], "t.json:x2": [True] * 3}
    sel, warn = flips.select(items, by, 3)
    assert sel == items and "2 flip" in warn


def test_save_load(tmp_path):
    assert flips.load(tmp_path) is None
    flips.save(tmp_path, 5, ["b", "a"], None)
    assert flips.load(tmp_path)["flips"] == ["a", "b"]


def test_cmd_run_uses_flip_train(tmp_path, monkeypatch):
    import optimize
    items = _items(4)
    seen = {}
    cfg = {"target_flips": True, "flip_k": 3, "reflection_minibatch_size": 1, "models": ["m"], "workers": 1}
    prep = {"split": {"train": items}, "seeds": {}, "agents": {"a"}, "reach": {}}
    monkeypatch.setattr(optimize, "_headroom_split", lambda *a: {"t.json:x1": [True, False], "t.json:x2": [True] * 3})
    chosen, info = optimize._flip_train(cfg, prep, tmp_path, None)
    assert [i.task_id for i in chosen] == ["x1"] and info["flips"] == ["t.json:x1"]
    monkeypatch.setattr(optimize, "_headroom_split", lambda *a: 1 / 0)    # resume: no rerun
    chosen, info = optimize._flip_train(cfg, prep, tmp_path, None)
    assert [i.task_id for i in chosen] == ["x1"]
    assert optimize._flip_train({}, prep, tmp_path, None) == (items, None)


def test_flip_phase_stops_at_ceiling_and_uses_ledger(tmp_path, monkeypatch):
    import contextlib
    import pytest
    import optimize
    from gepa_omnis import adapter as adm
    created = []

    class FakeAd:
        def __init__(self, workers, repeat, ledger, reach):
            self.ledger, self.ceiling = ledger, None
            created.append(self)

    class L:
        n = 0
        def spent(self): return self.n

    monkeypatch.setattr(adm, "OmnisAdapter", FakeAd)
    monkeypatch.setattr(optimize, "_workers", lambda *a, **k: [])
    cfg = {"target_flips": True, "ceiling_usd": 10, "search_share": 0.5, "reflection_minibatch_size": 1,
           "models": ["m"], "workers": 1}
    prep = {"split": {"train": _items(2)}, "seeds": {}, "agents": {"a"}, "reach": {}}
    ledger = L()

    def split(train, adapter_for, seeds, k, agents):
        with adapter_for(train, True) as ad:
            assert ad.ledger is ledger and ad.ceiling == 5
            ledger.n = 5                      # the adapter would raise before the next task
            raise adm.CeilingReached("x")
    monkeypatch.setattr(optimize, "_headroom_split", split)
    with pytest.raises(SystemExit):
        optimize._flip_train(cfg, prep, tmp_path, ledger)
    ledger.n = 5                              # already at the ceiling: refuses to start
    created.clear()
    with pytest.raises(SystemExit):
        optimize._flip_train(cfg, prep, tmp_path / "b", ledger)
    assert not created
