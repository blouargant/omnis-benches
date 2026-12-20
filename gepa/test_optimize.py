import json

import pytest

import optimize


def test_refuses_missing_suite(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "k", "omnis_ref": "develop",
                               "components": ["instruction:knowledge_leader"],
                               "models": ["balanced"]}))
    with pytest.raises(SystemExit) as e:
        optimize.prepare(optimize.load_config(cfg))
    assert "knowledge_leader" in str(e.value)


def test_config_defaults(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "x", "omnis_ref": "develop",
                               "components": ["instruction:leader"], "models": ["balanced"]}))
    c = optimize.load_config(cfg)
    assert c["repeat_search"] == 2 and c["repeat_heldout"] == 5 and c["ceiling_usd"] == 60
    assert c["reflection_ref"] == "premium" and c["keep_check_ref"] == "hosted"


def test_gepa_loop_with_stub_workers(tmp_path):
    """The real gepa.optimize drives our adapter and proposer end to end."""
    import gepa
    from gepa_omnis.adapter import OmnisAdapter
    from gepa_omnis.ledger import Ledger
    from gepa_omnis.proposer import GuardedProposer
    from gepa_omnis.suites import Item

    class W:
        text = ""

        def apply(self, cand):
            self.text = cand["instruction:leader"]

        def run(self, item, repeat):
            ok = "delegate" in self.text
            return [{"status": "done", "quality_gate": ok, "total_cost_usd": 0.01, "answer": "a"}]

    its = [Item("leader", "f.json", f"t{i}", {"id": f"t{i}", "prompt": f"q{i}"}) for i in range(4)]
    seeds = {"instruction:leader": "Coordinate the work of the squad."}
    ledger = Ledger(tmp_path / "l.jsonl")
    ad = OmnisAdapter([W()], 1, ledger, {"instruction:leader": {"leader"}})
    prop = GuardedProposer(lambda p: "```\nCoordinate; delegate first.\n```", lambda p: "YES", seeds,
                           set(), {}, {"instruction:leader": {"leader"}}, tmp_path / "p.jsonl")
    res = gepa.optimize(seed_candidate=seeds, trainset=its[:2], valset=its[2:], adapter=ad,
                        reflection_lm=lambda p: "", custom_candidate_proposer=prop,
                        frontier_type="instance", reflection_minibatch_size=2,
                        max_metric_calls=12, run_dir=str(tmp_path / "run"), seed=0)
    assert res.best_candidate["instruction:leader"] == "Coordinate; delegate first."
    assert max(res.val_aggregate_scores) == 1.0


def test_search_ceiling_reserves_heldout(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "x", "omnis_ref": "develop", "ceiling_usd": 60,
                               "components": ["instruction:leader"], "models": ["balanced"]}))
    assert optimize.search_ceiling(optimize.load_config(cfg)) == 30


def test_split_heldout_by_script():
    from gepa_omnis.suites import Item
    its = [Item("leader", "a.json", "s", {"fake": {}}), Item("leader", "b.json", "r", {})]
    scripted, real = optimize.split_heldout(its)
    assert [i.task_id for i in scripted] == ["s"] and [i.task_id for i in real] == ["r"]


def test_prepare_takes_prompt_reach_from_catalogue(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "p", "omnis_ref": "develop",
                               "components": ["prompt:block.choice"], "models": ["balanced"]}))
    cat = [{"id": "block.choice", "default": "Default rule.", "agents": ["leader"]}]
    prep = optimize.prepare(optimize.load_config(cfg), prompts=cat)
    assert prep["reach"] == {"prompt:block.choice": {"leader"}}
    assert prep["seeds"] == {"prompt:block.choice": "Default rule."}


def test_prepare_skips_dropped_prompt_texts(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "p", "omnis_ref": "develop",
                               "components": ["prompt:block.dropped", "prompt:block.choice"],
                               "models": ["balanced"]}))
    cat = [{"id": "block.dropped", "default": "D.", "override": "", "agents": ["leader"]},
           {"id": "block.choice", "default": "Default rule.", "agents": ["leader"]}]
    prep = optimize.prepare(optimize.load_config(cfg), prompts=cat)
    assert list(prep["seeds"]) == ["prompt:block.choice"]
    assert list(prep["reach"]) == ["prompt:block.choice"]


def test_config_verda_keys(tmp_path):
    cfg = tmp_path / "run.json"
    cfg.write_text(json.dumps({"name": "x", "omnis_ref": "develop",
                               "components": ["instruction:leader"],
                               "models": ["verda-ds", "premium"], "info_models": ["premium"]}))
    c = optimize.load_config(cfg)
    assert c["verdict_models"] == ["verda-ds"] and c["info_models"] == ["premium"]
    assert c["merge"] is None


def test_cmd_run_returns_its_verdict(tmp_path, monkeypatch):
    """Ruling R3: arms.py reads a run's result in-process."""
    import types

    import gepa
    from gepa_omnis import llm

    monkeypatch.setattr(optimize, "HERE", tmp_path)
    seeds = {"instruction:coder": "seed"}
    monkeypatch.setattr(optimize, "prepare", lambda cfg: {
        "src": tmp_path, "reach": {}, "agents": {"coder"}, "seeds": seeds,
        "split": {"train": [], "val": [], "heldout": []}, "deny": set(), "keep": {}, "leaders": ["coder"],
        "fake": []})
    monkeypatch.setattr(llm, "from_omnis", lambda *a, **k: (lambda p: ""))
    monkeypatch.setattr(optimize, "_workers", lambda *a, **k: [])

    def fake_optimize(**kw):
        kw["stop_callbacks"][0].ledger.add(1.5, "eval")
        return types.SimpleNamespace(best_candidate={"instruction:coder": "better"}, val_aggregate_scores=[0.5])
    monkeypatch.setattr(gepa, "optimize", fake_optimize)
    base = {("coder", "verda-ds"): {"t": [True, False]}}
    cand = {("coder", "verda-ds"): {"t": [True, True]}}
    monkeypatch.setattr(optimize, "_heldout_phase", lambda *a: (base, cand))
    monkeypatch.setattr(optimize.report, "patch", lambda *a: "")
    monkeypatch.setattr(optimize.report, "write", lambda *a, **k: tmp_path / "r.md")
    cfg = dict(optimize.DEFAULTS, name="r1", omnis_ref="develop", components=["instruction:coder"],
               models=["verda-ds"], verdict_models=["verda-ds"])
    res = optimize.cmd_run(cfg)
    assert set(res) == {"adopt", "rows", "spent", "out"}
    assert res["rows"][0]["model"] == "verda-ds" and res["rows"][0]["cand_mean"] == 1.0
    assert res["spent"] == 1.5 and res["out"] == str(tmp_path / "out" / "r1")


def test_heldout_stops_at_ceiling_between_tasks(tmp_path, monkeypatch):
    """The held-out pass checks the ceiling before each task, not once per agent."""
    from gepa_omnis.ledger import Ledger
    from gepa_omnis.suites import Item

    class W:
        def start(self):
            pass

        def stop(self):
            pass

        def apply(self, cand):
            pass

        def run(self, item, repeat):
            return [{"status": "done", "quality_gate": True, "total_cost_usd": 1.0}] * repeat

    ran = []

    def workers(*a, **k):
        w = W()
        orig = w.run
        w.run = lambda item, repeat: (ran.append(item.task_id), orig(item, repeat))[1]
        return [w]
    monkeypatch.setattr(optimize, "_workers", workers)
    its = [Item("coder", "h.json", f"h{i}", {"id": f"h{i}", "fake": {}}) for i in range(10)]
    prep = {"split": {"heldout": its}, "agents": {"coder"}, "seeds": {"c": "s"}, "reach": {}}
    cfg = dict(optimize.DEFAULTS, verdict_models=["verda-ds"], info_models=["premium"], workers=1,
               repeat_heldout=2, ceiling_usd=5.0)
    ledger = Ledger(tmp_path / "l.jsonl")
    with pytest.raises(SystemExit) as e:
        optimize._heldout_phase(cfg, prep, tmp_path, ledger, {"c": "b"})
    assert "ceiling" in str(e.value)
    assert len(ran) == 3 and ledger.spent() == pytest.approx(6.0)      # one task past $5, then stop
