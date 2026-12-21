"""Phase B of the Rayo study: arms of features, the per-feature rule, the study budget.

An arm adds a feature to the base configuration. After the arm has run on every
target, `decide_feature` compares it with the reference arm (the last arm whose
configuration is the current base: vanilla, or the last kept arm). A feature
that is not kept is off for the arms that follow.
"""
import json
import re
from pathlib import Path

KEEP_GAIN, MAX_COST_RATIO = 5.0, 1.5


def decide_feature(prev, cur):
    """prev/cur: {target: {"gain": points, "cost": usd, "adopt": n}} -> kept|dropped|undecided.

    kept: gain >= +5 points over the previous arm on every target and cost <= 1.5x;
    dropped: gain <= 0 on every target; undecided otherwise."""
    deltas, ratios = [], []
    for t, c in cur.items():
        p = prev[t]
        deltas.append(c["gain"] - p["gain"])
        if p["cost"] > 0:
            ratios.append(c["cost"] / p["cost"])
        else:
            ratios.append(1.0 if c["cost"] <= 0 else float("inf"))
    if deltas and all(d >= KEEP_GAIN for d in deltas) and all(r <= MAX_COST_RATIO for r in ratios):
        return "kept"
    if deltas and all(d <= 0 for d in deltas):
        return "dropped"
    return "undecided"


class Budget:
    """Spend of the whole study: every ledger of every gepa/out/rayo-* run."""

    def __init__(self, path, total=150, prefix="rayo-"):
        self.path, self.total, self.prefix = Path(path), float(total), prefix

    def spent(self):
        usd = 0.0
        for led in sorted(self.path.glob(f"{self.prefix}*/*ledger*.jsonl")):
            for line in led.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    usd += float(json.loads(line)["usd"])
        return usd

    def remaining(self):
        return self.total - self.spent()

    def allow(self, estimate):
        return self.spent() + float(estimate) <= self.total


def run_ceiling(config_ceiling, budget, already=0.0, share=1):
    """The run's own ceiling: never past the study budget. `already` is what this
    run's ledger holds (a resumed run): it is part of the run's ceiling. With
    `share` runs started together (arms.py --parallel), each gets 1/share of
    what is left, so together they cannot pass the budget."""
    return min(float(config_ceiling), budget.remaining() / max(1, int(share)) + float(already))


def gain_points(rows, model):
    """Mean held-out (candidate - seed) on `model`, in points; None without a row."""
    d = [r["cand_mean"] - r["base_mean"] for r in rows if r.get("model") == model]
    return 100 * sum(d) / len(d) if d else None


def summarize_arm(runs, model):
    """runs: cmd_run results of one arm on one target -> Arm."""
    gains = [g for g in (gain_points(r["rows"], model) for r in runs) if g is not None]
    costs = [float(r.get("spent") or 0.0) for r in runs]
    return {"gain": sum(gains) / len(gains) if gains else 0.0, "gains": gains,
            "cost": sum(costs) / len(costs) if costs else 0.0,
            "adopt": sum(1 for r in runs if r.get("adopt")), "runs": len(runs)}


def _on(decisions, name):
    return decisions.get(name) == "kept"


def reference_arm(arms, index, decisions):
    """Name of the arm arm `index` is compared with: the last earlier arm that is
    vanilla (no feature) or whose feature was kept. None for the first arm."""
    for j in range(index - 1, -1, -1):
        a = arms[j]
        if not a.get("features") or _on(decisions, a["name"]):
            return a["name"]
    return None


def base_features(arms, index, decisions):
    """Features of the earlier kept arms, merged in order."""
    out = {}
    for a in arms[:index]:
        if a.get("features") and _on(decisions, a["name"]):
            out.update(a["features"])
    return out


def arm_table(arm_name, by_target, reference, decision):
    L = [f"### Arm `{arm_name}`", "",
         f"Compared with: {reference or '(none, baseline)'}. Decision: **{decision or 'baseline'}**.", "",
         "| target | runs | adopt | gain (points, runs) | cost / run |", "|---|---|---|---|---|"]
    for t, a in by_target.items():
        gains = ", ".join(f"{g:+.1f}" for g in a["gains"]) or "-"
        L.append(f"| {t} | {a['runs']} | {a['adopt']} | {a['gain']:+.1f} ({gains}) | ${a['cost']:.2f} |")
    return "\n".join(L) + "\n"


def write_arm_block(report, arm_name, body):
    """Replace this arm's block in the report, or append it."""
    report = Path(report)
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    start, end = f"<!-- arm:{arm_name} -->", f"<!-- /arm:{arm_name} -->"
    block = f"{start}\n{body.rstrip()}\n{end}"
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if pat.search(text):
        text = pat.sub(lambda _: block, text)
    else:
        text = text.rstrip("\n") + "\n\n" + block + "\n"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text, encoding="utf-8")
