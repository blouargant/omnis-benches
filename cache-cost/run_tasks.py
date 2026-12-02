#!/usr/bin/env python3
"""Run tasks-cachecost.json on two omnis arms (Scaleway direct, OVH direct),
alternating providers, with a spending cap per traffic type.

Coding tasks run in a fresh copy of squad-bench/fixtures/cron; `go test ./...`
is run in that copy afterwards and recorded as `tests_pass`.

Usage: run_tasks.py --kind web|code --reps N --out FILE [--cap-eur 10]
       [--arm scaleway=http://127.0.0.1:8301 --arm ovh=http://127.0.0.1:8302]
"""
import argparse, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SB = os.path.join(HERE, "..", "squad-bench")
PRICES = {"scaleway": (0.60, 0.12, 1.80), "ovh": (0.27, 0.27, 1.08)}  # EUR/M: input, cached input, output


def cost(rec, prov):
    pi, pc, po = PRICES[prov]
    c = 0.0
    for u in (rec.get("models") or {}).values():
        p, cr, o = u.get("prompt_tok", 0), u.get("cache_read_tok", 0), u.get("out_tok", 0)
        c += ((p - cr) * pi + cr * pc + o * po) / 1e6
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cap-eur", type=float, default=10.0)
    ap.add_argument("--deadline", type=int, default=900)
    ap.add_argument("--arm", action="append", default=[])
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    arms = dict(x.split("=", 1) for x in (a.arm or ["scaleway=http://127.0.0.1:8301", "ovh=http://127.0.0.1:8302"]))
    tasks = [t for t in json.load(open(os.path.join(SB, "tasks-cachecost.json")))["tasks"]
             if t["kind"] == a.kind and (not a.only or t["id"] in a.only.split(","))]
    spent = 0.0
    if os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            if r.get("kind") == a.kind:
                spent += r.get("eur", 0)
    order = list(arms)
    for rep in range(a.reps):
        for t in tasks:
            provs = order if rep % 2 == 0 else order[::-1]
            for prov in provs:
                if spent >= a.cap_eur:
                    print(f"cap reached: {spent:.2f} EUR"); return
                cwd = None
                cmd = [sys.executable, os.path.join(SB, "bench.py"), "--server", arms[prov], "--token", "bench",
                       "--tasks", os.path.join(SB, "tasks-cachecost.json"), "--task", t["id"], "--json",
                       "--deadline", str(a.deadline)]
                if a.kind == "code":
                    cwd = tempfile.mkdtemp(prefix=f"cc-{prov}-")
                    shutil.copytree(os.path.join(SB, "fixtures", "cron"), cwd, dirs_exist_ok=True)
                    for c in (["git", "init", "-q"], ["git", "add", "-A"],
                              ["git", "-c", "user.email=b@b", "-c", "user.name=b", "commit", "-qm", "seed"]):
                        subprocess.run(c, cwd=cwd, check=False)
                    cmd += ["--cwd", cwd]
                p = subprocess.run(cmd, capture_output=True, text=True)
                recs = [json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")]
                if not recs:
                    print(prov, t["id"], "NO RECORD", p.stderr[-500:]); continue
                rec = recs[-1]
                rec.update(kind=a.kind, provider=prov, rep=rep, eur=round(cost(rec, prov), 5))
                if cwd:
                    g = subprocess.run(["go", "test", "./..."], cwd=cwd, capture_output=True, text=True, timeout=300)
                    rec["tests_pass"] = g.returncode == 0
                    rec["diff_lines"] = len(subprocess.run(["git", "diff"], cwd=cwd, capture_output=True,
                                                           text=True).stdout.splitlines())
                    shutil.rmtree(cwd, ignore_errors=True)
                spent += rec["eur"]
                with open(a.out, "a") as f:
                    f.write(json.dumps(rec) + "\n")
                m = rec.get("models") or {}
                pt = sum(u.get("prompt_tok", 0) for u in m.values()); cr = sum(u.get("cache_read_tok", 0) for u in m.values())
                print(f"{prov:8} {t['id']:16} rep{rep} {rec['eur']:.3f} EUR  prompt={pt} cached={cr} "
                      f"({(cr / pt * 100 if pt else 0):.0f}%) wall={rec.get('wall_ms', 0) / 1000:.0f}s "
                      f"tests={rec.get('tests_pass')}  total={spent:.2f}", flush=True)


if __name__ == "__main__":
    main()
