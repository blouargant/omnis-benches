#!/usr/bin/env python3
"""Summarise one or more Harbor job directories (stdlib only).

    python3 summarize.py jobs/<job> [jobs/<job2> ...] [--jsonl out.jsonl]

One row per trial: task, variant, reward (resolved = reward >= 1, the
leaderboard's binary resolve), tokens (prompt incl. cache / cached / output),
model calls, tool calls, USD cost, agent wall time, the verifier checks
passed (from verifier/reward-details.json when the task has one — TB4 scores
all-pass, so a 0 hides how close the work was), and the exception if the
trial did not complete (an infra error is NOT a fail — the leaderboard retries
then excludes them, so they are reported apart). Then per (job) totals:
resolve rate over scored trials, mean cost per trial, cost per resolved task.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def _secs(t: dict | None) -> float | None:
    if not t or not t.get("started_at") or not t.get("finished_at"):
        return None
    f = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    return (f(t["finished_at"]) - f(t["started_at"])).total_seconds()


# Criteria a pytest-based verifier adds about the run itself, not the work.
_META_CRITERIA = ("pytest_completed_successfully", "pytest_report_available")


def _criteria(o, acc: list) -> None:
    if isinstance(o, dict):
        for c in o.get("criteria") or []:
            if isinstance(c, dict) and c.get("name") not in _META_CRITERIA:
                acc.append(c.get("value") or 0)
        for v in o.values():
            _criteria(v, acc)
    elif isinstance(o, list):
        for v in o:
            _criteria(v, acc)


def checks(trial_dir: Path) -> tuple[int, int] | None:
    """(passed, total) verifier checks of a trial, None when not reported."""
    p = trial_dir / "verifier" / "reward-details.json"
    if not p.exists():
        return None
    try:
        acc: list = []
        _criteria(json.loads(p.read_text()), acc)
    except (OSError, ValueError):
        return None
    if not acc:
        return None
    return sum(1 for v in acc if v >= 1), len(acc)


_ADVISORS = ("planner", "checker", "mentor")


def _advised(meta: dict) -> tuple:
    """(lead_usd, advisors_usd, adv_calls) for an advised trial, Nones otherwise."""
    if meta.get("variant") != "advised":
        return None, None, None
    cost = meta.get("cost_by_agent") or {}
    counts = meta.get("tool_counts") or {}
    return (cost.get("adv_lead"), sum(cost.get(f"adv_{a}", 0) for a in _ADVISORS),
            {a: counts.get(f"adv_{a}", 0) for a in _ADVISORS})


def trial_row(result: dict, trial_dir: Path | None = None) -> dict:
    ar = result.get("agent_result") or {}
    meta = ar.get("metadata") or {}
    vr = result.get("verifier_result") or {}
    rewards = vr.get("rewards") or {}
    reward = rewards.get("reward", next(iter(rewards.values()), None) if rewards else None)
    exc = result.get("exception_info")
    kw = ((result.get("config") or {}).get("agent") or {}).get("kwargs") or {}
    lead_usd, advisors_usd, adv_calls = _advised(meta)
    return {
        "task": result.get("task_name"),
        "trial": result.get("trial_name"),
        "variant": meta.get("variant") or kw.get("variant"),
        "model": ((result.get("agent_info") or {}).get("model_info") or {}).get("name"),
        "reward": reward,
        "resolved": None if reward is None else bool(reward >= 1),
        "prompt_tok": ar.get("n_input_tokens"),
        "cache_tok": ar.get("n_cache_tokens"),
        "out_tok": ar.get("n_output_tokens"),
        "cost_usd": ar.get("cost_usd"),
        "lead_usd": lead_usd, "advisors_usd": advisors_usd, "adv_calls": adv_calls,
        "advisors": meta.get("advisors"), "leader_model": meta.get("leader_model"),
        "model_calls": meta.get("model_calls"),
        "tool_calls": meta.get("tool_calls"),
        "agents": sorted((meta.get("agents") or {}).keys()),
        "agent_s": _secs(result.get("agent_execution")),
        "trial_s": _secs({"started_at": result.get("started_at"), "finished_at": result.get("finished_at")}),
        "checks": checks(trial_dir) if trial_dir else None,
        "exception": (exc or {}).get("exception_type"),
        "exception_msg": ((exc or {}).get("exception_message") or "")[:200] or None,
    }


def load(job: Path) -> list[dict]:
    rows = []
    for r in sorted(job.glob("*/result.json")):
        rows.append(trial_row(json.loads(r.read_text()), r.parent))
    return rows


def totals(rows: list[dict]) -> dict:
    scored = [r for r in rows if r["resolved"] is not None]
    solved = [r for r in scored if r["resolved"]]
    cost = sum(r["cost_usd"] or 0 for r in scored)
    return {
        "trials": len(rows), "scored": len(scored), "resolved": len(solved),
        "resolve_rate": len(solved) / len(scored) if scored else None,
        "infra_errors": len(rows) - len(scored),
        "cost_usd": cost,
        "cost_per_trial": cost / len(scored) if scored else None,
        "cost_per_resolved": cost / len(solved) if solved else None,
        "prompt_tok": sum(r["prompt_tok"] or 0 for r in scored),
        "out_tok": sum(r["out_tok"] or 0 for r in scored),
        "checks_passed": sum(r["checks"][0] for r in scored if r.get("checks")),
        "checks_total": sum(r["checks"][1] for r in scored if r.get("checks")),
        "lead_usd": sum(r.get("lead_usd") or 0 for r in scored),
        "advisors_usd": sum(r.get("advisors_usd") or 0 for r in scored),
        "adv_calls": {a: sum((r.get("adv_calls") or {}).get(a, 0) for r in scored) for a in _ADVISORS},
        "trials_without_advisor": sum(1 for r in scored if r.get("adv_calls") is not None
                                      and not any(r["adv_calls"].values())),
    }


def _fmt(v, nd=3):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs", nargs="+", type=Path)
    ap.add_argument("--jsonl", type=Path)
    a = ap.parse_args()
    out = []
    for job in a.jobs:
        rows = load(job)
        print(f"\n== {job.name}")
        print(f"{'task':40} {'var':5} {'rew':>4} {'checks':>7} {'prompt':>9} {'cached':>9} {'out':>7} {'calls':>5} {'tools':>5} {'$':>7} {'agent_s':>7} {'adv p/c/m':>9}  exc")
        for r in rows:
            print(f"{(r['task'] or '')[-40:]:40} {r['variant'] or '':5} {_fmt(r['reward'],0):>4} "
                  f"{(str(r['checks'][0]) + '/' + str(r['checks'][1])) if r['checks'] else '-':>7} "
                  f"{_fmt(r['prompt_tok']):>9} {_fmt(r['cache_tok']):>9} {_fmt(r['out_tok']):>7} "
                  f"{_fmt(r['model_calls']):>5} {_fmt(r['tool_calls']):>5} {_fmt(r['cost_usd'],4):>7} "
                  f"{_fmt(r['agent_s'],0):>7} "
                  f"{'/'.join(str(v) for v in r['adv_calls'].values()) if r.get('adv_calls') else '-':>9}  {r['exception'] or ''}")
            out.append({"job": job.name, **r})
        t = totals(rows)
        print("   totals:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()})
    if a.jsonl:
        with a.jsonl.open("a") as f:
            for r in out:
                f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
