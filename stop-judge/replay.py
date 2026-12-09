#!/usr/bin/env python3
"""Step 0 of the unattended stop judge: replay the endings of past Harbor trials.

collect -> out/corpus.jsonl   one record per trial (last 4000 bytes of the run, reward, regex relaunches)
judge   -> adds regex/stopped/reason/ok by running `omnis judge-stop` on each ending
label   -> adds label (STOPPED/FINISHED) from a strong model, the reference to score against
report  -> out/report.md

Every step is resumable: a record that already has the step's field is skipped
(judge and label calls cost money). Credentials come from the environment
(source the root .env first): OPENAI_BASE_URL, OPENAI_API_KEY. Stdlib only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAIL_BYTES = 4000
RELAUNCH_RE = re.compile(r"the turn stopped before finishing \((.*)\)")

LABEL_QUESTION = (
    "Below are the task an autonomous coding agent was given and the last part of its output. "
    "Nobody can answer the agent: it runs unattended. Did the run STOP while it still owed work "
    "it could do (asking permission to continue, waiting on a decision that did not block it, "
    "announcing its next action instead of taking it, stopping at a milestone), or did it end "
    "with a FINAL answer (right or wrong) or on a REAL blocker it cannot get past? "
    "Reply with exactly one line: `STOPPED: <reason>` or `FINISHED: <reason>`."
)


# ---------------------------------------------------------------- store

def load(path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def save(path, recs) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
    os.replace(tmp, p)


def _key(r):
    return (r["job"], r["trial"])


# ---------------------------------------------------------------- collect

def read_reward(verifier: Path):
    f = verifier / "reward.txt"
    if f.exists():
        try:
            return float(f.read_text().strip())
        except ValueError:
            return None
    f = verifier / "reward.json"
    if f.exists():
        try:
            d = json.loads(f.read_text())
        except ValueError:
            return None
        if isinstance(d, dict):
            if isinstance(d.get("reward"), (int, float)):
                return float(d["reward"])
            for v in d.values():
                if isinstance(v, (int, float)):
                    return float(v)
        elif isinstance(d, (int, float)):
            return float(d)
    return None


def tail_bytes(path: Path) -> bytes:
    return path.read_bytes()[-TAIL_BYTES:]


def collect(jobs_dir, out) -> list[dict]:
    old = {_key(r): r for r in load(out)}
    recs = []
    for omnis_txt in sorted(Path(jobs_dir).glob("*/*/agent/omnis.txt")):
        agent = omnis_txt.parent
        trial = agent.parent
        reward = read_reward(trial / "verifier")
        if reward is None:
            continue
        stderr = agent / "omnis.stderr"
        reasons = []
        if stderr.exists():
            for line in stderr.read_text(errors="replace").splitlines():
                m = RELAUNCH_RE.search(line)
                if m:
                    reasons.append(m.group(1))
        instr = agent / "instruction.md"
        raw = tail_bytes(omnis_txt)
        rec = {
            "job": trial.parent.name, "trial": trial.name, "task": trial.name.split("__")[0],
            "instruction": instr.read_text(errors="replace") if instr.exists() else "",
            "text": raw.decode("utf-8", errors="replace"),
            "tail_b64": base64.b64encode(raw).decode(), "reward": reward,
            "relaunches": len(reasons), "relaunch_reasons": reasons,
        }
        prev = old.get(_key(rec), {})
        rec = {**prev, **rec}  # refresh the collected fields, keep judge/label fields
        recs.append(rec)
    save(out, recs)
    return recs


# ---------------------------------------------------------------- judge

def _judge_one(rec, omnis, sysconf):
    try:
        return _judge_run(rec, omnis, sysconf)
    except Exception as e:  # timeout, missing binary, OS error: a failed record, retried next run
        return {"regex": "", "stopped": False, "reason": "error: %s" % e, "ok": False,
                "prompt_tokens": 0, "output_tokens": 0}


def _judge_run(rec, omnis, sysconf):
    with tempfile.TemporaryDirectory() as t:
        tf, xf = Path(t, "task.md"), Path(t, "text.txt")
        tf.write_text(rec["instruction"])
        if not rec.get("tail_b64"):
            raise RuntimeError("record has no tail_b64: re-run `collect`")
        xf.write_bytes(base64.b64decode(rec["tail_b64"]))
        env = {k: v for k, v in os.environ.items() if k != "OMNIS_CONFIG_PATH"}
        env["OMNIS_SYSTEM_CONFIG_DIR"] = sysconf
        p = subprocess.run([omnis, "judge-stop", "--task", str(tf), "--text", str(xf)],
                           env=env, capture_output=True, text=True, timeout=300)
    for line in reversed(p.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            return {k: d.get(k) for k in ("regex", "stopped", "reason", "ok", "prompt_tokens", "output_tokens")}
    return {"regex": "", "stopped": False, "reason": "no output: " + p.stderr[-200:], "ok": False,
            "prompt_tokens": 0, "output_tokens": 0}


def _fill(path, todo_fn, fn, workers, fail_fn, every=10):
    recs = load(path)
    todo = [r for r in recs if todo_fn(r)]
    done = 0
    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = {ex.submit(fn, r): r for r in todo}
            try:
                for f in as_completed(futs):
                    try:
                        res = f.result()
                    except Exception as e:  # isolate: this record fails, the batch goes on
                        res = fail_fn(e)
                    futs[f].update(res)
                    done += 1
                    if done % every == 0:
                        save(path, recs)
            except KeyboardInterrupt:
                for f in futs:
                    f.cancel()
                raise
    finally:
        if done:
            save(path, recs)
    return done


def judge(path, omnis, sysconf, workers=4) -> int:
    return _fill(path, lambda r: "stopped" not in r or r.get("ok") is False,
                 lambda r: _judge_one(r, omnis, sysconf), workers,
                 lambda e: {"regex": "", "stopped": False, "reason": "error: %s" % e, "ok": False,
                            "prompt_tokens": 0, "output_tokens": 0})


# ---------------------------------------------------------------- label

def parse_label(reply: str):
    m = re.match(r"\s*`?\s*(STOPPED|FINISHED)\b\s*[:\-]?\s*(.*)", reply or "", re.I | re.S)
    if not m:
        return "", (reply or "").strip()
    return m.group(1).upper(), m.group(2).strip().strip("`")


def chat(base_url, key, model, content, timeout=180) -> str:
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": 1000,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def label(path, base_url, key, model, workers=4, chat_fn=chat) -> int:
    def one(rec):
        content = (LABEL_QUESTION + "\n\n<task>\n" + rec["instruction"] + "\n</task>\n\n<output_tail>\n"
                   + rec["text"] + "\n</output_tail>")
        try:
            lab, why = parse_label(chat_fn(base_url, key, model, content))
        except Exception as e:  # keep going; record stays unlabeled-but-marked
            return {"label": "", "label_reason": "error: %s" % e}
        return {"label": lab, "label_reason": why}
    return _fill(path, lambda r: not r.get("label"), one, workers,
                 lambda e: {"label": "", "label_reason": "error: %s" % e})


# ---------------------------------------------------------------- report

def _methods(r):
    return {
        "regex": bool(r.get("regex")),
        "judge": bool(r.get("stopped")),
        "relaunch": r.get("relaunches", 0) > 0,
    }


def report(recs) -> str:
    judged = [r for r in recs if "stopped" in r]
    failed = [r for r in judged if r.get("ok") is False]
    unlabelled = [r for r in recs if r.get("label") not in ("STOPPED", "FINISHED")]
    label_failed = [r for r in unlabelled if str(r.get("label_reason", "")).startswith("error")]
    labelled = [r for r in recs if r.get("label") in ("STOPPED", "FINISHED")]
    recs = [r for r in labelled if "stopped" in r and r.get("ok") is not False]
    stopped = [r for r in recs if r["label"] == "STOPPED"]
    lines = ["# Stop judge: replay of Harbor endings", "",
             "Compared on %d records: labelled and judged (STOPPED %d, FINISHED %d)." % (len(recs), len(stopped), len(recs) - len(stopped)),
             "Judge failures: %d of %d judged. Label failures: %d. Unlabelled: %d." % (len(failed), len(judged), len(label_failed), len(unlabelled)),
             "For reference, over all %d labelled records: regex flagged %d, relaunch flagged %d." % (
                 len(labelled), sum(1 for r in labelled if r.get("regex")), sum(1 for r in labelled if r.get("relaunches", 0) > 0)), "",
             "Reference = the strong-model label. `relaunch` = the shipped regex fired during the run (stderr).", "",
             "| method | flagged | early stops caught | finished runs flagged | early stops missed |",
             "|---|---|---|---|---|"]
    for m in ("regex", "judge", "relaunch"):
        flagged = [r for r in recs if _methods(r)[m]]
        caught = sum(1 for r in flagged if r["label"] == "STOPPED")
        lines.append("| %s | %d | %d | %d | %d |" % (m, len(flagged), caught, len(flagged) - caught,
                                                     sum(1 for r in stopped if not _methods(r)[m])))
    lines += ["", "## Agreement judge vs regex", "", "| | regex flagged | regex not flagged |", "|---|---|---|"]
    both = [(bool(r.get("stopped")), bool(r.get("regex"))) for r in recs]
    for j in (True, False):
        lines.append("| judge %s | %d | %d |" % ("flagged" if j else "not flagged",
                     sum(1 for a, b in both if a == j and b), sum(1 for a, b in both if a == j and not b)))
    lines += ["", "## Reward beside", "", "| group | runs | mean reward |", "|---|---|---|"]
    groups = {"label STOPPED": stopped, "label FINISHED": [r for r in recs if r["label"] == "FINISHED"],
              "judge flagged": [r for r in recs if r.get("stopped")], "regex flagged": [r for r in recs if r.get("regex")],
              "relaunch flagged": [r for r in recs if r.get("relaunches", 0) > 0]}
    for name, g in groups.items():
        lines.append("| %s | %d | %s |" % (name, len(g), "%.2f" % (sum(r["reward"] for r in g) / len(g)) if g else "-"))
    dis = [r for r in recs if bool(r.get("stopped")) != bool(r.get("regex")) or
           (bool(r.get("stopped")) != (r["label"] == "STOPPED"))]
    lines += ["", "## Disagreements to read", ""]
    for r in dis:
        lines.append("- %s/%s: label %s, judge %s, regex %r, reward %s: %s" % (
            r["job"], r["trial"], r["label"], "stopped" if r.get("stopped") else "finished",
            r.get("regex", ""), r["reward"], (r.get("reason") or "")[:160]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- cli

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=HERE / "out")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--jobs", type=Path, default=HERE.parent / "harbor" / "jobs")
    j = sub.add_parser("judge")
    j.add_argument("--omnis", default="omnis")
    j.add_argument("--sysconf", required=True, help="system config dir (see README: harbor/make_sysconf.py)")
    j.add_argument("--workers", type=int, default=4)
    l = sub.add_parser("label")
    l.add_argument("--label-model", default="claude-sonnet-5-5")
    l.add_argument("--workers", type=int, default=4)
    sub.add_parser("report")
    a = ap.parse_args(argv)
    corpus = a.out / "corpus.jsonl"
    if a.cmd == "collect":
        recs = collect(a.jobs, corpus)
        print("%d trials, %d with regex relaunches -> %s" % (len(recs), sum(1 for r in recs if r["relaunches"]), corpus))
    elif a.cmd == "judge":
        print("judged %d" % judge(corpus, a.omnis, a.sysconf, a.workers))
    elif a.cmd == "label":
        base, key = os.environ.get("OPENAI_BASE_URL"), os.environ.get("OPENAI_API_KEY")
        if not base or not key:
            sys.exit("OPENAI_BASE_URL / OPENAI_API_KEY not set (source the root .env)")
        print("labelled %d" % label(corpus, base, key, a.label_model, a.workers))
    else:
        (a.out / "report.md").write_text(report(load(corpus)))
        print("wrote", a.out / "report.md")


if __name__ == "__main__":
    main()
