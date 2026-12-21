import json

from gepa_omnis import proposer as P

SEEDS = {"instruction:leader": "Coordinate the squad and delegate evidence to the investigator.",
         "turn_reminder:leader": "Two questions = two calls."}
DATASET = {"instruction:leader": [{"Inputs": "q", "Generated Outputs": "a", "Feedback": "Run 1: FAILED"}]}


class Scripted:
    def __init__(self, *outs):
        self.outs, self.prompts = list(outs), []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.outs.pop(0)


def make(reflection, keep_answer="YES", keep=None, tmp_path=None):
    return P.GuardedProposer(
        reflection=reflection, keep_check=lambda p: keep_answer, seeds=SEEDS,
        deny={"relay-07"}, keep=keep or {"instruction:leader": ["Delegate evidence."]},
        reach={k: {"leader"} for k in SEEDS}, log=tmp_path / "proposals.jsonl")


def test_proposer_accepts_clean_text(tmp_path):
    r = Scripted("```\nCoordinate; delegate evidence to the investigator first.\n```")
    out = make(r, tmp_path=tmp_path)(dict(SEEDS), DATASET, ["instruction:leader"])
    assert out == {"instruction:leader": "Coordinate; delegate evidence to the investigator first."}
    log = [json.loads(l) for l in (tmp_path / "proposals.jsonl").read_text().splitlines()]
    assert log[-1]["verdict"] == "accepted"


def test_proposer_retries_on_leak_then_accepts(tmp_path):
    r = Scripted("```\nAlways check relay-07 first.\n```", "```\nDelegate evidence early.\n```")
    out = make(r, tmp_path=tmp_path)(dict(SEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == "Delegate evidence early."
    assert "relay-07" in r.prompts[1]          # the retry names the rejection


def test_proposer_keeps_parent_after_three_rejections(tmp_path):
    r = Scripted(*["```\n" + "x" * 500 + "\n```"] * 3)
    out = make(r, tmp_path=tmp_path)(dict(SEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == SEEDS["instruction:leader"]
    assert len(r.prompts) == 3


def test_proposer_rejects_identical_and_unfenced(tmp_path):
    r = Scripted("Delegate more.", "```\n" + SEEDS["instruction:leader"] + "\n```", "```\n\n```")
    out = make(r, tmp_path=tmp_path)(dict(SEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == SEEDS["instruction:leader"]


def test_proposer_rejects_dropped_rule(tmp_path):
    r = Scripted(*["```\nDo whatever.\n```"] * 3)
    out = make(r, keep_answer="NO", tmp_path=tmp_path)(dict(SEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == SEEDS["instruction:leader"]


def test_template_has_gepa_placeholders():
    assert "<curr_param>" in P.REFLECTION_TEMPLATE and "<side_info>" in P.REFLECTION_TEMPLATE
    assert "niche and domain specific factual information" not in P.REFLECTION_TEMPLATE


def test_accepted_text_keeps_seed_trailing_newline(tmp_path):
    seeds = dict(SEEDS, **{"instruction:leader": SEEDS["instruction:leader"] + "\n"})
    p = P.GuardedProposer(Scripted("```\nDelegate evidence early.\n```"), lambda q: "YES", seeds,
                          set(), {}, {k: {"leader"} for k in seeds}, tmp_path / "p.jsonl")
    out = p(dict(seeds), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == "Delegate evidence early.\n"


def test_keep_lists_of_all_sharing_components_are_checked(tmp_path):
    asked = []

    def keep_check(prompt):
        asked.append(prompt)
        return "YES"

    p = P.GuardedProposer(Scripted("```\nDelegate evidence early.\n```"), keep_check, SEEDS, set(),
                          {"instruction:leader": ["Rule A."], "turn_reminder:leader": ["Rule B."]},
                          {k: {"leader"} for k in SEEDS}, tmp_path / "p.jsonl")
    p(dict(SEEDS), DATASET, ["instruction:leader"])
    assert any("Rule B." in q for q in asked) and any("Rule A." in q for q in asked)


# ---- rule mode ----
RSEEDS = {"instruction:leader": "Coordinate the squad. Delegate evidence to the investigator.\n- Answer in one paragraph."}


def rmake(reflection, tmp_path):
    return P.GuardedProposer(
        reflection=reflection, keep_check=lambda p: "YES", seeds=RSEEDS, deny={"relay-07"},
        keep={}, reach={"instruction:leader": {"leader"}}, log=tmp_path / "p.jsonl", mode="rule")


def test_apply_add_appends_sentence():
    out = P.apply_rule_op("A one.\n", "ADD: When X, do Y because Z failed.")
    assert out == "A one.\nWhen X, do Y because Z failed.\n"


def test_apply_narrow_replaces_exact_sentence():
    t = "Coordinate the squad. Delegate  evidence\nto the investigator.\n- Answer in one paragraph.\n"
    out = P.apply_rule_op(t, "NARROW: Answer in one paragraph. => Answer briefly.")
    assert out.endswith("- Answer briefly.\n")
    out = P.apply_rule_op(t, "NARROW: Coordinate the squad. => Coordinate the squad when it has members.")
    assert out.startswith("Coordinate the squad when it has members. Delegate")
    out = P.apply_rule_op(t, "REMOVE: Coordinate the squad.")
    assert out.startswith("Delegate")


def test_narrow_missing_sentence_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        P.apply_rule_op("A one.", "NARROW: Not there. => X.")
    r = Scripted("```\nNARROW: Nope. => X.\n```", "```\nADD: When asked twice, answer once.\n```")
    out = rmake(r, tmp_path)(dict(RSEEDS), DATASET, ["instruction:leader"])
    assert "not in the current text" in r.prompts[1]
    assert out["instruction:leader"].endswith("When asked twice, answer once.")


def test_one_rule_refuses_two_additions(tmp_path):
    from gepa_omnis import guards
    assert guards.one_rule("A.\nB.", "A.\nB.\nC. D.") is not None
    assert guards.one_rule("A.\nB.", "A.\nB.\nC.") is None
    r = Scripted(*["```\nADD: First rule. Second rule.\n```"] * 3)
    out = rmake(r, tmp_path)(dict(RSEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == RSEEDS["instruction:leader"]


def test_rule_mode_refuses_unchanged(tmp_path):
    r = Scripted(*["```\nNARROW: Coordinate the squad. => Coordinate the squad.\n```"] * 3)
    out = rmake(r, tmp_path)(dict(RSEEDS), DATASET, ["instruction:leader"])
    assert out["instruction:leader"] == RSEEDS["instruction:leader"]
    assert "identical" in r.prompts[1]


def test_rule_mode_length_and_leak(tmp_path):
    r = Scripted("```\nADD: " + "x " * 250 + "end.\n```", "```\nADD: Check relay-07 first.\n```", "```\nADD: Ok rule.\n```")
    out = rmake(r, tmp_path)(dict(RSEEDS), DATASET, ["instruction:leader"])
    assert "too long" in r.prompts[1] and "relay-07" in r.prompts[2]
    assert out["instruction:leader"].endswith("Ok rule.")


def test_rewrite_default_unchanged(tmp_path):
    assert make(Scripted(), tmp_path=tmp_path).mode == "rewrite"


def test_block_line_sentences_are_counted():
    import pytest
    with pytest.raises(ValueError):
        P.apply_rule_op("A.\n", "ADD: - New a. New b. New c.")
    with pytest.raises(ValueError):
        P.apply_rule_op("- Rule one. Extra sentence here.\n",
                        "NARROW: - Rule one. Extra sentence here. => - Totally different. Rewritten wholesale. Yes.")
    out = P.apply_rule_op("1. Rule one. Extra sentence here.\n",
                          "NARROW: Extra sentence here. => Extra, only when asked.")
    assert out == "1. Rule one. Extra, only when asked.\n"
    assert P.apply_rule_op("- Only one.\n- Two.\n", "REMOVE: Only one.") == "- Two.\n"


def test_wrapped_paragraph_and_bullet():
    from gepa_omnis import guards
    t = "Delegate evidence early because\nit saves cost. Next.\n- Bullet that wraps\n  over two lines. Second.\n"
    assert guards.units(t) == ["Delegate evidence early because it saves cost.", "Next.",
                               "Bullet that wraps over two lines.", "Second."]
    out = P.apply_rule_op(t, "REMOVE: Delegate evidence early because it saves cost.")
    assert out.startswith("Next.\n")
    out = P.apply_rule_op(t, "NARROW: Bullet that wraps over two lines. => Bullet.")
    assert "- Bullet. Second." in out


def test_real_seeds_are_split():
    import re
    from pathlib import Path
    from gepa_omnis import guards
    root = Path(__file__).resolve().parents[2] / "omnis" / "registry" / "agents"
    found = 0
    for n in ("leader", "k8s_leader", "coder"):
        f = root / n / "instruction.md"
        if not f.is_file():
            continue
        found += 1
        for u in guards.units(f.read_text(encoding="utf-8")):
            ends = len(re.findall(r"[.!?]\s", u))
            assert not (len(u) > 400 and ends >= 2), u[:80]
