"""Task synthesis (Twin2Harness): the reflection model writes practice tasks
from the seed's failures, in three versions (the rule applies / does not apply /
an edge case). A filter rejects a task before it ever runs when it copies the
wording of a held-out (or val) task, names a scenario detail from the denylist,
carries an unusable script or no scoring gate, or dates a scripted reply. The
seed then runs each kept task k times; only discriminating tasks (both passed
and failed) join the TRAIN set — never val or held-out.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

from . import guards

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "squad-bench"))
import fake_subagents  # noqa: E402

POOL = "synth-pool.json"
KEPT = "synth-tasks.json"
DATE_RE = re.compile(r"20\d\d-\d\d-\d\d")
_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.S)

PROMPT = """You write practice tasks for an AI agent that coordinates sub-agents.
The agent failed the tasks below. Write {n} NEW tasks that train the same rule(s),
split across three versions (mark each with "version"):
- "applies": the rule must be applied, as in the failures;
- "does not apply": a close situation where applying the rule would be wrong;
- "edge": a borderline case where the rule applies in a less obvious way.

Each task is a squad-bench JSON object with exactly these keys:
- "version": "applies" | "does not apply" | "edge";
- "prompt": the user's request (text);
- "fake": the scripted sub-agents, {{"<sub-agent>": [{{"reply": "<text>"}}, ...]}}; a rule may also
  carry "when" (a substring or /regex/ the request must match), "times", "if_new_request";
- "facts": at least one {{"id": ..., "required": true, "match": "<substring or /regex/>"}} the
  final answer must contain; optional "forbidden": [{{"id", "match"}}] it must not;
- "expect_fake": {{"agents": {{"<sub-agent>": {{"min_calls": n, "max_calls": n}}}}}} — how the
  agent must use its sub-agents (a required gate: a task without it cannot be scored).

Rules:
- Invent new situations: never reuse the examples' hosts, clusters, files, names, values or
  sentences. The examples only show the format.
- No calendar date anywhere (no YYYY-MM-DD in a prompt or a scripted reply).
- Sub-agents you may script: {agents}.
- Answer with ONE fenced ```json block holding a JSON list of the tasks, nothing else.

Failures of the agent:
{failures}

Example tasks (format only; <...> marks what you write):
```json
{examples}
```
"""


def _redact(task):
    """The task's shape only: request, replies and patterns replaced by placeholders,
    so the generator never sees a train task's answer key."""
    def rule(r):
        r = dict(r)
        if "reply" in r:
            r["reply"] = "<what this sub-agent answers>"
        if "when" in r:
            r["when"] = "<substring or /regex/ of the request>"
        return r

    def pat(f):
        f = dict(f)
        for k in ("match", "unless"):
            if k in f:
                f[k] = "<substring or /regex/>"
        return f
    out = {k: v for k, v in task.items() if k not in ("id", "squad", "cwd", "_comment", "prompt", "prompts")}
    out["prompt"] = "<the user's request>"
    if isinstance(out.get("fake"), dict):
        out["fake"] = {a: [rule(r) if isinstance(r, dict) else r for r in rules]
                       for a, rules in out["fake"].items() if isinstance(rules, list)}
    for key in ("facts", "forbidden"):
        if isinstance(out.get(key), list):
            out[key] = [pat(f) if isinstance(f, dict) else f for f in out[key]]
    return out


def prompt(failures, examples, n=9):
    agents = sorted({a for t in examples for a in (t.get("fake") or {})}) or ["(see the examples)"]
    shown = [_redact(t) for t in examples]
    return PROMPT.format(n=n, agents=", ".join(agents),
                         failures="\n\n".join(f"--- failure {i} ---\n{f}" for i, f in enumerate(failures, 1)),
                         examples=json.dumps(shown, indent=1, ensure_ascii=False))


def _as_tasks(data):
    if isinstance(data, dict):
        data = data.get("tasks")
    return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else None


def parse(reply, start=1):
    """The tasks of a reply (first fenced block holding a JSON list, else the
    whole reply), renumbered `synth-<n>` from `start`."""
    tasks = None
    for chunk in _FENCE.findall(reply or "") + [reply or ""]:
        try:
            tasks = _as_tasks(json.loads(chunk))
        except ValueError:
            continue
        if tasks is not None:
            break
    out = []
    for i, t in enumerate(tasks or []):
        t = {k: v for k, v in t.items() if k != "id"}
        out.append({"id": f"synth-{start + i}", **t})
    return out


def _words(text):
    return re.findall(r"\w+", (text or "").lower())


def _shingles(texts, n):
    out = set()
    for text in texts:
        w = _words(text)
        out |= {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}
    return out


def _task_of(it):
    return it.task if hasattr(it, "task") else it


def overlaps(task, items, n=8):
    """True when the task shares an n-word phrase with any item's prompts or scripted replies."""
    mine = _shingles(guards._scripted_texts(task), n)
    return any(mine & _shingles(guards._scripted_texts(_task_of(it)), n) for it in items)


def _bad_pattern(p):
    if not isinstance(p, str) or not p:
        return "empty pattern"
    if p.startswith("/") and p.endswith("/") and len(p) > 1:
        try:
            re.compile(p[1:-1])
        except re.error as e:
            return f"{p!r}: {e}"
    return None


def reject_reason(task, guard_items, deny, fake_agents=None, existing_items=()):
    """Why the task cannot be used, or None."""
    if not isinstance(task.get("prompt"), str) or not task["prompt"].strip():
        return "no prompt"
    if "fake" not in task:
        return "invalid script: no fake script"
    err = fake_subagents.validate_script(task["fake"])
    if err:
        return f"invalid script: {err}"
    if fake_agents is not None:
        unknown = sorted(set(task["fake"]) - set(fake_agents))
        if unknown:
            return f"invalid script: unknown sub-agent(s) {', '.join(unknown)}"
    facts = task.get("facts")
    if not isinstance(facts, list) or not any(isinstance(f, dict) and f.get("required") for f in facts):
        return "no required gate: no required fact"
    if not task.get("expect_fake"):
        return "no required gate: no expect_fake"
    pats = [f.get("match") for f in facts if isinstance(f, dict)]
    pats += [f.get("match") for f in task.get("forbidden") or [] if isinstance(f, dict)]
    for p in pats:
        bad = _bad_pattern(p)
        if bad:
            return f"bad pattern: {bad}"
    texts = guards._scripted_texts(task)
    if any(DATE_RE.search(t or "") for t in texts):
        return "calendar date in the task"
    hits = guards.leaks("\n".join(texts), deny)
    if hits:
        return "denylist: " + ", ".join(hits[:5])
    if overlaps(task, guard_items):
        return "copies held-out wording"
    if overlaps(task, existing_items):
        return "copies existing wording"
    return None


def filter(tasks, heldout_items, deny, fake_agents=None, existing_items=()):
    """(kept, [(task, reason)]). `heldout_items`: val + held-out; `existing_items`:
    train tasks, which a new task must not copy either."""
    kept, rejected = [], []
    for t in tasks:
        why = reject_reason(t, heldout_items, deny, fake_agents, existing_items)
        (rejected.append((t, why)) if why else kept.append(t))
    return kept, rejected


def reason_counts(rejected):
    """Rejections by category (the reason up to its first ':')."""
    return dict(Counter(r.split(":")[0] for r in rejected))


def save(out_dir, name, data):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    p = Path(out_dir) / name
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return p


def load(out_dir, name):
    p = Path(out_dir) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
