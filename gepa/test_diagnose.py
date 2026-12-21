import json

from gepa_omnis import report
from gepa_omnis.adapter import OmnisAdapter
from gepa_omnis.diagnose import Diagnoser, first_wrong_step, record_view, review
from gepa_omnis.ledger import Ledger
from gepa_omnis.llm import Chat
from gepa_omnis.suites import Item
from test_adapter import FakeWorker, rec


class Stub:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def __call__(self, prompt):
        self.calls.append(prompt)
        return self.reply


STEP = "STEP: it skipped the lookup\nCAUSE: the instruction never says to check first"
item = Item("leader", "f.json", "t1", {"id": "t1", "prompt": "do it",
            "facts": [{"id": "f", "pattern": "SECRETPATTERN"}],
            "fake": {"helper": [{"reply": "SCRIPTEDREPLY"}]}})
bad = rec(False, answer="wrong", leader_tools={"Read": 2}, facts={"pattern": "SECRETPATTERN"})


def run(tmp_path, d, recs=None):
    ad = OmnisAdapter([FakeWorker({"t1": [recs or [bad]]})], 1, Ledger(tmp_path / "l.jsonl"),
                      {"instruction:leader": {"leader"}})
    ad.diagnoser = d
    b = ad.evaluate([item], {"instruction:leader": "x"}, capture_traces=True)
    return ad.make_reflective_dataset({"instruction:leader": "x"}, b, ["instruction:leader"])["instruction:leader"]


def test_confirmed_cause_in_feedback(tmp_path):
    d = Diagnoser(Stub(STEP), Stub("CONFIRM"))
    rows = run(tmp_path, d)
    assert "Confirmed cause: the instruction never says to check first" in rows[0]["Feedback"]
    assert d.stats() == {"diagnosed": 1, "confirmed": 1, "rejected": 0, "failed": 0}


def test_rejected_cause_dropped(tmp_path):
    d = Diagnoser(Stub(STEP), Stub("REJECT"))
    assert "Confirmed cause" not in run(tmp_path, d)[0]["Feedback"]
    assert d.rejected == 1


def test_maybe_counts_as_reject():
    assert review(Stub("maybe"), "c", bad) is False
    assert review(Stub("CONFIRM."), "c", bad) is True


def test_leaky_cause_dropped(tmp_path):
    d = Diagnoser(Stub("CAUSE: it ignored widget_9"), Stub("CONFIRM"), deny={"widget_9"})
    assert "Confirmed" not in run(tmp_path, d)[0]["Feedback"]
    assert d.rejected == 1


def test_offline_writes_and_adds_nothing(tmp_path):
    p = tmp_path / "causes.jsonl"
    rev = Stub("CONFIRM")
    d = Diagnoser(Stub(STEP), rev, offline=True, causes_path=p)
    assert "Confirmed" not in run(tmp_path, d)[0]["Feedback"]
    assert json.loads(p.read_text())["cause"].startswith("the instruction")
    assert rev.calls == []


def test_no_leak_to_models(tmp_path):
    from gepa_omnis import score
    r = rec(False, answer="wrong", leader_tools={"Read": 1}, facts={"missing": ["f"], "pattern": "SECRETPATTERN"},
            forbidden_hits=["FORBIDDENPAT"], fake={"requests": [{"agent": "helper", "request": "ask x"}],
                                                   "replies": ["SCRIPTEDREPLY"]})
    it = Item("leader", "f.json", "t1", {"id": "t1", "prompt": "do it",
              "facts": [{"id": "f", "pattern": "SECRETPATTERN"}], "forbidden": ["FORBIDDENPAT"],
              "fake": {"helper": [{"reply": "SCRIPTEDREPLY"}]}})
    gen, rev = Stub(STEP), Stub("CONFIRM")
    Diagnoser(gen, rev).causes(it, [r], score.feedback(it, [r]), 1)
    for p in gen.calls + rev.calls:
        for w in ("SECRETPATTERN", "SCRIPTEDREPLY", "FORBIDDENPAT"):
            assert w not in p
    assert rev.calls and "ask x" in gen.calls[0]


class Boom:
    def __call__(self, prompt):
        raise OSError("429")


def test_errors_contained_and_not_cached(tmp_path):
    for d in (Diagnoser(Boom(), Stub("CONFIRM")), Diagnoser(Stub(STEP), Boom())):
        assert "Confirmed" not in run(tmp_path, d)[0]["Feedback"]
        assert d.failed == 1 and d.rejected == 0 and d._cache == {}


def test_unparseable_is_failed_not_rejected(tmp_path):
    d = Diagnoser(Stub("no idea"), Stub("CONFIRM"))
    run(tmp_path, d)
    assert d.failed == 1 and d.rejected == 0 and d.diagnosed == 0


def test_cap_cache_and_stop(tmp_path):
    chat = Stub(STEP)
    d = Diagnoser(chat, Stub("CONFIRM"), max_per_step=1)
    run(tmp_path, d, [bad, rec(False, answer="other")])
    assert len(chat.calls) == 1
    run(tmp_path, d, [bad])                       # same record: cached
    assert len(chat.calls) == 1
    s = Stub(STEP)
    d2 = Diagnoser(s, Stub("CONFIRM"), stop=lambda: True)
    assert "Confirmed" not in run(tmp_path, d2)[0]["Feedback"] and s.calls == []


def test_off_makes_no_call(tmp_path):
    assert "Confirmed" not in run(tmp_path, None)[0]["Feedback"]


def test_review_cost_charged_as_review(tmp_path):
    led = Ledger(tmp_path / "l2.jsonl")
    c = Chat("m", "http://x", "k", led, (1.0, 1.0), "review")
    import urllib.request, io
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    orig = urllib.request.urlopen
    urllib.request.urlopen = lambda *a, **k: R(json.dumps(
        {"usage": {"prompt_tokens": 10, "completion_tokens": 5},
         "choices": [{"message": {"content": "CONFIRM"}}]}).encode())
    try:
        assert review(c, "c", bad)
    finally:
        urllib.request.urlopen = orig
    assert led.by_kind() == {"review": 15e-6}


def test_report_confirm_rate(tmp_path):
    p = report.write(tmp_path, "n", "2026-01-01", {"components": ["a"], "models": ["m"]}, {"a": "x"},
                     {"a": "x"}, [(0, 0.5)], {"adopt": False, "rows": []}, {"eval": 1.0}, "",
                     diagnose={"diagnosed": 4, "confirmed": 3, "rejected": 1, "failed": 2})
    assert "confirm rate 75%" in p.read_text() and "2 failed" in p.read_text()
