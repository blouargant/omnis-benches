#!/usr/bin/env python3
"""Turn one real omnis model request (a `before_model` line of a `-d` event log)
into a provider-neutral fixture the latency probe can replay on any API.

The shipped fixture comes from the Coding squad's `coder` on the Terminal-Bench
`portfolio-optimization` task (Harbor job shape-tb-coding-C-1, 2026-11-07):
the system instruction, the 30 tool declarations and 12 turns of history with
Bash calls and their outputs — about 19k input tokens, the median input of a
Sonnet call in those runs.

  python3 make_agent_fixture.py <agent_events.log> [min_chars] [max_chars] > agent_fixture.json
"""
import json
import sys


def pick(path, lo, hi):
    best = None
    for line in open(path, errors="replace"):
        if not line.startswith('{"event":"before_model"'):
            continue
        rq = json.loads(line)["payload"]["request"]
        n = len(json.dumps(rq))
        if lo < n < hi and (best is None or n > best[0]):
            best = (n, rq)
    if not best:
        sys.exit("no request in range")
    return best[1]


def json_schema(x):
    """genai Schema (upper-case types, as omnis' sub-agent tools declare it)
    -> plain JSON Schema, which Anthropic and Azure require."""
    if isinstance(x, dict):
        return {k: (v.lower() if k == "type" and isinstance(v, str) else json_schema(v))
                for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [json_schema(v) for v in x]
    return x


def convert(rq):
    cfg = rq["Config"]
    system = "".join(p.get("text", "") for p in cfg["systemInstruction"]["parts"])
    tools = []
    for t in cfg.get("tools") or []:
        for d in t.get("functionDeclarations") or []:
            tools.append({"name": d["name"], "description": d.get("description", ""),
                          "parameters": json_schema(d.get("parametersJsonSchema") or d.get("parameters")
                                                    or {"type": "object", "properties": {}})})
    turns = []
    for c in rq["Contents"]:
        for p in c["parts"]:
            if "functionResponse" in p:
                fr = p["functionResponse"]
                turns.append({"role": "tool", "id": fr["id"], "name": fr["name"],
                              "output": json.dumps(fr["response"], ensure_ascii=False)})
                continue
            role = "user" if c["role"] == "user" else "assistant"
            if not turns or turns[-1]["role"] != role:
                turns.append({"role": role, "text": "", "calls": []})
            cur = turns[-1]
            if "text" in p:
                cur["text"] += p["text"]
            if "functionCall" in p:
                fc = p["functionCall"]
                cur["calls"].append({"id": fc["id"], "name": fc["name"], "args": fc.get("args") or {}})
    return {"source": "omnis coder request, Harbor shape-tb-coding-C-1 portfolio-optimization, 2026-11-07",
            "system": system, "tools": tools, "turns": turns}


if __name__ == "__main__":
    lo = int(sys.argv[2]) if len(sys.argv) > 2 else 60000
    hi = int(sys.argv[3]) if len(sys.argv) > 3 else 90000
    json.dump(convert(pick(sys.argv[1], lo, hi)), sys.stdout, ensure_ascii=False, indent=1)
