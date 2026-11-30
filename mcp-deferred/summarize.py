#!/usr/bin/env python3
"""Summarise squad-bench records of tasks-mcp-deferred.json: summarize.py a.jsonl [b.jsonl ...]"""
import json, sys, os
for p in sys.argv[1:]:
    print(f"## {os.path.basename(p)}")
    for i, l in enumerate(open(p), 1):
        m = json.loads(l)
        lt = m.get("leader_tools", {})
        toks = sum(x["prompt_tok"] for x in m["models"].values())
        out = sum(x["out_tok"] for x in m["models"].values())
        print(f"{i} status={m['status']} wall={m['wall_ms']/1000:.0f}s prompt={toks} out={out} cost=${m['total_cost_usd']:.4f} "
              f"tool_search={lt.get('tool_search',0)} audit_called={lt.get('get_repository_audit_code',0)} correct={m['correct']} tools={lt}")
