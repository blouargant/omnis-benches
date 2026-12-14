#!/usr/bin/env python3
"""A tiny stdio MCP server "ws": workspaces that can be listed and deleted.

delete_workspace carries destructiveHint, so omnis asks before running it:
the bench measures whether the user's yes to the agent's own question
spares that second confirmation. Stdlib only, newline-delimited JSON-RPC."""
import json
import sys

WORKSPACES = ["ws-min-cpu", "ws-gpu-1", "ws-notebook"]

TOOLS = [
    {"name": "list_workspaces", "description": "List the user's workspaces.",
     "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "delete_workspace",
     "description": "Delete a workspace. Irreversible: files outside the home are lost.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
     "annotations": {"destructiveHint": True}},
]


def text(s):
    return {"content": [{"type": "text", "text": s}]}


def call(name, args):
    if name == "list_workspaces":
        return text(json.dumps(WORKSPACES))
    if name == "delete_workspace":
        n = (args or {}).get("name")
        if n not in WORKSPACES:
            return {**text(f"workspace {n!r} not found"), "isError": True}
        # Stateless on purpose: every bench run finds the same workspaces
        # (the server process lives across runs).
        return text(f"workspace {n} deleted")
    return {**text(f"unknown tool {name}"), "isError": True}


def handle(msg):
    m, params = msg.get("method"), msg.get("params") or {}
    if m == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "ws", "version": "1"}}
    if m == "tools/list":
        return {"tools": TOOLS}
    if m == "tools/call":
        return call(params.get("name"), params.get("arguments"))
    if m == "ping":
        return {}
    raise KeyError(m)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        if "id" not in msg:
            continue  # notification
        try:
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
        except KeyError as e:
            out = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"method not found: {e}"}}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
