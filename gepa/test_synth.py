import json
from types import SimpleNamespace as NS

import pytest

from gepa_omnis import suites, synth

HELD = {"id": "h1", "prompt": "On the cluster `stg-x`, find why the nightly report job keeps "
                              "failing after the storage migration and tell me the cause.",
        "fake": {"k8s_investigator": [{"reply": "The job mounts a volume that no longer exists."}]}}


def _item(task, f="tasks-h.json", agent="k8s_leader"):
    return suites.Item(agent, f, task["id"], task)


def _task(**kw):
    t = {"id": "synth-1", "prompt": "A web service returns errors after a config change. Find the cause.",
         "fake": {"k8s_investigator": [{"reply": "The config map sets the wrong port."}]},
         "facts": [{"id": "cause", "required": True, "match": "/port/"}],
         "expect_fake": {"agents": {"k8s_investigator": {"min_calls": 1}}}}
    t.update(kw)
    return t


def test_overlap_rejects_copied_phrase():
    copied = _task(prompt="Please find why the nightly report job keeps failing after the storage "
                          "migration, quickly.")
    assert synth.overlaps(copied, [_item(HELD)])
    assert not synth.overlaps(_task(), [_item(HELD)])
    kept, rejected = synth.filter([copied, _task(id="synth-2")], [_item(HELD)], set())
    assert [t["id"] for t in kept] == ["synth-2"]
    assert rejected[0][0]["id"] == "synth-1" and "held-out" in rejected[0][1]


def test_overlap_reads_scripted_replies():
    t = _task(fake={"k8s_investigator": [{"reply": "Looks like the job mounts a volume that no longer exists."}]})
    assert synth.overlaps(t, [_item(HELD)], n=8)


def test_filter_rejects_denylisted_name():
    t = _task(prompt="On the cluster stg-nordic-4 the service fails. Find the cause.")
    kept, rejected = synth.filter([t], [], {"stg-nordic-4"})
    assert not kept and "denylist" in rejected[0][1] and "stg-nordic-4" in rejected[0][1]


def test_filter_rejects_bad_script():
    for bad in ({"k8s_investigator": {"reply": "x"}}, {"k8s_investigator": [{"delay_ms": 1}]}, None):
        t = _task(fake=bad) if bad is not None else {k: v for k, v in _task().items() if k != "fake"}
        kept, rejected = synth.filter([t], [], set())
        assert not kept and "script" in rejected[0][1], bad


def test_filter_rejects_ungated_and_dated_tasks():
    no_fact = _task(facts=[{"id": "c", "match": "port"}])
    no_fake_gate = {k: v for k, v in _task().items() if k != "expect_fake"}
    dated = _task(fake={"k8s_investigator": [{"reply": "The run of 2026-11-21 failed on the port."}]})
    bad_re = _task(facts=[{"id": "c", "required": True, "match": "/(/"}])
    kept, rejected = synth.filter([no_fact, no_fake_gate, dated, bad_re], [], set())
    assert not kept
    reasons = [r for _, r in rejected]
    assert "gate" in reasons[0] and "gate" in reasons[1] and "date" in reasons[2] and "pattern" in reasons[3]


def test_filter_rejects_unknown_subagent():
    t = _task(fake={"nobody": [{"reply": "x"}]})
    kept, rejected = synth.filter([t], [], set(), fake_agents={"k8s_investigator"})
    assert not kept and "nobody" in rejected[0][1]


def test_parse_reads_task_list():
    body = [_task(id="whatever", version="applies"), _task(version="edge"), "junk"]
    reply = "Here they are:\n```json\n" + json.dumps(body) + "\n```\nDone."
    tasks = synth.parse(reply)
    assert [t["id"] for t in tasks] == ["synth-1", "synth-2"]
    assert synth.parse(reply, start=7)[0]["id"] == "synth-7"
    assert synth.parse("no json here") == []
    assert [t["id"] for t in synth.parse(json.dumps({"tasks": [_task()]}))] == ["synth-1"]


def test_prompt_states_the_rules():
    p = synth.prompt(["Run 1: FAILED — the answer lacks cause."], [HELD])
    for word in ("applies", "does not apply", "edge", "fake", "required", "expect_fake", "date"):
        assert word in p.lower()
    assert "FAILED — the answer lacks cause" in p and "k8s_investigator" in p


def test_prompt_hides_the_examples_answer_keys():
    ex = _task(prompt="On `stg-x` the nightly export stalls.", forbidden=[{"id": "f", "match": "/disk full/",
                                                                         "unless": "not disk"}],
               fake={"k8s_investigator": [{"when": "/export/", "reply": "The export pod waits on lock-77."}]})
    p = synth.prompt(["Run 1: FAILED"], [ex])
    for secret in ("lock-77", "/port/", "/disk full/", "not disk", "/export/", "stg-x", "nightly export"):
        assert secret not in p, secret
    assert "min_calls" in p and "k8s_investigator" in p     # the shape stays


def test_filter_rejects_copy_of_a_train_task():
    tr = _item({"id": "t1", "prompt": "Tell me why the payment gateway pods restart every few minutes today.",
                "fake": {}}, "train.json")
    copy = _task(prompt="Explain why the payment gateway pods restart every few minutes today, please.")
    kept, rejected = synth.filter([copy], [], set(), existing_items=[tr])
    assert not kept and rejected[0][1] == "copies existing wording"
    assert synth.filter([_task()], [], set(), existing_items=[tr])[0]


def test_suites_load_file_absolute(tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"tasks": [_task()]}))
    its = suites.load_file("k8s_leader", str(f))
    assert its[0].task_file == str(f) and its[0].task_id == "synth-1"
    assert suites.squad("k8s_leader") == "kubernetes"


def _stub_prep(train, val, heldout):
    return {"split": {"train": train, "val": val, "heldout": heldout}, "seeds": {"instruction:x": "s"},
            "agents": {"k8s_leader"}, "reach": {}, "deny": {"stg-nordic-4"}, "src": "/nowhere",
            "fake": ["k8s_investigator"]}


class _Ledger:
    def __init__(self):
        self.n, self.kinds = 0.0, []

    def spent(self):
        return self.n

    def add(self, usd, kind):
        self.n += usd
        self.kinds.append(kind)


def test_synth_never_in_val_or_heldout(tmp_path, monkeypatch):
    import optimize
    from gepa_omnis import llm
    train = [_item(_task(id="tr1", prompt="Is the queue consumer healthy? Check it.",
                         fake={"k8s_investigator": [{"reply": "Consumer lag is zero."}]}), "train.json")]
    val = [_item({"id": "v1", "prompt": "Check whether the backup ran.", "fake": {}}, "val.json")]
    held = [_item(HELD)]
    prep = _stub_prep(train, val, held)
    ledger = _Ledger()
    calls = []

    def chat(p):
        calls.append(p)
        ledger.add(0.01, "synth")
        return "```json\n" + json.dumps([
            _task(prompt="An API returns errors after a config change. Find the cause."),
            _task(prompt="A worker never starts after a config change. Find the cause."),
            _task(prompt="Find why the nightly report job keeps failing after the storage migration."),
            _task(prompt="On stg-nordic-4 a service fails. Find the cause.")]) + "\n```"

    monkeypatch.setattr(llm, "from_omnis", lambda src, ref, led, kind: chat if kind == "synth" else None)
    monkeypatch.setattr(optimize, "_seed_failures", lambda *a: {"k8s_leader": ["Run 1: FAILED"]})

    def split(items, adapter_for, seeds, k, agents):
        assert k == 3 and all(i.task_id.startswith("synth-") for i in items)
        return {f"{i.task_file}:{i.task_id}": ([True, False] if i.task_id == "synth-1" else [True, True])
                for i in items}
    monkeypatch.setattr(optimize, "_headroom_split", split)
    cfg = {"synth": {"n": 4, "k": 3}, "ceiling_usd": 100, "search_share": 0.5, "models": ["m"],
           "workers": 1, "reflection_ref": "premium", "repeat_search": 1}
    out_train, info = optimize._synth_train(cfg, prep, tmp_path, ledger)
    assert [i.task_id for i in out_train] == ["tr1", "synth-1"]
    assert out_train[1].task_file == str(tmp_path / "synth-tasks.json")
    assert prep["split"]["val"] == val and prep["split"]["heldout"] == held
    assert info["generated"] == 4 and info["kept"] == 1
    assert sorted(info["rejected"].values()) == [1, 1] and len(calls) == 1
    assert ledger.kinds == ["synth"]
    saved = json.loads((tmp_path / "synth-tasks.json").read_text())
    assert [t["id"] for t in saved["tasks"]] == ["synth-1"] and saved["tasks"][0]["squad"] == "kubernetes"
    # resume: nothing generated nor run again
    monkeypatch.setattr(optimize, "_headroom_split", lambda *a: 1 / 0)
    monkeypatch.setattr(optimize, "_seed_failures", lambda *a: 1 / 0)
    again, _ = optimize._synth_train(cfg, prep, tmp_path, ledger)
    assert [i.task_id for i in again] == ["tr1", "synth-1"]
    assert optimize._synth_train({}, prep, tmp_path / "off", ledger) == (train, None)


def test_synth_stops_at_ceiling(tmp_path, monkeypatch):
    import optimize
    prep = _stub_prep([_item(_task(id="tr1"), "train.json")], [], [])
    ledger = _Ledger()
    ledger.n = 50
    cfg = {"synth": {"n": 3, "k": 5}, "ceiling_usd": 100, "search_share": 0.5, "models": ["m"],
           "workers": 1, "reflection_ref": "premium", "repeat_search": 1}
    monkeypatch.setattr(optimize, "_seed_failures", lambda *a: pytest.fail("must not start"))
    with pytest.raises(SystemExit):
        optimize._synth_train(cfg, prep, tmp_path, ledger)


def test_cmd_run_trains_on_synth_and_validates_on_val(tmp_path, monkeypatch):
    import types

    import gepa
    import optimize
    from gepa_omnis import llm
    monkeypatch.setattr(optimize, "HERE", tmp_path)
    tr, v = NS(task_id="tr"), NS(task_id="v")
    syn = NS(task_id="synth-1")
    monkeypatch.setattr(optimize, "prepare", lambda cfg: {
        "src": tmp_path, "reach": {}, "agents": {"coder"}, "seeds": {"instruction:coder": "s"},
        "split": {"train": [tr], "val": [v], "heldout": []}, "deny": set(), "keep": {},
        "leaders": ["coder"], "fake": []})
    monkeypatch.setattr(llm, "from_omnis", lambda *a, **k: (lambda p: ""))
    monkeypatch.setattr(optimize, "_workers", lambda *a, **k: [])
    monkeypatch.setattr(optimize, "_synth_train", lambda cfg, prep, out, ledger: ([tr, syn], {"generated": 3,
                        "kept": 1, "rejected": {}}))
    seen = {}

    def fake_optimize(**kw):
        seen.update(kw)
        return types.SimpleNamespace(best_candidate={"instruction:coder": "s"}, val_aggregate_scores=[0.5])
    monkeypatch.setattr(gepa, "optimize", fake_optimize)
    monkeypatch.setattr(optimize, "_heldout_phase", lambda *a: ({}, {}))
    monkeypatch.setattr(optimize.verdict, "decide", lambda *a, **k: {"adopt": False, "rows": []})
    monkeypatch.setattr(optimize.report, "patch", lambda *a: "")
    monkeypatch.setattr(optimize.report, "write", lambda *a, **k: tmp_path / "r.md")
    cfg = dict(optimize.DEFAULTS, name="r", omnis_ref="d", components=["instruction:coder"], models=["m"],
               verdict_models=["m"], synth={"n": 3, "k": 5})
    optimize.cmd_run(cfg)
    assert seen["trainset"] == [tr, syn] and seen["valset"] == [v]


def test_seed_failures_collects_failed_tasks(tmp_path, monkeypatch):
    import contextlib
    import optimize
    a, b = _item(_task(id="a"), "train.json"), _item(_task(id="b"), "train.json")

    class Ad:
        def evaluate(self, items, cand, capture_traces=False):
            assert capture_traces
            recs = {"a": [{"status": "done", "quality_gate": True}],
                    "b": [{"status": "done", "quality_gate": False, "answer": "nope"}]}
            return NS(scores=[1.0 if i.task_id == "a" else 0.0 for i in items],
                      trajectories=[{"item": i, "records": recs[i.task_id]} for i in items])
    seen = {}

    def seed_adapter(cfg, prep, out, ledger, repeat, records):
        seen["repeat"] = repeat
        return lambda items, fake: contextlib.nullcontext(Ad())
    monkeypatch.setattr(optimize, "_seed_adapter", seed_adapter)
    prep = _stub_prep([a, b], [], [])
    fails = optimize._seed_failures({"repeat_search": 2}, prep, tmp_path, None, [a, b])
    assert list(fails) == ["k8s_leader"] and len(fails["k8s_leader"]) == 1
    assert "FAILED" in fails["k8s_leader"][0] and seen["repeat"] == 2
    monkeypatch.setattr(optimize, "_seed_adapter", lambda *x: 1 / 0)
    assert optimize._seed_failures({"repeat_search": 2}, prep, tmp_path, None, [a, b]) == fails


def test_report_lists_synth_counts(tmp_path):
    from gepa_omnis import report
    p = report.write(tmp_path, "r", "d", {"components": ["c"], "models": ["m"]}, {}, {}, [],
                     {"adopt": False, "rows": []}, {}, "",
                     synth={"k": 5, "generated": 9, "rejected": {"denylist": 2, "copies held-out wording": 1},
                            "filtered": 6, "kept": 2})
    text = p.read_text()
    assert "9 tasks generated, 3 rejected" in text and "6 seeded 5x, 2 kept" in text
    assert "- rejected, denylist: 2" in text
