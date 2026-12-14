"""Token / cost accounting from an omnis event log (stdlib only).

omnis run with ``-d`` writes ``$OMNIS_HOME/logs/agent_events_<ts>.log`` as
JSONL; every model call (leader AND sub-agents — the events callback is
attached to every agent) produces one ``after_model`` record whose
``payload.response.UsageMetadata`` carries ``promptTokenCount`` (includes the
cached part, OpenAI convention), ``cachedContentTokenCount`` and
``candidatesTokenCount``.

Billing is cache-aware, same rule as squad-bench's ``note_model``: the uncached
remainder pays the input price, cached tokens pay the cache-read price (input
price when none is known), output pays the output price.

This is HARNESS-reported usage. The Harness Leaderboard meters outside the
harness (a proxy in the sandbox); see the README's limits section.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

# Sub-agent tools of the "advised" variant (make_sysconf): calls to these are
# timed from the start of the run.
ADVISOR_TOOLS = ("adv_planner", "adv_checker", "adv_mentor")


def _ts(s) -> float | None:
    """Seconds since the epoch of an RFC 3339 timestamp (Go writes ns; Python
    parses up to µs, so the fraction is cut to 6 digits)."""
    if not isinstance(s, str) or not s:
        return None
    try:
        if "." in s:
            head, frac = s.split(".", 1)
            digits = "".join(c for c in frac if c.isdigit())
            s = head + "." + digits[:6] + frac[len(digits):]
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _um(resp: dict) -> dict:
    return resp.get("UsageMetadata") or resp.get("usageMetadata") or {}


def parse_events(lines) -> dict:
    """Fold after_model records into totals + a per-agent breakdown."""
    per: dict[str, dict] = {}
    tools = 0
    counts: dict[str, int] = {}
    adv: dict[str, list[float]] = {}
    t0 = None
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        ev = rec.get("event")
        ts = _ts(rec.get("timestamp"))
        if t0 is None and ts is not None:
            t0 = ts
        p = rec.get("payload") or {}
        if not isinstance(p, dict):
            continue
        if ev == "before_tool":
            tools += 1
            name = p.get("tool") or "?"
            counts[name] = counts.get(name, 0) + 1
            if name in ADVISOR_TOOLS and ts is not None:
                adv.setdefault(name, []).append(round(ts - t0, 1))
            continue
        if ev != "after_model":
            continue
        resp = p.get("response") or {}
        if resp.get("Partial") or resp.get("partial"):
            continue
        um = _um(resp)
        if not um and isinstance(p.get("usage"), dict):
            u = p["usage"]
            um = {"promptTokenCount": u.get("prompt_tokens", 0),
                  "candidatesTokenCount": u.get("candidates_tokens", 0)}
        if not um:
            continue
        a = per.setdefault(p.get("agent") or "?", {"calls": 0, "prompt": 0, "cached": 0, "output": 0, "created": 0})
        a["calls"] += 1
        a["prompt"] += int(um.get("promptTokenCount") or 0)
        a["cached"] += int(um.get("cachedContentTokenCount") or 0)
        a["output"] += int(um.get("candidatesTokenCount") or 0)
        cm = resp.get("CustomMetadata") or resp.get("customMetadata") or {}
        a["created"] += int(cm.get("cache_creation_tokens") or 0) if isinstance(cm, dict) else 0
    tot = {"calls": 0, "prompt": 0, "cached": 0, "output": 0, "created": 0}
    for a in per.values():
        for k in tot:
            tot[k] += a.get(k, 0)
    return {"total": tot, "agents": per, "tool_calls": tools, "tool_counts": counts, "advisor_calls": adv}


def cost(t: dict, in_price: float, out_price: float, cache_price: float | None,
         create_price: float | None = None) -> float:
    """USD for one tally; prices are $ per million tokens. Tokens written to the
    cache (`created`, part of the uncached prompt) pay create_price instead of
    the input price when one is given."""
    cp = in_price if cache_price is None else cache_price
    cached = min(t["cached"], t["prompt"])
    usd = ((t["prompt"] - cached) * in_price + cached * cp + t["output"] * out_price) / 1e6
    if create_price is not None:
        usd += t.get("created", 0) * (create_price - in_price) / 1e6
    return usd


def agent_prices(sysconf: Path) -> dict:
    """agent -> (in, out, cache) $/M from a sysconf's models.json and agent
    model_refs. An agent without model_ref inherits its squad leader's model;
    an enabled single-model override prices every agent at that model."""
    sysconf = Path(sysconf)
    cat = json.loads((sysconf / "models.json").read_text())
    models = cat.get("models") or {}

    def tup(ref):
        m = models.get(ref) or {}
        return (float(m.get("input_token_price_per_million") or 0),
                float(m.get("output_token_price_per_million") or 0),
                m.get("cached_input_token_price_per_million"),
                m.get("cache_creation_token_price_per_million"))

    refs = {}
    for f in (sysconf / "registry" / "agents").glob("*/agent.json"):
        a = json.loads(f.read_text())
        refs[a.get("name") or f.parent.name] = a.get("model_ref") or ""
    leader_of = {}
    for sq in (json.loads((sysconf / "agents.json").read_text()).get("squads") or []):
        for m in sq.get("members") or []:
            leader_of.setdefault(m, sq.get("leader") or "")
    out = {}
    judge_ref = cat.get("stop_judge_model_ref") or ""
    if judge_ref in models:  # the stop judge is no agent: its own entry, never the override
        out["stop_judge"] = tup(judge_ref)
    for name, ref in refs.items():
        if cat.get("override_model_enabled") and cat.get("override_model_ref"):
            ref = cat["override_model_ref"]
        elif not ref:
            ref = refs.get(leader_of.get(name, ""), "")
        out[name] = tup(ref)
    return out


def cost_split(agents: dict, prices: dict, default: tuple) -> dict[str, float]:
    """USD per agent, each at its own model's price (default for unknown)."""
    return {a: cost(t, *prices.get(a, default)) for a, t in agents.items()}


def cost_by_agent(agents: dict, prices: dict, default: tuple) -> float:
    """Sum of each agent's tally at its own model's price (default for unknown)."""
    return sum(cost(t, *prices.get(a, default)) for a, t in agents.items())


def parse_dir(home: Path) -> dict:
    logs = sorted((home / "logs").glob("agent_events_*.log")) if home.exists() else []
    lines: list[str] = []
    for f in logs:
        lines.extend(f.read_text(errors="replace").splitlines())
    out = parse_events(lines)
    out["event_logs"] = [str(f) for f in logs]
    return out
