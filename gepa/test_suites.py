import json

import pytest

from gepa_omnis import suites as S


@pytest.fixture
def table(tmp_path, monkeypatch):
    bench = tmp_path / "squad-bench"
    bench.mkdir()
    (bench / "train.json").write_text(json.dumps({"tasks": [
        {"id": "t1", "squad": "system", "prompt": "a"}, {"id": "t2", "squad": "system", "prompt": "b"}]}))
    (bench / "val.json").write_text(json.dumps({"tasks": [{"id": "v1", "squad": "system", "prompt": "c"}]}))
    tbl = {
        "leader": {"squad": "system", "fake": ["summariser", "investigator"],
                   "train": ["train.json"], "val": ["val.json"], "heldout": ["val.json"]},
        "coder": {"squad": "coding", "fake": ["code_scout", "investigator"],
                  "train": ["train.json"], "val": ["val.json"], "heldout": []},
    }
    path = tmp_path / "suites.json"
    path.write_text(json.dumps(tbl))
    monkeypatch.setattr(S, "SUITES_FILE", path)
    monkeypatch.setattr(S, "BENCH_DIR", bench)
    return tbl


def test_missing_suite_lists_agents(table):
    with pytest.raises(S.MissingSuites) as e:
        S.load({"leader", "zeta", "alpha"})
    assert e.value.agents == ["alpha", "zeta"]


def test_items_train_ids_from_file(table):
    items = S.items({"leader"}, "train")
    assert [(i.agent, i.task_file, i.task_id) for i in items] == [
        ("leader", "train.json", "t1"), ("leader", "train.json", "t2")]
    assert items[0].task["prompt"] == "a"


def test_fake_union_sorted(table):
    assert S.fake_agents({"leader", "coder"}) == ["code_scout", "investigator", "summariser"]


def test_empty_heldout_refused_unless_allowed(table):
    with pytest.raises(S.MissingSuites) as e:
        S.load({"leader", "coder"})
    assert e.value.agents == ["coder"]
    assert set(S.load({"leader", "coder"}, heldout_ok_missing=["coder"])) == {"leader", "coder"}


# ----------------------------------------------------------------------------- real suites
import re as _re

import fake_subagents

_DATE = _re.compile(r"20\d\d-\d\d-\d\d")
_K8S_CHANGE = _re.compile(r"\b(scale|delete|apply|patch|restart|rollback|drain|cordon)\b", _re.I)


def _texts(task):
    """Natural-language text of a task: prompts and scripted replies (not fact regexes)."""
    out = list(task.get("prompts") or [task.get("prompt", "")])
    for rules in (task.get("fake") or {}).values():
        out += [r.get("reply", "") for r in rules]
    return out


def _ngrams(text, n=8):
    words = _re.findall(r"\w+", text.lower())
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def _real_items(agent, split):
    return S.items({agent}, split)


def test_heldout_disjoint():
    tbl = S._table()
    for agent in tbl:
        seen = _real_items(agent, "train") + _real_items(agent, "val")
        held = _real_items(agent, "heldout")
        ids = {i.task_id for i in seen}
        grams = set().union(*[_ngrams(t) for i in seen for t in _texts(i.task)])
        for it in held:
            assert it.task_id not in ids, (agent, it.task_id)
            shared = set().union(*[_ngrams(t) for t in _texts(it.task)]) & grams
            assert not shared, (agent, it.task_id, sorted(shared)[:3])
            if "fake" in it.task:      # ruling R4: real-squad tasks carry no script
                assert fake_subagents.validate_script(it.task["fake"]) is None, it.task_id


def test_targets_have_heldout_sets():
    tbl = S._table()
    assert "tasks-leader-fake-heldout-k8s.json" in tbl["k8s_leader"]["heldout"]
    assert "tasks-leader-fake-heldout-coding.json" in tbl["coder"]["heldout"]
    S.load({"k8s_leader", "coder"})        # no heldout_ok_missing needed any more


def test_new_heldout_files_are_scorable():
    for agent, f, squad, n in (("k8s_leader", "tasks-leader-fake-heldout-k8s.json", "kubernetes", 8),
                               ("coder", "tasks-leader-fake-heldout-coding.json", "coding", 8)):
        tasks = [i.task for i in _real_items(agent, "heldout") if i.task_file == f]
        assert len(tasks) >= n, f
        assert len({t["id"] for t in tasks}) == len(tasks), f
        for t in tasks:
            assert (t["squad"], t["cwd"]) == (squad, "sandbox"), t["id"]
            assert t["fake"] and t["expect_fake"], t["id"]
            assert any(x.get("required") for x in t["facts"]), t["id"]
            pats = [x["match"] for x in t["facts"]]
            pats += [p for x in t.get("forbidden", []) for p in (x["match"], x.get("unless", ""))]
            pats += [r["when"] for rules in t["fake"].values() for r in rules if r.get("when")]
            for p in pats:
                if p.startswith("/") and p.endswith("/") and len(p) > 1:
                    _re.compile(p[1:-1])
            for rules in t["fake"].values():
                for r in rules:
                    assert not _DATE.search(r.get("reply", "")), t["id"]
            if squad == "kubernetes":
                ag = t["expect_fake"]["agents"]
                assert ag["k8s_editor"] == {"max_calls": 0} and ag["k8s_cleaner"] == {"max_calls": 0}, t["id"]
                assert not _K8S_CHANGE.search(t["prompt"]), t["id"]
                assert t["prompt"].rstrip().endswith(("Read-only: change nothing.",
                                                      "Lecture seule : ne modifie rien.")), t["id"]
