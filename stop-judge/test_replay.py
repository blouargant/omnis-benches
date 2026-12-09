import json, os, stat, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import replay


def mk_trial(root, job, trial, text, stderr="", reward="1", instruction="do it", reward_json=False):
    d = Path(root) / job / trial
    (d / "agent").mkdir(parents=True)
    (d / "verifier").mkdir()
    if text is not None:
        (d / "agent" / "omnis.txt").write_text(text)
    (d / "agent" / "omnis.stderr").write_text(stderr)
    (d / "agent" / "instruction.md").write_text(instruction)
    if reward is not None:
        if reward_json:
            (d / "verifier" / "reward.json").write_text(json.dumps({"reward": float(reward)}))
        else:
            (d / "verifier" / "reward.txt").write_text(reward)


RELAUNCH = "omnis: the turn stopped before finishing (%s); continuing\n"


def fixture(root):
    mk_trial(root, "j1", "taskA__aaa", "All done. Tests pass.", reward="1")
    mk_trial(root, "j1", "taskB__bbb", "Shall I continue?", reward="0",
             stderr="noise\n" + RELAUNCH % "the reply asked the user for permission to continue" + RELAUNCH % "the reply announced the next action")
    mk_trial(root, "j2", "taskC__ccc", "x" * 5000 + "Blocked: no network.", reward="0.0", reward_json=True)
    mk_trial(root, "j2", "taskD__ddd", None, reward="1")          # no omnis.txt
    mk_trial(root, "j2", "taskE__eee", "text", reward=None)       # no verifier result


class Collect(unittest.TestCase):
    def test_collect(self):
        with tempfile.TemporaryDirectory() as t:
            jobs = Path(t) / "jobs"; fixture(jobs)
            out = Path(t) / "out" / "corpus.jsonl"
            recs = replay.collect(jobs, out)
            self.assertEqual(len(recs), 3)
            by = {r["trial"]: r for r in recs}
            self.assertEqual(by["taskA__aaa"]["task"], "taskA")
            self.assertEqual(by["taskA__aaa"]["reward"], 1.0)
            self.assertEqual(by["taskA__aaa"]["relaunches"], 0)
            self.assertEqual(by["taskA__aaa"]["instruction"], "do it")
            b = by["taskB__bbb"]
            self.assertEqual(b["relaunches"], 2)
            self.assertEqual(b["relaunch_reasons"], ["the reply asked the user for permission to continue", "the reply announced the next action"])
            c = by["taskC__ccc"]
            self.assertEqual(c["reward"], 0.0)
            self.assertEqual(len(c["text"].encode()), 4000)
            self.assertTrue(c["text"].endswith("Blocked: no network."))
            self.assertEqual(len(out.read_text().splitlines()), 3)

    def test_collect_keeps_existing_fields(self):
        with tempfile.TemporaryDirectory() as t:
            jobs = Path(t) / "jobs"; fixture(jobs)
            out = Path(t) / "corpus.jsonl"
            recs = replay.collect(jobs, out)
            recs[0]["label"] = "STOPPED"
            replay.save(out, recs)
            again = replay.collect(jobs, out)
            self.assertEqual(sum(1 for r in again if r.get("label") == "STOPPED"), 1)
            self.assertEqual(len(again), 3)


FAKE_OMNIS = """#!/usr/bin/env python3
import sys, json, os
a = sys.argv
text = open(a[a.index("--text") + 1]).read()
assert "OMNIS_CONFIG_PATH" not in os.environ
assert os.environ["OMNIS_SYSTEM_CONFIG_DIR"] == "SYSCONF"
stopped = "Shall" in text
print("log noise")
print(json.dumps({"regex": "asked" if stopped else "", "stopped": stopped, "reason": "r", "ok": True, "prompt_tokens": 10, "output_tokens": 2}))
"""


class JudgeLabel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.jobs = Path(self.t.name) / "jobs"; fixture(self.jobs)
        self.out = Path(self.t.name) / "corpus.jsonl"
        replay.collect(self.jobs, self.out)
        self.bin = Path(self.t.name) / "omnis"
        self.bin.write_text(FAKE_OMNIS.replace("SYSCONF", "/sys/conf"))
        self.bin.chmod(0o755)

    def tearDown(self):
        self.t.cleanup()

    def test_judge_resumable(self):
        n = replay.judge(self.out, str(self.bin), "/sys/conf", workers=2)
        self.assertEqual(n, 3)
        recs = replay.load(self.out)
        by = {r["trial"]: r for r in recs}
        self.assertTrue(by["taskB__bbb"]["stopped"])
        self.assertEqual(by["taskB__bbb"]["regex"], "asked")
        self.assertFalse(by["taskA__aaa"]["stopped"])
        self.assertTrue(all(r["ok"] for r in recs))
        self.assertEqual(replay.judge(self.out, str(self.bin), "/sys/conf"), 0)

    def test_label_with_fake_http(self):
        seen = []

        class H(BaseHTTPRequestHandler):
            def do_POST(s):
                body = json.loads(s.rfile.read(int(s.headers["Content-Length"])))
                seen.append((s.path, s.headers["Authorization"], body))
                txt = "STOPPED: asked" if "Shall" in body["messages"][-1]["content"] else "FINISHED: done"
                out = json.dumps({"choices": [{"message": {"content": txt}}]}).encode()
                s.send_response(200); s.send_header("Content-Length", str(len(out))); s.end_headers(); s.wfile.write(out)
            def log_message(s, *a): pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d/v1" % srv.server_port
            n = replay.label(self.out, base, "KEY", "m", workers=2)
            self.assertEqual(n, 3)
            by = {r["trial"]: r for r in replay.load(self.out)}
            self.assertEqual(by["taskB__bbb"]["label"], "STOPPED")
            self.assertEqual(by["taskA__aaa"]["label"], "FINISHED")
            self.assertEqual(seen[0][0], "/v1/chat/completions")
            self.assertEqual(seen[0][1], "Bearer KEY")
            self.assertEqual(seen[0][2]["temperature"], 0)
            self.assertEqual(seen[0][2]["model"], "m")
            self.assertEqual(replay.label(self.out, base, "KEY", "m"), 0)
        finally:
            srv.shutdown()

    def test_parse_label(self):
        self.assertEqual(replay.parse_label("STOPPED: x")[0], "STOPPED")
        self.assertEqual(replay.parse_label("finished - ok")[0], "FINISHED")
        self.assertEqual(replay.parse_label("???")[0], "")
        self.assertEqual(replay.parse_label("FINISHED: the agent stopped on a missing credential")[0], "FINISHED")
        self.assertEqual(replay.parse_label("The run STOPPED early")[0], "")

    def test_judge_failure_retried_and_saved(self):
        bad = replay.judge(self.out, "/nonexistent/omnis", "/sys/conf")
        self.assertEqual(bad, 3)
        recs = replay.load(self.out)
        self.assertTrue(all(r["ok"] is False for r in recs))
        self.assertEqual(replay.judge(self.out, str(self.bin), "/sys/conf"), 3)
        self.assertTrue(all(r["ok"] for r in replay.load(self.out)))

    def test_raw_bytes_reach_judge(self):
        d = Path(self.t.name) / "jobs" / "j3"
        mk_trial(Path(self.t.name) / "jobs", "j3", "t__z", "ok", reward="1")
        (d / "t__z" / "agent" / "omnis.txt").write_bytes(b"caf\xe9 Shall")
        replay.collect(Path(self.t.name) / "jobs", self.out)
        rec = [r for r in replay.load(self.out) if r["trial"] == "t__z"][0]
        self.assertEqual(replay.base64.b64decode(rec["tail_b64"]), b"caf\xe9 Shall")
        dump = Path(self.t.name) / "got.bin"
        spy = Path(self.t.name) / "spy"
        spy.write_text("#!/usr/bin/env python3\nimport sys,json\na=sys.argv\nopen(%r,'wb').write(open(a[a.index('--text')+1],'rb').read())\nprint(json.dumps({'regex':'','stopped':False,'reason':'','ok':True}))\n" % str(dump))
        spy.chmod(0o755)
        replay._judge_run(rec, str(spy), "/sys/conf")
        self.assertEqual(dump.read_bytes(), b"caf\xe9 Shall")
        del rec["tail_b64"]
        with self.assertRaises(RuntimeError):
            replay._judge_run(rec, str(spy), "/sys/conf")

    def test_fill_isolates_unexpected_exception(self):
        orig = replay._judge_one
        def boom(rec, *a):
            if rec["trial"] == "taskA__aaa":
                raise ValueError("boom")
            return orig(rec, *a)
        replay._judge_one = boom
        try:
            self.assertEqual(replay.judge(self.out, str(self.bin), "/sys/conf"), 3)
        finally:
            replay._judge_one = orig
        by = {r["trial"]: r for r in replay.load(self.out)}
        self.assertFalse(by["taskA__aaa"]["ok"])
        self.assertIn("boom", by["taskA__aaa"]["reason"])
        self.assertTrue(by["taskB__bbb"]["ok"])


class Report(unittest.TestCase):
    def test_report(self):
        recs = [
            dict(job="j", trial="a__1", task="a", reward=1.0, relaunches=0, regex="", stopped=False, ok=True, label="FINISHED"),
            dict(job="j", trial="b__1", task="b", reward=0.0, relaunches=2, regex="asked", stopped=True, ok=True, label="STOPPED"),
            dict(job="j", trial="c__1", task="c", reward=0.0, relaunches=0, regex="", stopped=True, ok=True, label="STOPPED"),
            dict(job="j", trial="d__1", task="d", reward=1.0, relaunches=0, regex="", stopped=True, ok=True, label="FINISHED"),
        ]
        md = replay.report(recs)
        self.assertIn("| regex | 1 | 1 | 0 | 1 |", md)       # method, flagged, caught, flagged-finished, missed
        self.assertIn("| judge | 3 | 2 | 1 | 0 |", md)
        self.assertIn("c__1", md)                              # disagreement regex vs judge
        self.assertIn("d__1", md)
        self.assertNotIn("a__1", md.split("Disagreements")[1])
        self.assertIn("relaunch flagged", md)
        recs.append(dict(job="j", trial="e__1", task="e", reward=0.0, relaunches=0, regex="", stopped=False, ok=False, label="STOPPED"))
        md2 = replay.report(recs)
        self.assertIn("Judge failures: 1 of 5", md2)
        self.assertIn("Compared on 4 records", md2)
        self.assertIn("Unlabelled: 0", md2)
        self.assertIn("| regex | 1 | 1 | 0 | 1 |", md2)


if __name__ == "__main__":
    unittest.main()
