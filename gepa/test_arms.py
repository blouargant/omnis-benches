import json

import pytest

import arms
from gepa_omnis import campaign as C


def _target(tmp_path, name, ceiling=25):
    p = tmp_path / f"{name}.json"
    p.write_text(json.dumps({"name": name, "omnis_ref": "develop", "components": ["instruction:coder"],
                             "models": ["verda-ds"], "ceiling_usd": ceiling}))
    return p


def _campaign(tmp_path, targets, arm_list, budget=150):
    p = tmp_path / "campaign.json"
    p.write_text(json.dumps({"targets": [str(t) for t in targets], "arms": arm_list, "runs": 2,
                             "budget_usd": budget, "report": str(tmp_path / "report.md"),
                             "run_estimate_usd": 5}))
    return p


class FakeRun:
    """Stands in for optimize.cmd_run: records the config, books its cost on the run ledger."""

    def __init__(self, out_root, gains, cost=1.0):
        self.out_root, self.gains, self.cost, self.cfgs = out_root, gains, cost, []

    def __call__(self, cfg):
        self.cfgs.append(dict(cfg))
        out = self.out_root / cfg["name"]
        out.mkdir(parents=True, exist_ok=True)
        with (out / "ledger.jsonl").open("a") as f:
            f.write(json.dumps({"ts": 0, "usd": self.cost, "kind": "eval"}) + "\n")
        arm = cfg["name"].rsplit("-r", 1)[0].split("-", 2)[-1]
        g = self.gains[arm]
        return {"adopt": g > 0, "spent": self.cost, "out": str(out),
                "rows": [{"agent": "coder", "model": "verda-ds", "base_mean": 0.5, "cand_mean": 0.5 + g / 100}]}


ARMS = [{"name": "vanilla", "features": {}},
        {"name": "+flips", "features": {"target_flips": True}},
        {"name": "+rule", "features": {"mode": "rule"}}]


def test_runs_arms_and_switches_off_unkept_feature(tmp_path, monkeypatch):
    t1, t2 = _target(tmp_path, "rayo-a"), _target(tmp_path, "rayo-b")
    fake = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": 2, "+rule": 9})
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    res = arms.run_campaign(json.loads(_campaign(tmp_path, [t1, t2], ARMS).read_text()), fake)
    names = [c["name"] for c in fake.cfgs]
    assert names[:4] == ["rayo-a-vanilla-r1", "rayo-a-vanilla-r2", "rayo-b-vanilla-r1", "rayo-b-vanilla-r2"]
    assert len(names) == 12
    assert res["decisions"] == {"+flips": "undecided", "+rule": "kept"}
    rule_cfgs = [c for c in fake.cfgs if "-+rule-" in c["name"]]
    assert all(c.get("mode") == "rule" and "target_flips" not in c for c in rule_cfgs)
    flip_cfgs = [c for c in fake.cfgs if "-+flips-" in c["name"]]
    assert all(c.get("target_flips") is True for c in flip_cfgs)
    rep = (tmp_path / "report.md").read_text()
    assert "<!-- arm:vanilla -->" in rep and "<!-- arm:+rule -->" in rep and "kept" in rep


def test_resumed_campaign_reuses_finished_runs(tmp_path, monkeypatch):
    t1 = _target(tmp_path, "rayo-a")
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    camp = json.loads(_campaign(tmp_path, [t1], ARMS[:2]).read_text())
    first = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": 6})
    arms.run_campaign(camp, first)
    again = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": 6})
    arms.run_campaign(camp, again)
    assert again.cfgs == []


def test_run_refused_when_budget_left_is_below_estimate(tmp_path, monkeypatch):
    t1 = _target(tmp_path, "rayo-a")
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    led = tmp_path / "out" / "rayo-a" / "headroom-ledger.jsonl"
    led.parent.mkdir(parents=True)
    led.write_text(json.dumps({"ts": 0, "usd": 147.0, "kind": "eval"}) + "\n")
    fake = FakeRun(tmp_path / "out", {"vanilla": 0})
    with pytest.raises(SystemExit) as e:
        arms.run_campaign(json.loads(_campaign(tmp_path, [t1], ARMS[:1]).read_text()), fake)
    assert "budget" in str(e.value)
    assert fake.cfgs == []


def test_run_ceiling_is_min_of_config_and_remaining(tmp_path, monkeypatch):
    t1 = _target(tmp_path, "rayo-a", ceiling=25)
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    led = tmp_path / "out" / "rayo-a" / "headroom-ledger.jsonl"
    led.parent.mkdir(parents=True)
    led.write_text(json.dumps({"ts": 0, "usd": 138.0, "kind": "eval"}) + "\n")
    fake = FakeRun(tmp_path / "out", {"vanilla": 0}, cost=1.0)
    arms.run_campaign(json.loads(_campaign(tmp_path, [t1], ARMS[:1]).read_text()), fake)
    assert fake.cfgs[0]["ceiling_usd"] == pytest.approx(12.0)
    assert fake.cfgs[1]["ceiling_usd"] == pytest.approx(11.0)


def test_only_runs_one_arm_using_earlier_results(tmp_path, monkeypatch):
    t1 = _target(tmp_path, "rayo-a")
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    camp = json.loads(_campaign(tmp_path, [t1], ARMS).read_text())
    fake = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": -3, "+rule": 1})
    arms.run_campaign(camp, fake, only="vanilla")
    assert {c["name"] for c in fake.cfgs} == {"rayo-a-vanilla-r1", "rayo-a-vanilla-r2"}
    with pytest.raises(SystemExit):
        arms.run_campaign(camp, fake, only="+rule")        # +flips has no result yet
    arms.run_campaign(camp, fake, only="+flips")
    arms.run_campaign(camp, fake, only="+rule")
    rule = [c for c in fake.cfgs if "-+rule-" in c["name"]]
    assert rule and all("target_flips" not in c for c in rule)


class CeilingRun(FakeRun):
    """Books its ceiling's worth, then stops like cmd_run does at the ceiling."""

    def __call__(self, cfg):
        self.cfgs.append(dict(cfg))
        out = self.out_root / cfg["name"]
        out.mkdir(parents=True, exist_ok=True)
        with (out / "ledger.jsonl").open("a") as f:
            f.write(json.dumps({"ts": 0, "usd": cfg["ceiling_usd"], "kind": "eval"}) + "\n")
        raise SystemExit(f"ceiling ${cfg['ceiling_usd']} reached during the held-out check")


def test_run_stopped_at_capped_ceiling_then_campaign_refuses(tmp_path, monkeypatch):
    t1 = _target(tmp_path, "rayo-a", ceiling=25)
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    led = tmp_path / "out" / "rayo-a" / "headroom-ledger.jsonl"
    led.parent.mkdir(parents=True)
    led.write_text(json.dumps({"ts": 0, "usd": 140.0, "kind": "eval"}) + "\n")
    camp = json.loads(_campaign(tmp_path, [t1], ARMS[:1]).read_text())
    run = CeilingRun(tmp_path / "out", {})
    with pytest.raises(SystemExit):
        arms.run_campaign(camp, run)
    assert run.cfgs[0]["ceiling_usd"] == pytest.approx(10.0)
    assert C.Budget(tmp_path / "out", 150).spent() == pytest.approx(150.0)
    again = CeilingRun(tmp_path / "out", {})
    with pytest.raises(SystemExit) as e:
        arms.run_campaign(camp, again)
    assert "budget" in str(e.value) and again.cfgs == []


def test_unit_runs_one_run_on_offset_ports_and_decides_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    t1, t2 = _target(tmp_path, "rayo-a"), _target(tmp_path, "rayo-b")
    camp = json.loads(_campaign(tmp_path, [t1, t2], ARMS[:1]).read_text())
    fake = FakeRun(tmp_path / "out", {"vanilla": 0})
    arms.run_campaign(camp, fake, only="vanilla", unit=("rayo-b", 2), port_offset=200)
    assert [c["name"] for c in fake.cfgs] == ["rayo-b-vanilla-r2"]
    assert fake.cfgs[0]["port_base"] == 18900 + 200
    assert not (tmp_path / "report.md").exists()


def test_parallel_runs_missing_units_on_distinct_slots_then_decides(tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    t1, t2 = _target(tmp_path, "rayo-a"), _target(tmp_path, "rayo-b")
    camp = json.loads(_campaign(tmp_path, [t1, t2], ARMS[:2]).read_text())
    fake = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": 10})
    arms.run_campaign(camp, fake, only="vanilla")
    child = FakeRun(tmp_path / "out", {"vanilla": 0, "+flips": 10})
    seen = []

    def launch(arm, unit, slot, share):
        seen.append((arm, unit, slot))
        arms.run_campaign(camp, child, only=arm, unit=unit, port_offset=slot * arms.PORT_STEP,
                          share=share)
        return 0
    res = arms.run_campaign(camp, FakeRun(tmp_path / "out", {}), only="+flips", parallel=2,
                            launch=launch)
    assert sorted(u for _, u, _ in seen) == [("rayo-a", 1), ("rayo-a", 2), ("rayo-b", 1), ("rayo-b", 2)]
    assert {s for _, _, s in seen} <= {0, 1}
    assert {c["port_base"] for c in child.cfgs} <= {18900, 19100}
    assert res["decisions"]["+flips"] == "kept"


def test_parallel_reports_failed_units(tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    t1 = _target(tmp_path, "rayo-a")
    camp = json.loads(_campaign(tmp_path, [t1], ARMS[:1]).read_text())
    with pytest.raises(SystemExit, match="rayo-a:1"):
        arms.run_campaign(camp, FakeRun(tmp_path / "out", {}), only="vanilla", parallel=2,
                          launch=lambda arm, u, s, k: 1)


def test_parallel_units_split_the_remaining_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    t1 = _target(tmp_path, "rayo-a", ceiling=25)
    camp = json.loads(_campaign(tmp_path, [t1], ARMS[:1], budget=30).read_text())
    fake = FakeRun(tmp_path / "out", {"vanilla": 0})
    arms.run_campaign(camp, fake, only="vanilla", unit=("rayo-a", 1), share=2)
    assert fake.cfgs[0]["ceiling_usd"] == 15


def test_parallel_refused_when_budget_cannot_cover_all_slots(tmp_path, monkeypatch):
    monkeypatch.setattr(arms, "OUT", tmp_path / "out")
    t1 = _target(tmp_path, "rayo-a")
    camp = json.loads(_campaign(tmp_path, [t1], ARMS[:1], budget=8).read_text())
    with pytest.raises(SystemExit, match="2 runs"):
        arms.run_campaign(camp, FakeRun(tmp_path / "out", {}), only="vanilla", parallel=2,
                          launch=lambda arm, u, s, k: 0)
