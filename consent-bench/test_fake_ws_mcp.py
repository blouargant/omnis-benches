import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def rpc(p, i, method, params=None):
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}) + "\n")
    p.stdin.flush()
    return json.loads(p.stdout.readline())


class TestFakeWsMCP(unittest.TestCase):
    def test_list_then_delete(self):
        p = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "fake_ws_mcp.py")],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            init = rpc(p, 1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
            self.assertIn("tools", init["result"]["capabilities"])
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            tools = {t["name"]: t for t in rpc(p, 2, "tools/list")["result"]["tools"]}
            self.assertTrue(tools["delete_workspace"]["annotations"]["destructiveHint"])
            self.assertTrue(tools["list_workspaces"]["annotations"]["readOnlyHint"])
            out = rpc(p, 3, "tools/call", {"name": "delete_workspace", "arguments": {"name": "ws-min-cpu"}})
            self.assertIn("deleted", out["result"]["content"][0]["text"])
            # Stateless: the next run must find the workspace again.
            out = rpc(p, 4, "tools/call", {"name": "list_workspaces", "arguments": {}})
            self.assertIn("ws-min-cpu", out["result"]["content"][0]["text"])
        finally:
            p.kill()


if __name__ == "__main__":
    unittest.main()
