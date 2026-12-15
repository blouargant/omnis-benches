"""Unit tests for the pure parts of the Harbor adapter (stdlib only; no
Harbor, no docker, no model). Run: python3 -m unittest discover -s harbor"""
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_sysconf  # noqa: E402
import summarize  # noqa: E402
from omnis_harbor import usage  # noqa: E402

AGENTS = {"agents": ["coder", "code_scout", "reviewer", "curator", "reflector"], "router_squad": "omnis",
          "squads": [{"name": "Coding", "leader": "coder", "members": ["code_scout", "reviewer"]}]}

CODER_INSTRUCTION = """team instruction
- **Scout** (`code_scout`) — navigator.
- **Reviewer** (`reviewer`) — a read-only diff reviewer.
  Two rounds at most.
  - **Skip it** for setup tasks.
- **Refactorer** (`refactorer`) — refactors.
"""


def _src_tar(d: Path) -> Path:
    files = {
        "config/agents.json": json.dumps(AGENTS),
        "config/models.json": "{}", "config/permissions.json": "{}", "config/hooks.json": "{}",
        "registry/agents/coder/agent.json": json.dumps({"name": "coder", "tools": ["fs", "lsp"], "leader": True}),
        "registry/agents/coder/instruction.md": CODER_INSTRUCTION,
        "softskills/INDEX.md": "x", "README.md": "ignored",
    }
    p = d / "src.tar"
    with tarfile.open(p, "w") as tf:
        for name, body in files.items():
            data = body.encode()
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o644
            tf.addfile(ti, io.BytesIO(data))
    return p


class SysconfTest(unittest.TestCase):
    def models(self):
        return make_sysconf.bench_models("m1", context_length=1000, max_output_tokens=10,
                                         in_price=1, out_price=2, cache_price=0.1)

    def test_models_never_hold_secrets_and_force_one_model(self):
        m = self.models()
        self.assertEqual(m["providers"]["bench"]["api_key"], "OPENAI_API_KEY")
        self.assertEqual(m["providers"]["bench"]["base_url"], "OPENAI_BASE_URL")
        self.assertTrue(m["override_model_enabled"])
        self.assertEqual({v["model"] for v in m["models"].values()}, {"m1"})
        self.assertIn("premium", m["models"])

    def test_full_and_lean(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            src = _src_tar(t)
            full = make_sysconf.build(src, t / "full", "full", self.models())
            self.assertFalse((full / "hooks.json").exists())
            self.assertFalse((full / "README.md").exists())
            self.assertEqual(json.loads((full / "permissions.json").read_text())["permissions"]["defaultMode"],
                             "bypassPermissions")
            a = json.loads((full / "agents.json").read_text())
            self.assertEqual(a["start_squad"], "coding")
            self.assertEqual(a["router_squad"], "none")
            self.assertNotIn("curator", a["agents"])
            self.assertEqual(a["squads"][0]["members"], ["code_scout", "reviewer"])
            self.assertEqual((full / "registry/agents/coder/instruction.md").read_text(), CODER_INSTRUCTION)

            lean = make_sysconf.build(src, t / "lean", "lean", self.models())
            a = json.loads((lean / "agents.json").read_text())
            self.assertEqual((a["squads"][0]["leader"], a["squads"][0]["members"]), ("none", ["coder"]))
            c = json.loads((lean / "registry/agents/coder/agent.json").read_text())
            self.assertEqual(c["tools"], ["fs", "tests"])
            self.assertNotIn("Scout", (lean / "registry/agents/coder/instruction.md").read_text())


class UsageTest(unittest.TestCase):
    def test_parse_and_cost(self):
        def am(agent, p, c, o, partial=False):
            resp = {"UsageMetadata": {"promptTokenCount": p, "cachedContentTokenCount": c, "candidatesTokenCount": o}}
            if partial:
                resp["Partial"] = True
            return json.dumps({"event": "after_model", "payload": {"agent": agent, "response": resp}})
        lines = [am("coder", 1000, 800, 50), am("code_scout", 500, 0, 20), am("coder", 9, 9, 9, partial=True),
                 json.dumps({"event": "before_tool", "payload": {"tool": "Bash"}}), "[12:00] summary line"]
        u = usage.parse_events(lines)
        self.assertEqual(u["total"], {"calls": 2, "prompt": 1500, "cached": 800, "output": 70, "created": 0})
        self.assertEqual(u["tool_calls"], 1)
        self.assertEqual(set(u["agents"]), {"coder", "code_scout"})
        # uncached 700 @1 + cached 800 @0.1 + out 70 @2 = 700+80+140 per M
        self.assertAlmostEqual(usage.cost(u["total"], 1, 2, 0.1), 920 / 1e6)
        self.assertAlmostEqual(usage.cost(u["total"], 1, 2, None), 1640 / 1e6)


class AdvisorUsageTest(unittest.TestCase):
    def test_tool_counts_and_advisor_offsets(self):
        lines = [json.dumps({"timestamp": "2026-12-14T10:00:00Z", "event": "run_start", "payload": {}}),
                 json.dumps({"timestamp": "2026-12-14T10:00:10Z", "event": "before_tool", "payload": {"tool": "adv_planner"}}),
                 json.dumps({"timestamp": "2026-12-14T10:00:20.5Z", "event": "before_tool", "payload": {"tool": "Bash"}}),
                 json.dumps({"timestamp": "2026-12-14T10:00:30Z", "event": "before_tool", "payload": {"tool": "adv_lead"}})]
        u = usage.parse_events(lines)
        self.assertEqual(u["tool_counts"], {"adv_planner": 1, "Bash": 1, "adv_lead": 1})
        self.assertEqual(u["advisor_calls"], {"adv_planner": [10.0]})
        self.assertEqual(u["tool_calls"], 3)

    def test_cost_split_sums_to_cost_by_agent(self):
        agents = {"adv_lead": {"calls": 1, "prompt": 1_000_000, "cached": 0, "output": 0},
                  "adv_checker": {"calls": 1, "prompt": 1_000_000, "cached": 0, "output": 0}}
        prices = {"adv_lead": (0.075, 0.3, 0.003), "adv_checker": (2.1, 10.5, 0.21)}
        split = usage.cost_split(agents, prices, (9, 9, 9))
        self.assertEqual(set(split), {"adv_lead", "adv_checker"})
        self.assertAlmostEqual(split["adv_checker"], 2.1)
        self.assertAlmostEqual(sum(split.values()), usage.cost_by_agent(agents, prices, (9, 9, 9)))


class SummarizeTest(unittest.TestCase):
    def test_infra_error_is_not_a_fail(self):
        ok = {"task_name": "a", "verifier_result": {"rewards": {"reward": 1.0}},
              "agent_result": {"cost_usd": 0.2, "n_input_tokens": 10, "n_output_tokens": 1, "metadata": {"variant": "lean"}}}
        bad = {"task_name": "b", "exception_info": {"exception_type": "RuntimeError"}}
        miss = {"task_name": "c", "verifier_result": {"rewards": {"reward": 0.0}}, "agent_result": {"cost_usd": 0.2}}
        rows = [summarize.trial_row(r) for r in (ok, bad, miss)]
        t = summarize.totals(rows)
        self.assertEqual((t["scored"], t["resolved"], t["infra_errors"]), (2, 1, 1))
        self.assertAlmostEqual(t["cost_per_resolved"], 0.4)

    def _adv(self, calls):
        meta = {"variant": "advised", "advisors": "full", "leader_model": "deepseek",
                "cost_by_agent": {"adv_lead": 0.1, "adv_planner": 0.5, "adv_checker": 0.25},
                "tool_counts": {"Bash": 4, **calls}}
        return {"task_name": "a", "verifier_result": {"rewards": {"reward": 0.0}},
                "agent_result": {"cost_usd": 0.85, "metadata": meta}}

    def test_advised_row_splits_cost_and_counts_calls(self):
        r = summarize.trial_row(self._adv({"adv_planner": 1, "adv_checker": 2}))
        self.assertAlmostEqual(r["lead_usd"], 0.1)
        self.assertAlmostEqual(r["advisors_usd"], 0.75)
        self.assertEqual(r["adv_calls"], {"planner": 1, "checker": 2, "mentor": 0})
        t = summarize.totals([r, r])
        self.assertAlmostEqual(t["advisors_usd"], 1.5)
        self.assertEqual(t["adv_calls"], {"planner": 2, "checker": 4, "mentor": 0})

    def test_advised_row_with_no_advisor_call_shows_zeros(self):
        r = summarize.trial_row(self._adv({}))
        self.assertEqual(r["adv_calls"], {"planner": 0, "checker": 0, "mentor": 0})
        self.assertEqual((r["advisors"], r["leader_model"]), ("full", "deepseek"))
        self.assertEqual(summarize.totals([r, summarize.trial_row(self._adv({"adv_checker": 1}))])["trials_without_advisor"], 1)
        plain = summarize.trial_row({"task_name": "b", "agent_result": {"metadata": {"variant": "full"}}})
        self.assertIsNone(plain["adv_calls"])
        self.assertIsNone(plain["advisors_usd"])

    def test_checks_counts_nested_criteria_without_meta(self):
        details = {"reward": {"kind": "group", "components": [{"detail": {"criteria": [
            {"name": "pytest_completed_successfully", "value": 0.0},
            {"name": "a", "value": 1.0}, {"name": "b", "value": 0.0}, {"name": "c", "value": 1.0}]}}]}}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "verifier").mkdir()
            (Path(d) / "verifier" / "reward-details.json").write_text(json.dumps(details))
            self.assertEqual(summarize.checks(Path(d)), (2, 3))
            self.assertIsNone(summarize.checks(Path(d) / "missing"))


if __name__ == "__main__":
    unittest.main()


class NoReviewVariantTest(unittest.TestCase):
    def test_general_keeps_the_router_and_knowledge_starts_on_knowledge(self):
        g = make_sysconf.patch_agents(AGENTS, "general")
        self.assertEqual(g["router_squad"], "omnis")
        self.assertNotIn("start_squad", g)
        self.assertEqual(g["serper_key"], "SERPER_KEY")
        self.assertEqual(g["squads"], AGENTS["squads"])  # Coding squad untouched
        k = make_sysconf.patch_agents(AGENTS, "knowledge")
        self.assertEqual((k["router_squad"], k["start_squad"]), ("none", "knowledge"))
        c = make_sysconf.patch_agents(AGENTS, "full")
        self.assertNotIn("serper_key", c)

    def test_full_noreview_drops_only_the_reviewer(self):
        models = make_sysconf.bench_models("m1", context_length=1000, max_output_tokens=10,
                                           in_price=1, out_price=2, cache_price=0.1)
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_src_tar(t), t / "nr", "full-noreview", models)
            a = json.loads((out / "agents.json").read_text())
            coding = [q for q in a["squads"] if q["name"] == "Coding"][0]
            self.assertEqual(coding["members"], ["code_scout"])
            self.assertEqual(coding["leader"], "coder")
            instr = (out / "registry/agents/coder/instruction.md").read_text()
            self.assertNotIn("reviewer", instr.lower())
            self.assertIn("Scout", instr)
            self.assertIn("Refactorer", instr)

    def test_strip_reviewer_refuses_a_missing_bullet(self):
        with self.assertRaises(SystemExit):
            make_sysconf.strip_reviewer("no team here\n")



SHIPPED_MODELS = {
    "providers": {"openai-compat": {"kind": "openai_compat", "base_url": "https://gw.example/v1", "api_key": "sk-x"}},
    "models": {
        "premium": {"provider_ref": "openai-compat", "model": "claude-sonnet-5-5",
                    "input_token_price_per_million": 2.1, "output_token_price_per_million": 10.5,
                    "cached_input_token_price_per_million": 0.21},
        "simple": {"provider_ref": "openai-compat", "model": "Simple",
                   "input_token_price_per_million": 0.2625, "output_token_price_per_million": 0.525},
    },
    "embed_model_ref": "embedder", "override_model_ref": "x", "override_model_enabled": True,
}


def _tiered_tar(d: Path) -> Path:
    files = {
        "config/agents.json": json.dumps({"agents": ["coder", "code_scout", "reviewer", "code_docs"], "squads": [
            {"name": "Coding", "leader": "coder", "members": ["code_scout", "reviewer", "code_docs"]}]}),
        "config/models.json": json.dumps(SHIPPED_MODELS),
        "config/permissions.json": "{}",
        "registry/agents/coder/agent.json": json.dumps({"name": "coder", "tools": ["fs"], "leader": True, "model_ref": "premium"}),
        "registry/agents/coder/instruction.md": CODER_INSTRUCTION,
        "registry/agents/code_scout/agent.json": json.dumps({"name": "code_scout", "model_ref": "simple"}),
        "registry/agents/reviewer/agent.json": json.dumps({"name": "reviewer", "model_ref": "simple"}),
        "registry/agents/code_docs/agent.json": json.dumps({"name": "code_docs"}),
    }
    p = d / "src.tar"
    with tarfile.open(p, "w") as tf:
        for name, body in files.items():
            data = body.encode()
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o644
            tf.addfile(ti, io.BytesIO(data))
    return p


class TieredTest(unittest.TestCase):
    def test_tiered_models_keep_tiers_and_disable_override(self):
        m = make_sysconf.tiered_models(SHIPPED_MODELS)
        self.assertEqual(set(m["models"]), {"premium", "simple"})
        self.assertEqual(m["models"]["premium"]["input_token_price_per_million"], 2.1)
        self.assertFalse(m["override_model_enabled"])
        self.assertEqual(m["embed_model_ref"], "")
        self.assertEqual(m["providers"]["openai-compat"]["base_url"], "OPENAI_BASE_URL")
        self.assertEqual(m["providers"]["openai-compat"]["api_key"], "OPENAI_API_KEY")

    def test_agent_prices_follow_model_ref(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_tiered_tar(t), t / "s", "full", None)
            p = usage.agent_prices(out)
            self.assertEqual(p["coder"], (2.1, 10.5, 0.21, None))
            self.assertEqual(p["code_scout"], (0.2625, 0.525, None, None))
            self.assertEqual(p["code_docs"], (2.1, 10.5, 0.21, None))  # no model_ref: the leader's

    def test_cost_by_agent_sums_each_agent_at_its_price(self):
        agents = {"coder": {"calls": 1, "prompt": 1_000_000, "cached": 900_000, "output": 100_000},
                  "code_scout": {"calls": 1, "prompt": 1_000_000, "cached": 0, "output": 0}}
        prices = {"coder": (2.1, 10.5, 0.21), "code_scout": (0.2625, 0.525, None)}
        self.assertAlmostEqual(usage.cost_by_agent(agents, prices, (9, 9, 9)), 1.7115)
        self.assertAlmostEqual(usage.cost_by_agent({"?": {"calls": 1, "prompt": 1_000_000, "cached": 0, "output": 0}},
                                                   prices, (1, 1, None)), 1.0)

    def test_shape_overlay_lands_in_user_layer(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_tiered_tar(t), t / "s", "full", None, shape="coding-C")
            a = json.loads((out / "overlay/agents.json").read_text())
            self.assertEqual(a["squads"][0]["members"], ["code_docs"])
            self.assertIn("not available", (out / "overlay/registry/agents/coder/instruction.md").read_text())
            # the shipped layer itself is untouched
            self.assertEqual(json.loads((out / "agents.json").read_text())["squads"][0]["members"],
                             ["code_scout", "reviewer", "code_docs"])
            cmd = make_sysconf.overlay_seed_cmd("/r/sysconf", "/h")
            self.assertEqual(cmd, "if [ -d /r/sysconf/overlay ]; then cp -r /r/sysconf/overlay/. /h/; fi")


class PromptArmTest(unittest.TestCase):
    def test_concise_rewrites_report_step_and_appends_tail(self):
        default = ("Method:\n" + make_sysconf._REPORT_STEP + "\n  6. RESPECT.\n\nTools: x.\n")
        out = make_sysconf.concise_contract(default)
        self.assertNotIn(make_sysconf._REPORT_STEP, out)
        self.assertIn("No narration between tool calls", out)
        self.assertTrue(out.endswith("truly\nblocked."))
        self.assertIn("6. RESPECT.", out)

    def test_concise_refuses_a_changed_contract(self):
        with self.assertRaises(SystemExit):
            make_sysconf.concise_contract("Method:\n  5. SOMETHING ELSE.\n")

    def test_concise_matches_the_shipped_contract(self):
        golden = Path("/home/bertrand/Documents/Dev/omnis/agent/testdata/prompts_golden/contract_root.txt")
        if not golden.exists():
            self.skipTest("no omnis checkout")
        make_sysconf.concise_contract(golden.read_text())


def _arm_tar(d: Path, golden: str) -> Path:
    p = d / "arm.tar"
    files = {"config/agents.json": json.dumps(AGENTS), "config/models.json": "{}",
             "agent/testdata/prompts_golden/contract_root.txt": golden}
    with tarfile.open(p, "w") as tf:
        for name, body in files.items():
            data = body.encode()
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o644
            tf.addfile(ti, io.BytesIO(data))
    return p


class StopJudgeArmsTest(unittest.TestCase):
    def models(self):
        return make_sysconf.bench_models("m1", context_length=1000, max_output_tokens=10,
                                         in_price=1, out_price=2, cache_price=0.1)

    def test_stops_arm_appends_named_stops(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_arm_tar(t, "Root contract.\n"), t / "s", "full", self.models(),
                                     prompt_arm="stops")
            text = json.loads((out / "prompt_overrides.json").read_text())["prompts"]["contract.root"]
            self.assertTrue(text.startswith("Root contract."))
            self.assertTrue(text.endswith("stops you."))
            self.assertIn("announcing an action without taking it", text)

    def test_no_judge_leaves_models_unchanged(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_arm_tar(t, "x"), t / "s", "full", self.models())
            self.assertEqual(json.loads((out / "models.json").read_text()), self.models())

    def test_judge_entry_and_ref(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_arm_tar(t, "x"), t / "s", "full", self.models(),
                                     judge={"model": "jm", "prices": "0.5,1.5,0.05"})
            m = json.loads((out / "models.json").read_text())
            j = m["models"]["judge"]
            self.assertEqual((j["provider_ref"], j["model"], j["max_output_tokens"], j["context_length"]),
                             ("bench", "jm", 16384, 1000))
            self.assertEqual((j["input_token_price_per_million"], j["output_token_price_per_million"],
                              j["cached_input_token_price_per_million"]), (0.5, 1.5, 0.05))
            self.assertEqual(m["stop_judge_model_ref"], "judge")
            self.assertNotIn("input_token_price_per_million",
                             make_sysconf.add_judge(self.models(), "jm")["models"]["judge"])

    def test_judge_usage_is_priced_at_its_own_entry(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            out = make_sysconf.build(_arm_tar(t, "x"), t / "s", "full", self.models(),
                                     judge={"model": "jm", "prices": "0.5,1.5"})
            prices = usage.agent_prices(out)
            self.assertEqual(prices["stop_judge"], (0.5, 1.5, None, None))
        ev = ('{"event":"after_model","payload":{"agent":"stop_judge","response":{"UsageMetadata":'
              '{"promptTokenCount":1000000,"candidatesTokenCount":1000000}}}}')
        u = usage.parse_events([ev])
        self.assertEqual(u["agents"]["stop_judge"]["calls"], 1)
        self.assertAlmostEqual(usage.cost_by_agent(u["agents"], prices, (9, 9, None)), 2.0)

    def test_parse_prices_rejects_bad_spec(self):
        with self.assertRaises(ValueError):
            make_sysconf.parse_prices("1")

    def test_agent_env_only_when_set(self):
        try:
            from omnis_harbor import agent
        except ImportError:
            self.skipTest("harbor not installed")
        self.assertFalse(agent.OmnisOptions().stop_judge)


class JudgeOwnProviderTest(unittest.TestCase):
    def test_own_provider(self):
        m = make_sysconf.bench_models("m1", context_length=1000, max_output_tokens=10,
                                      in_price=1, out_price=2, cache_price=None)
        own = make_sysconf.add_judge(m, "jm", own_provider=True)
        self.assertEqual(own["models"]["judge"]["provider_ref"], "judge")
        self.assertEqual(own["providers"]["judge"], {"kind": "openai_compat",
                         "base_url": "JUDGE_BASE_URL", "api_key": "JUDGE_API_KEY"})
        self.assertEqual(own["providers"]["bench"], m["providers"]["bench"])
        same = make_sysconf.add_judge(m, "jm")
        self.assertEqual(same["models"]["judge"]["provider_ref"], "bench")
        self.assertNotIn("judge", same["providers"])

    def test_judge_env(self):
        try:
            from omnis_harbor import agent
        except ImportError:
            self.skipTest("harbor not installed")
        o = agent.OmnisOptions(judge_model="jm", judge_own_provider=True)
        env = {"JUDGE_BASE_URL": "u", "JUDGE_API_KEY": "k"}
        self.assertEqual(agent.judge_env(o, env), env)
        with self.assertRaises(ValueError):
            agent.judge_env(o, {})
        self.assertEqual(agent.judge_env(agent.OmnisOptions(judge_model="jm"), env), {})


def _adv_models():
    return make_sysconf.advised_models(SHIPPED_MODELS, deepseek_model="ds", in_price=0.075, out_price=0.3,
                                       cache_price=0.003, context_length=229376, max_output_tokens=32768)


class AdvisedTest(unittest.TestCase):
    def build(self, t, advisors, leader_model):
        return make_sysconf.build(_tiered_tar(t), t / f"s-{advisors}-{leader_model}", "advised", _adv_models(),
                                  advisors=advisors, leader_model=leader_model)

    def agent(self, out, name):
        return json.loads((out / "registry/agents" / name / "agent.json").read_text())

    def test_models_two_providers_no_secret_no_override(self):
        m = _adv_models()
        self.assertEqual(m["providers"]["advisor"], {"kind": "openai_compat", "base_url": "ADVISOR_BASE_URL",
                                                     "api_key": "ADVISOR_API_KEY"})
        self.assertEqual(m["providers"]["bench"]["api_key"], "OPENAI_API_KEY")
        self.assertEqual(m["models"]["sonnet"], {**SHIPPED_MODELS["models"]["premium"], "provider_ref": "advisor"})
        self.assertEqual(m["models"]["deepseek"]["provider_ref"], "bench")
        self.assertEqual(m["models"]["deepseek"]["cached_input_token_price_per_million"], 0.003)
        self.assertEqual(m["models"]["premium"]["model"], "ds")  # every tier -> deepseek
        self.assertFalse(m["override_model_enabled"])
        self.assertEqual((m["override_model_ref"], m["embed_model_ref"], m["eval_model_ref"]), ("", "", "deepseek"))

    def test_arm_A_squad_and_agents(self):
        with tempfile.TemporaryDirectory() as t:
            out = self.build(Path(t), "full", "deepseek")
            a = json.loads((out / "agents.json").read_text())
            self.assertEqual((a["router_squad"], a["start_squad"]), ("none", "advised"))
            sq = [s for s in a["squads"] if s["name"] == "Advised"][0]
            self.assertEqual(sq, {"name": "Advised", "leader": "adv_lead",
                                  "members": ["adv_planner", "adv_checker", "adv_mentor"]})
            for n in ("adv_lead", "adv_planner", "adv_checker", "adv_mentor"):
                self.assertIn(n, a["agents"])
            lead = self.agent(out, "adv_lead")
            self.assertEqual((lead["model_ref"], lead["leader"]), ("deepseek", True))
            self.assertEqual(lead["tools"], ["fs", "planning", "bg", "tests"])
            for n in ("adv_planner", "adv_checker", "adv_mentor"):
                self.assertIn(n, lead["turn_reminder"])
                self.assertIn(n, (out / "registry/agents/adv_lead/instruction.md").read_text())
            for n in ("adv_planner", "adv_checker"):
                c = self.agent(out, n)
                self.assertEqual((c["model_ref"], c["read_only"], c["tools"]), ("sonnet", True, ["fs"]))
            m = self.agent(out, "adv_mentor")
            self.assertEqual((m["model_ref"], m["tools"]), ("sonnet", ["fs", "bg", "tests"]))
            self.assertFalse(m.get("read_only", False))
            self.assertEqual((out / "BENCH_VARIANT").read_text().strip(), "advised+full+deepseek")

    def test_arm_Aprime_mentor_is_read_only(self):
        with tempfile.TemporaryDirectory() as t:
            out = self.build(Path(t), "advice", "deepseek")
            m = self.agent(out, "adv_mentor")
            self.assertEqual((m["read_only"], m["tools"]), (True, ["fs"]))
            self.assertIn("yourself", self.agent(out, "adv_lead")["turn_reminder"])

    def test_arms_S_and_D_are_alone_and_never_name_advisors(self):
        with tempfile.TemporaryDirectory() as t:
            for lm in ("sonnet", "deepseek"):
                out = self.build(Path(t), "none", lm)
                a = json.loads((out / "agents.json").read_text())
                sq = [s for s in a["squads"] if s["name"] == "Advised"][0]
                self.assertEqual((sq["leader"], sq["members"]), ("none", ["adv_lead"]))
                lead = self.agent(out, "adv_lead")
                self.assertEqual((lead["model_ref"], lead["leader"]), (lm, False))
                self.assertNotIn("turn_reminder", lead)
                self.assertNotIn("adv_", (out / "registry/agents/adv_lead/instruction.md").read_text())
                for n in ("adv_planner", "adv_checker", "adv_mentor"):
                    self.assertNotIn(n, a["agents"])
                    self.assertFalse((out / "registry/agents" / n).exists())

    def test_agent_prices_leaderless_and_sonnet(self):
        with tempfile.TemporaryDirectory() as t:
            s = usage.agent_prices(self.build(Path(t), "none", "sonnet"))
            self.assertEqual(s["adv_lead"], (2.1, 10.5, 0.21, None))
            a = usage.agent_prices(self.build(Path(t), "full", "deepseek"))
            self.assertEqual(a["adv_lead"], (0.075, 0.3, 0.003, None))
            self.assertEqual(a["adv_checker"], (2.1, 10.5, 0.21, None))

    def test_eval_model_follows_the_leader(self):
        m = make_sysconf.advised_models(SHIPPED_MODELS, deepseek_model="ds", in_price=0.075, out_price=0.3,
                                        cache_price=0.003, context_length=229376, max_output_tokens=32768,
                                        leader_model="sonnet")
        self.assertEqual(m["eval_model_ref"], "sonnet")

    def test_bad_arm_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):
                self.build(Path(t), "x", "deepseek")
            with self.assertRaises(ValueError):
                self.build(Path(t), "full", "gpt")


class AdvisorEnvTest(unittest.TestCase):
    def test_advisor_env_required_for_advised(self):
        try:
            from omnis_harbor import agent
        except ImportError:
            self.skipTest("harbor not installed")
        o = agent.OmnisOptions(variant="advised", advisors="full", leader_model="deepseek")
        env = {"ADVISOR_BASE_URL": "u", "ADVISOR_API_KEY": "k"}
        self.assertEqual(agent.advisor_env(o, env), env)
        with self.assertRaisesRegex(ValueError, "ADVISOR_API_KEY"):
            agent.advisor_env(o, {"ADVISOR_BASE_URL": "u"})
        self.assertEqual(agent.advisor_env(agent.OmnisOptions(variant="full"), env), {})


class ForcedResumeTest(unittest.TestCase):
    def test_resume_arm_marks_advisors_and_sonnet_ttl(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            m = make_sysconf.advised_models(SHIPPED_MODELS, deepseek_model="ds", in_price=0.075, out_price=0.3,
                                            cache_price=0.003, context_length=229376, max_output_tokens=32768,
                                            force_resume=True)
            self.assertEqual(m["models"]["sonnet"]["prompt_cache_ttl"], "1h")
            self.assertEqual(m["models"]["sonnet"]["cache_creation_token_price_per_million"], 4.2)  # 2 x 2.1
            out = make_sysconf.build(_tiered_tar(t), t / "s", "advised", m, advisors="full",
                                     leader_model="deepseek", force_resume=True)
            for n in ("adv_planner", "adv_checker", "adv_mentor"):
                self.assertEqual(json.loads((out / "registry/agents" / n / "agent.json").read_text())["resume"], "always")
            self.assertNotIn("resume", json.loads((out / "registry/agents/adv_lead/agent.json").read_text()))
            self.assertIn("resume", (out / "BENCH_VARIANT").read_text())
            self.assertEqual(usage.agent_prices(out)["adv_checker"], (2.1, 10.5, 0.21, 4.2))

    def test_no_resume_leaves_models_unchanged(self):
        m = _adv_models()
        self.assertNotIn("prompt_cache_ttl", m["models"]["sonnet"])

    def test_cache_creation_billed_at_its_price(self):
        rec = {"event": "after_model", "payload": {"agent": "adv_checker", "response": {
            "UsageMetadata": {"promptTokenCount": 1_000_000, "cachedContentTokenCount": 0, "candidatesTokenCount": 0},
            "CustomMetadata": {"cache_creation_tokens": 400_000}}}}
        u = usage.parse_events([json.dumps(rec)])
        self.assertEqual(u["agents"]["adv_checker"]["created"], 400_000)
        # 600k uncached @2.1 + 400k written @4.2
        self.assertAlmostEqual(usage.cost(u["agents"]["adv_checker"], 2.1, 10.5, 0.21, 4.2), 2.94)
        # no create price: written tokens pay the input price, as before
        self.assertAlmostEqual(usage.cost(u["agents"]["adv_checker"], 2.1, 10.5, 0.21), 2.1)
