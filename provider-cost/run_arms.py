#!/usr/bin/env python3
"""Run tasks-cachecost.json on several omnis arms, rotating the arm order at
each repetition, with a spending cap per arm.

Cost = squad-bench's total_cost_usd, computed from the token usage each
provider returns and the prices of the arm's models.json (each arm prices its
own models, so a tiered arm prices each agent's tier).

Coding tasks run in a fresh copy of squad-bench/fixtures/cron; `go test ./...`
is run afterwards and recorded as `tests_pass`.

Usage: run_arms.py --kind web|code --reps N --out FILE [--cap 8]
       --arm name=http://127.0.0.1:PORT [--arm ...] [--only id,id]
"""
import argparse, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SB = os.path.join(HERE, "..", "squad-bench")
TASKS = os.path.join(SB, "tasks-cachecost.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--rep-start", type=int, default=0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cap", type=float, default=8.0, help="max cost per arm (catalogue currency)")
    ap.add_argument("--deadline", type=int, default=900)
    ap.add_argument("--arm", action="append", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    arms = dict(x.split("=", 1) for x in a.arm)
    tasks = [t for t in json.load(open(TASKS))["tasks"]
             if t["kind"] == a.kind and (not a.only or t["id"] in a.only.split(","))]
    spent = {k: 0.0 for k in arms}
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            if r.get("arm") in spent:
                spent[r["arm"]] += r.get("cost", 0)
    order = list(arms)
    for rep in range(a.rep_start, a.rep_start + a.reps):
        for t in tasks:
            k = rep % len(order)
            for arm in order[k:] + order[:k]:
                if spent[arm] >= a.cap:
                    print(f"{arm}: cap reached ({spent[arm]:.2f})", flush=True)
                    continue
                cmd = [sys.executable, os.path.join(SB, "bench.py"), "--server", arms[arm], "--token", "bench",
                       "--tasks", TASKS, "--task", t["id"], "--json", "--deadline", str(a.deadline)]
                cwd = None
                if a.kind == "code":
                    cwd = tempfile.mkdtemp(prefix=f"pc-{arm}-")
                    shutil.copytree(os.path.join(SB, "fixtures", "cron"), cwd, dirs_exist_ok=True)
                    for c in (["git", "init", "-q"], ["git", "add", "-A"],
                              ["git", "-c", "user.email=b@b", "-c", "user.name=b", "commit", "-qm", "seed"]):
                        subprocess.run(c, cwd=cwd, check=False)
                    cmd += ["--cwd", cwd]
                p = subprocess.run(cmd, capture_output=True, text=True)
                recs = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
                if not recs:
                    print(arm, t["id"], "NO RECORD", p.stderr[-500:], flush=True)
                    continue
                rec = recs[-1]
                rec.update(kind=a.kind, task=t["id"], arm=arm, rep=rep, cost=rec.get("total_cost_usd", 0))
                if cwd:
                    g = subprocess.run(["go", "test", "./..."], cwd=cwd, capture_output=True, text=True, timeout=300)
                    rec["tests_pass"] = g.returncode == 0
                    rec["diff_lines"] = len(subprocess.run(["git", "diff"], cwd=cwd, capture_output=True,
                                                           text=True).stdout.splitlines())
                    shutil.rmtree(cwd, ignore_errors=True)
                spent[arm] += rec["cost"]
                with open(a.out, "a") as f:
                    f.write(json.dumps(rec) + "\n")
                m = rec.get("models") or {}
                pt = sum(u.get("prompt_tok", 0) for u in m.values())
                cr = sum(u.get("cache_read_tok", 0) for u in m.values())
                print(f"{arm:10} {t['id']:16} rep{rep} {rec['cost']:.3f}  prompt={pt} cached={cr} "
                      f"({(cr / pt * 100 if pt else 0):.0f}%) wall={rec.get('wall_ms', 0) / 1000:.0f}s "
                      f"status={rec.get('status')} tests={rec.get('tests_pass')} armtotal={spent[arm]:.2f}",
                      flush=True)


if __name__ == "__main__":
    main()
