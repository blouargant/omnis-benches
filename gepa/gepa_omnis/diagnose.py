"""Failure diagnosis with an independent reviewer (after Rayo's method).

For a failed record, the reflection model names the first wrong step and its
cause; a second model, from another family, confirms or rejects it. Only
confirmed causes reach the feedback the proposer reads. The models see the
record's tool calls, the requests sent to sub-agents and the answer: never the
task's fact patterns, forbidden patterns or scripted sub-agent replies.
"""
import hashlib
import json
import logging
import re
import threading
from pathlib import Path

from . import guards, score

log = logging.getLogger("gepa_omnis")
ANSWER_CHARS = score.ANSWER_CHARS
REQUEST_CHARS = score.REQUEST_CHARS

FIRST_WRONG_STEP = """An agent failed a task. Read what it did and find the FIRST step that went wrong.

{feedback}

What the agent did:
{view}

Reply in exactly two lines:
STEP: <the first wrong step, in one sentence>
CAUSE: <why the agent took it: the missing or misleading instruction, in one sentence>
Do not quote the task's expected answer."""

REVIEW = """A reviewer must check a diagnosis of an agent failure.

What the agent did:
{view}

Diagnosis (cause of the first wrong step):
{cause}

Is this cause supported by what the agent did, and is it the reason the task failed?
Answer with one word: CONFIRM or REJECT."""


def record_view(rec):
    """The parts of a record a diagnosis model may read."""
    lines = [f"Status: {rec.get('status')}"]
    if rec.get("leader_tools"):
        lines.append("Tools the agent called: " + ", ".join(
            f"{t}x{n}" for t, n in sorted(rec["leader_tools"].items())))
    for a, tools in sorted((rec.get("subagent_tools") or {}).items()):
        lines.append(f"Sub-agent {a} ran: " + ", ".join(f"{t}x{n}" for t, n in sorted(tools.items())))
    for q in (rec.get("fake") or {}).get("requests") or []:
        lines.append(f"Request to {q.get('agent')}: {(q.get('request') or '')[:REQUEST_CHARS]}")
    ans = (rec.get("answer") or "").strip()
    lines.append("Final answer: " + (ans[:ANSWER_CHARS] if ans else "(empty)"))
    return "\n".join(lines)


def _identity(rec, key):
    blob = json.dumps([key, rec.get("answer"), rec.get("status"), rec.get("leader_tools"),
                       rec.get("subagent_tools")], sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()


def first_wrong_step(chat, record, feedback):
    """{"step", "cause"} or None when the reply cannot be read."""
    reply = chat(FIRST_WRONG_STEP.format(feedback=feedback, view=record_view(record)))
    step = re.search(r"^\s*STEP:\s*(.+)$", reply, re.M)
    cause = re.search(r"^\s*CAUSE:\s*(.+)$", reply, re.M)
    if not cause:
        return None
    return {"step": step.group(1).strip() if step else "", "cause": cause.group(1).strip()}


def review(chat, cause, record):
    """True only when the reviewer answers CONFIRM."""
    reply = chat(REVIEW.format(view=record_view(record), cause=cause)).strip().upper()
    return reply.startswith("CONFIRM")


class Diagnoser:
    def __init__(self, chat, reviewer, deny=(), max_per_step=6, offline=False, causes_path=None,
                 stop=None):
        self.chat, self.reviewer, self.deny = chat, reviewer, set(deny)
        self.max_per_step, self.offline, self.causes_path = max_per_step, offline, causes_path
        self.stop = stop            # callable -> True once the search ceiling is reached
        self.diagnosed = self.confirmed = self.rejected = self.failed = 0
        self._cache, self._lock = {}, threading.Lock()

    def stats(self):
        return {"diagnosed": self.diagnosed, "confirmed": self.confirmed, "rejected": self.rejected, "failed": self.failed}

    def _write(self, row):
        if self.causes_path:
            Path(self.causes_path).parent.mkdir(parents=True, exist_ok=True)
            with self._lock, open(self.causes_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def diagnose(self, rec, feedback, key=""):
        """The confirmed cause (str) or None. Never diagnoses a record twice."""
        ident = _identity(rec, key)
        if ident in self._cache:
            return self._cache[ident]
        try:
            out = first_wrong_step(self.chat, rec, feedback)
            if out is None:
                self.failed += 1            # unreadable reply: not cached, may be retried
                return None
            self.diagnosed += 1
            cause = None
            if self.offline:
                self._write({"task": key, **out})
            elif guards.leaks(out["cause"], self.deny):
                self.rejected += 1
            elif review(self.reviewer, out["cause"], rec):
                self.confirmed += 1
                cause = out["cause"]
            else:
                self.rejected += 1
        except Exception as e:              # advisory feature: never abort the run
            log.warning("diagnosis failed for %s: %s", key, e)
            self.failed += 1
            return None
        self._cache[ident] = cause
        return cause

    def causes(self, item, recs, feedback, budget):
        """(confirmed causes of the failed records of one task, calls used of `budget`)."""
        found, used = [], 0
        key = f"{item.task_file}:{item.task_id}"
        for r in recs:
            if score.is_infra(r) or score.passed(r):
                continue
            if _identity(r, key) in self._cache:
                c = self._cache[_identity(r, key)]
            elif used >= budget or (self.stop and self.stop()):
                continue
            else:
                c, used = self.diagnose(r, feedback, key), used + 1
            if c:
                found.append(c)
        return found, used
