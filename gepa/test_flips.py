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
