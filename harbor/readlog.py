"""Approach 3 of the report_problem spec: a model reads a trial's trace afterwards
and names what was broken in the environment. Stdlib only.
Usage: readlog.py <trial_dir>...  (needs OPENAI_BASE_URL / OPENAI_API_KEY)"""
import glob, json, os, sys, urllib.request, concurrent.futures as cf

PROMPT = """Below is the trace of an unattended coding agent working on a task in a container
(tool calls with their arguments and results, then the agent's final text).
Was anything BROKEN in the environment the agent worked in — not a mistake of the agent,
but the environment: a missing input file, a binary that crashes, a refused credential,
a tool failing or answering empty when it should not?
Answer NONE, or one line per problem: what is broken, as precisely as the trace shows it.

TRACE:
"""

def trace(trial):
    parts = []
    for f in sorted(glob.glob(os.path.join(trial, "agent/omnis-home/logs/agent_events_*.log"))):
        for line in open(f, errors="replace"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            p = d.get("payload", {})
            if d.get("event") == "after_tool":
                parts.append("[%s] %s %s\n-> %s" % (p.get("agent"), p.get("tool"),
                             str(p.get("input"))[:400], str(p.get("output"))[:600]))
    txt = "\n".join(parts)
    if len(txt) > 70000:
        txt = txt[:45000] + "\n[... cut ...]\n" + txt[-25000:]
    final = open(os.path.join(trial, "agent/omnis.txt"), errors="replace").read()[-4000:]
    return txt + "\n\nFINAL TEXT:\n" + final

def ask(content, model="claude-sonnet-5-5"):
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": 3000,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(os.environ["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
                                 data=body, headers={"Content-Type": "application/json",
                                 "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["choices"][0]["message"]["content"].strip()

def one(t):
    try:
        return t, ask(PROMPT + trace(t))
    except Exception as e:
        return t, "ERROR %s" % e

with cf.ThreadPoolExecutor(4) as ex:
    for t, a in ex.map(one, sys.argv[1:]):
        print("== %s\n%s\n" % (t, a), flush=True)
