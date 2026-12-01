#!/usr/bin/env python3
"""Latency probe: the same request sent to the same model on two rails,
repeated on a schedule. Two pair sets (--set):

  gateway  direct provider API vs the ChapsVision LLM gateway (Scaleway,
           Anthropic, Azure OpenAI, Google Gemini on the direct rail)
  ovh      Scaleway vs OVH AI Endpoints, both direct, for the models both host

Answers two questions:
  * does latency depend on the time of day (per model)?
  * does one rail add latency (same model, same minute)?

Each round sends, for every model pair, one SHORT request (max_tokens 16) and
one LONG request (max_tokens 400, prompt that cannot finish early) on each rail,
in a random interleaved order, sequentially (never in parallel, so the probe
does not load the backend itself). Every prompt starts with a unique nonce:
it defeats the gateway response cache and the providers' prompt caches.

Streaming is used, so each record has the time to first token (ttft) and the
total time. Stdlib only.

  python3 latency_probe.py --rounds 48 --interval 1800 --out ../reports/latency-24h.jsonl
  python3 latency_probe.py --summary ../reports/latency-24h.jsonl
  python3 latency_probe.py --set ovh --rounds 48 --out ../reports/latency-ovh.jsonl
  python3 latency_probe.py --set ovh --summary ../reports/latency-ovh.jsonl

Credentials come from the environment (source the repo-root .env):
OPENAI_BASE_URL / OPENAI_API_KEY (gateway), and for the direct rails
SCALEWAY_API_BASE_URL / SCALEWAY_API_KEY, ANTHROPIC_API_KEY,
AZURE_OPENAI_API_KEY, GEMINI_API_KEY; for --set ovh, SCALEWAY_* and
OVH_AI_ENDPOINTS_ACCESS_TOKEN or OVH_KEY (OVH_AI_ENDPOINTS_BASE_URL optional).
"""
import argparse
import datetime as dt
import json
import os
import random
import statistics as st
import sys
import time
import urllib.error
import urllib.request
import uuid

# Each pair: (label, [(rail name, endpoint, model id), (rail name, endpoint, model id)]).
# The summary reports the second rail minus the first.
# Direct endpoints: scaleway / anthropic / azure / gemini / ovh (see endpoints()).
PAIR_SETS = {
    "gateway": [
        ("simple (gemma-4-26b)", [("direct", "scaleway", "gemma-4-26b-a4b-it"), ("gateway", "gateway", "Simple")]),
        ("balanced (qwen3.6-35b)", [("direct", "scaleway", "qwen3.6-35b-a3b"), ("gateway", "gateway", "Balanced")]),
        ("high (qwen3.5-397b)", [("direct", "scaleway", "qwen3.5-397b-a17b"), ("gateway", "gateway", "High")]),
        ("deepseek-v4.1-flash", [("direct", "scaleway", "deepseek-v4.1-flash-1017"),
                                 ("gateway", "gateway", "deepseek-v4.1-flash-scaleway")]),
        ("premium (sonnet-5.5)", [("direct", "anthropic", "claude-sonnet-5-5"), ("gateway", "gateway", "Premium")]),
        ("gpt-5.6-luna", [("direct", "azure", "gpt-5.6-luna"), ("gateway", "gateway", "gpt-5.6-luna")]),
        ("gemini-2.5-flash", [("direct", "gemini", "gemini-2.5-flash"), ("gateway", "gateway", "gemini-2.5-flash")]),
    ],
    # Models hosted by both Scaleway and OVH AI Endpoints (catalogues checked 2026-11-30).
    "ovh": [
        ("gemma-4-26b", [("scaleway", "scaleway", "gemma-4-26b-a4b-it"), ("ovh", "ovh", "gemma-4-26b-a4b")]),
        ("qwen3.6-35b", [("scaleway", "scaleway", "qwen3.6-35b-a3b"), ("ovh", "ovh", "qwen3.6-35b-a3b")]),
        ("qwen3.5-397b", [("scaleway", "scaleway", "qwen3.5-397b-a17b"), ("ovh", "ovh", "Qwen3.5-397B-A17B")]),
        ("deepseek-v4.1-flash", [("scaleway", "scaleway", "deepseek-v4.1-flash-1017"),
                                 ("ovh", "ovh", "DeepSeek-V4.1-Flash-1017")]),
        ("qwen3.8-27b", [("scaleway", "scaleway", "qwen3.8-27b"), ("ovh", "ovh", "Qwen3.8-27B")]),
        ("gpt-oss-120b", [("scaleway", "scaleway", "gpt-oss-120b"), ("ovh", "ovh", "gpt-oss-120b")]),
        ("llama-3.3-70b", [("scaleway", "scaleway", "llama-3.3-70b-instruct"),
                           ("ovh", "ovh", "Meta-Llama-3_3-70B-Instruct")]),
        ("mistral-small-3.2", [("scaleway", "scaleway", "mistral-small-3.2-24b-instruct-2506"),
                               ("ovh", "ovh", "Mistral-Small-3.2-24B-Instruct-2506")]),
    ],
}
PAIRS = PAIR_SETS["gateway"]

SHORT = ("Reply with the single word OK.", 16)
LONG = ("Write a detailed, numbered list of 40 practical tips for maintaining a "
        "home vegetable garden through the four seasons. Do not stop early.", 400)

TIMEOUT = 300

# Agent-shaped requests: a real omnis `coder` context (~19k input tokens, 30
# tools declared, 12 turns of Bash history; see make_agent_fixture.py), up to
# 1500 output tokens. "agent_cold" puts the nonce at the very start of the
# system prompt, so no prefix cache can hit; "agent_warm" keeps the whole
# prefix identical between calls and puts the nonce at the end of the last tool
# output, as in an ongoing agent conversation (the provider's prompt cache can
# serve the prefix; the gateway response cache still cannot).
AGENT_MAX_TOKENS = 1500
FIXTURE = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_fixture.json")))
# Anthropic only caches behind explicit breakpoints; omnis marks the system
# prompt and the last message (prompt_cache), so the probe does the same for
# the Sonnet pair on both rails.
CACHE_CONTROL = {"premium (sonnet-5.5)"}

# Extra body fields per pair, sent identically on both rails. Gemini 2.5 Flash
# thinks by default and the direct API counts the thoughts in max_tokens, so
# the 16-token request came back empty direct but not via the gateway: thinking
# is switched off on both rails to compare the same work.
EXTRA = {"gemini-2.5-flash": {"reasoning_effort": "none"}}
AZURE_BASE = "https://chapsvision-llm-gateway.cognitiveservices.azure.com/openai/v1"
OVH_BASE = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1"


def endpoints():
    """name -> (protocol, base url, auth headers), for the rails whose
    credentials are set (a pair set only needs its own)."""
    e = os.environ
    eps = {}
    if e.get("OPENAI_API_KEY") and e.get("OPENAI_BASE_URL"):
        eps["gateway"] = ("openai", e["OPENAI_BASE_URL"].rstrip("/"),
                          {"Authorization": "Bearer " + e["OPENAI_API_KEY"]})
    if e.get("SCALEWAY_API_KEY") and e.get("SCALEWAY_API_BASE_URL"):
        eps["scaleway"] = ("openai", e["SCALEWAY_API_BASE_URL"].rstrip("/"),
                           {"Authorization": "Bearer " + e["SCALEWAY_API_KEY"]})
    if e.get("AZURE_OPENAI_API_KEY"):
        eps["azure"] = ("azure", AZURE_BASE, {"api-key": e["AZURE_OPENAI_API_KEY"]})
    if e.get("GEMINI_API_KEY"):
        eps["gemini"] = ("openai", "https://generativelanguage.googleapis.com/v1beta/openai",
                         {"Authorization": "Bearer " + e["GEMINI_API_KEY"]})
    if e.get("ANTHROPIC_API_KEY"):
        eps["anthropic"] = ("anthropic", "https://api.anthropic.com/v1",
                            {"x-api-key": e["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"})
    ovh_key = e.get("OVH_AI_ENDPOINTS_ACCESS_TOKEN") or e.get("OVH_KEY")
    if ovh_key:
        eps["ovh"] = ("openai", e.get("OVH_AI_ENDPOINTS_BASE_URL", OVH_BASE).rstrip("/"),
                      {"Authorization": "Bearer " + ovh_key})
    return eps


def agent_messages(proto, nonce, warm, cache_control):
    """Render the fixture for one protocol: (system, messages, tools)."""
    system = FIXTURE["system"] if warm else f"[{nonce}] " + FIXTURE["system"]
    turns = FIXTURE["turns"]
    last_tool = max(i for i, t in enumerate(turns) if t["role"] == "tool")
    msgs = []
    for i, t in enumerate(turns):
        out = t.get("output", "")
        if warm and i == last_tool:
            out += f"\n[run {nonce}]"
        if proto == "anthropic":
            if t["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": t["id"], "content": out}
                if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list):
                    msgs[-1]["content"].append(block)
                else:
                    msgs.append({"role": "user", "content": [block]})
            elif t["role"] == "assistant":
                content = ([{"type": "text", "text": t["text"]}] if t["text"] else [])
                content += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                            for c in t["calls"]]
                msgs.append({"role": "assistant", "content": content})
            else:
                msgs.append({"role": "user", "content": [{"type": "text", "text": t["text"]}]})
        else:
            if t["role"] == "tool":
                msgs.append({"role": "tool", "tool_call_id": t["id"], "content": out})
            elif t["role"] == "assistant":
                m = {"role": "assistant", "content": t["text"] or None}
                if t["calls"]:
                    m["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                        "name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                        for c in t["calls"]]
                msgs.append(m)
            else:
                msgs.append({"role": "user", "content": t["text"]})
    if proto == "anthropic":
        sys_ = [{"type": "text", "text": system}]
        tools = [{"name": x["name"], "description": x["description"], "input_schema": x["parameters"]}
                 for x in FIXTURE["tools"]]
        if cache_control:
            sys_[0]["cache_control"] = {"type": "ephemeral"}
            msgs[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
        return sys_, msgs, tools
    sys_part = {"type": "text", "text": system}
    if cache_control:
        sys_part["cache_control"] = {"type": "ephemeral"}
        last = msgs[-1]
        last["content"] = [{"type": "text", "text": last["content"], "cache_control": {"type": "ephemeral"}}]
    msgs.insert(0, {"role": "system", "content": [sys_part] if cache_control else system})
    tools = [{"type": "function", "function": x} for x in FIXTURE["tools"]]
    return None, msgs, tools


def build_agent(proto, base, headers, model, nonce, warm, cache_control, extra=None):
    system, msgs, tools = agent_messages(proto, nonce, warm, cache_control)
    if proto == "anthropic":
        body = {"model": model, "system": system, "messages": msgs, "tools": tools,
                "max_tokens": AGENT_MAX_TOKENS, "stream": True}
        url = base + "/messages"
    else:
        body = {"model": model, "messages": msgs, "tools": tools, "stream": True,
                "stream_options": {"include_usage": True}}
        body["max_completion_tokens" if proto == "azure" else "max_tokens"] = AGENT_MAX_TOKENS
        url = base + "/chat/completions"
    body.update(extra or {})
    h = {"Content-Type": "application/json", **headers}
    return urllib.request.Request(url, data=json.dumps(body).encode(), headers=h)


def build(proto, base, headers, model, text, max_tokens, extra=None):
    msgs = [{"role": "user", "content": text}]
    if proto == "anthropic":
        body = {"model": model, "messages": msgs, "max_tokens": max_tokens, "stream": True}
        url = base + "/messages"
    else:
        body = {"model": model, "messages": msgs, "stream": True,
                "stream_options": {"include_usage": True}}
        # Azure's GPT-5 family takes max_completion_tokens only.
        body["max_completion_tokens" if proto == "azure" else "max_tokens"] = max_tokens
        url = base + "/chat/completions"
    body.update(extra or {})
    h = {"Content-Type": "application/json", **headers}
    return urllib.request.Request(url, data=json.dumps(body).encode(), headers=h)


def call(endpoint, model, prompt, max_tokens, extra=None, agent=None, cache_control=False):
    """agent: None for a plain prompt, else "cold" or "warm"."""
    proto, base, headers = endpoint
    nonce = uuid.uuid4().hex
    if agent:
        req = build_agent(proto, base, headers, model, nonce, agent == "warm", cache_control, extra)
    else:
        req = build(proto, base, headers, model, f"[{nonce}] {prompt}", max_tokens, extra)
    t0 = time.monotonic()
    ttft = None
    chunks = 0
    out_tok = in_tok = cached_tok = None
    tool_calls = 0
    reasoning = 0
    max_gap = 0.0
    last = t0

    def token():
        nonlocal ttft, chunks, max_gap, last
        now = time.monotonic()
        if ttft is None:
            ttft = now - t0
        max_gap = max(max_gap, now - last)
        last = now
        chunks += 1

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            server_ms = r.headers.get("x-envoy-upstream-service-time")
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    d = json.loads(data)
                except ValueError:
                    continue
                if proto == "anthropic":
                    t = d.get("type")
                    if t == "message_start":
                        u = d["message"].get("usage") or {}
                        in_tok = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) \
                            + (u.get("cache_creation_input_tokens") or 0)
                        cached_tok = u.get("cache_read_input_tokens")
                    elif t == "content_block_start" and (d.get("content_block") or {}).get("type") == "tool_use":
                        tool_calls += 1
                        token()
                    elif t == "content_block_delta":
                        token()
                    elif t == "message_delta":
                        out_tok = (d.get("usage") or {}).get("output_tokens", out_tok)
                    continue
                if d.get("usage"):
                    out_tok = d["usage"].get("completion_tokens")
                    in_tok = d["usage"].get("prompt_tokens")
                    cached_tok = (d["usage"].get("prompt_tokens_details") or {}).get("cached_tokens",
                                  d["usage"].get("cache_read_input_tokens"))
                for ch in d.get("choices") or []:
                    delta = ch.get("delta") or {}
                    for tc in delta.get("tool_calls") or []:
                        if (tc.get("function") or {}).get("name"):
                            tool_calls += 1
                    if delta.get("reasoning_content") or delta.get("reasoning"):
                        reasoning += 1
                    if (delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning")
                            or delta.get("tool_calls")):
                        token()
        total = time.monotonic() - t0
        if chunks == 0:  # the stream ended with no content: a failure, not a fast answer
            return {"ok": False, "total_s": total, "error": "empty stream (no content chunk)"}
        return {"ok": True, "ttft_s": ttft, "total_s": total, "max_gap_s": max_gap,
                "chunks": chunks, "out_tok": out_tok, "in_tok": in_tok, "cached_tok": cached_tok,
                "tool_calls": tool_calls, "reasoning_chunks": reasoning, "server_ms": server_ms}
    except urllib.error.HTTPError as e:
        return {"ok": False, "total_s": time.monotonic() - t0,
                "error": f"HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}"}
    except Exception as e:  # timeout, reset, ...
        return {"ok": False, "total_s": time.monotonic() - t0, "error": repr(e)[:300]}


def one_round(rnd, out):
    eps = endpoints()
    jobs = []
    for label, rails in PAIRS:
        for kind, (prompt, mt) in (("short", SHORT), ("long", LONG),
                                   ("agent_cold", (None, None)), ("agent_warm", (None, None))):
            for rail, ep, model in rails:
                jobs.append((label, rail, ep, model, kind, prompt, mt))
    random.shuffle(jobs)
    for label, rail, ep, model, kind, prompt, mt in jobs:
        started = dt.datetime.now().astimezone()
        agent = kind.split("_")[1] if kind.startswith("agent") else None
        res = call(eps[ep], model, prompt, mt, EXTRA.get(label), agent, label in CACHE_CONTROL)
        rec = {"round": rnd, "at": started.isoformat(timespec="seconds"), "pair": label,
               "rail": rail, "provider": ep, "model": model, "kind": kind, **res}
        out.write(json.dumps(rec) + "\n")
        out.flush()


def run(args):
    missing = sorted({ep for _, rails in PAIRS for _, ep, _ in rails} - set(endpoints()))
    if missing:
        sys.exit("missing credentials for: " + ", ".join(missing))
    with open(args.out, "a") as out:
        for rnd in range(args.start_round, args.rounds + 1):
            t0 = time.monotonic()
            print(f"{dt.datetime.now():%H:%M:%S} round {rnd}/{args.rounds}", flush=True)
            one_round(rnd, out)
            if rnd < args.rounds:
                time.sleep(max(0, args.interval - (time.monotonic() - t0)))


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * p))]


def summary(path):
    recs = [json.loads(l) for l in open(path)]
    for r in recs:  # rows written before empty streams were counted as failures
        if r["ok"] and not r.get("chunks"):
            r["ok"], r["error"] = False, "empty stream (no content chunk)"
    ok = [r for r in recs if r["ok"]]
    print(f"{len(recs)} requests, {len(recs) - len(ok)} failed, "
          f"{recs[0]['at']} .. {recs[-1]['at']}\n")
    print("== Per model / rail / kind (total seconds) ==")
    keys = sorted({(r["pair"], r["kind"], r["rail"]) for r in ok})
    for pair, kind, rail in keys:
        v = [r["total_s"] for r in ok if (r["pair"], r["kind"], r["rail"]) == (pair, kind, rail)]
        t = [r["ttft_s"] for r in ok if (r["pair"], r["kind"], r["rail"]) == (pair, kind, rail) and r["ttft_s"]]
        print(f"{pair:24} {kind:5} {rail:7} n={len(v):3} med={st.median(v):6.2f} "
              f"mean={st.mean(v):6.2f} p90={pct(v, .9):6.2f} max={max(v):6.2f}  "
              f"ttft med={st.median(t) if t else float('nan'):5.2f}")
    first, second = PAIRS[0][1][0][0], PAIRS[0][1][1][0]
    print(f"\n== {second} minus {first}, paired by round (median of differences, seconds) ==")
    for pair, rails in PAIRS:
        first, second = rails[0][0], rails[1][0]
        for kind in ("short", "long", "agent_cold", "agent_warm"):
            diffs = []
            for rnd in sorted({r["round"] for r in ok}):
                g = [r["total_s"] for r in ok if r["round"] == rnd and r["pair"] == pair and r["kind"] == kind and r["rail"] == second]
                d = [r["total_s"] for r in ok if r["round"] == rnd and r["pair"] == pair and r["kind"] == kind and r["rail"] == first]
                if g and d:
                    diffs.append(g[0] - d[0])
            if diffs:
                print(f"{pair:24} {kind:5} n={len(diffs):3} median diff={st.median(diffs):+6.2f}s "
                      f"{second} slower in {sum(x > 0 for x in diffs)}/{len(diffs)} rounds")
    hours = sorted({r["at"][11:13] for r in ok})
    for kind, field in (("long", "total_s"), ("agent_cold", "ttft_s"), ("agent_cold", "total_s")):
        for rail in sorted({r["rail"] for r in ok}):
            print(f"\n== {kind} {field} by hour, rail {rail} (median s) ==")
            print(f"{'':24} " + " ".join(f"{h:>5}" for h in hours))
            for pair, *_ in PAIRS:
                row = []
                for h in hours:
                    v = [r[field] for r in ok if r["pair"] == pair and r["kind"] == kind and r["rail"] == rail
                         and r["at"][11:13] == h and r.get(field) is not None]
                    row.append(f"{st.median(v):5.1f}" if v else "    -")
                print(f"{pair:24} " + " ".join(row))
        print(f"\n== {kind} {field} by hour (median s, both rails) ==")
        print(f"{'':24} " + " ".join(f"{h:>5}" for h in hours))
        for pair, *_ in PAIRS:
            row = []
            for h in hours:
                v = [r[field] for r in ok if r["pair"] == pair and r["kind"] == kind
                     and r["at"][11:13] == h and r.get(field) is not None]
                row.append(f"{st.median(v):5.1f}" if v else "    -")
            print(f"{pair:24} " + " ".join(row))
    print("\n== Prompt cache on agent_warm (median cached/input tokens) ==")
    for pair, rails in PAIRS:
        for rail in [r[0] for r in rails]:
            v = [(r.get("cached_tok") or 0) / r["in_tok"] for r in ok if r["pair"] == pair
                 and r["kind"] == "agent_warm" and r["rail"] == rail and r.get("in_tok")]
            if v:
                print(f"{pair:24} {rail:7} n={len(v):3} cached={st.median(v):5.0%}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=48)
    ap.add_argument("--interval", type=int, default=1800, help="seconds between round starts")
    ap.add_argument("--start-round", type=int, default=1, help="resume numbering (append to --out)")
    ap.add_argument("--out", default="latency.jsonl")
    ap.add_argument("--summary", metavar="JSONL")
    ap.add_argument("--set", default="gateway", choices=sorted(PAIR_SETS), help="pair set")
    a = ap.parse_args()
    global PAIRS
    PAIRS = PAIR_SETS[a.set]
    if a.summary:
        summary(a.summary)
    else:
        run(a)


if __name__ == "__main__":
    sys.exit(main())
