"""Phase 0: how much room the seed leaves, per split, before any search."""
import json
from pathlib import Path

MIN_MEAN, MAX_MEAN, MIN_FLIPS = 0.3, 0.85, 3


def summarize(by_task):
    """by_task: {task: [bool, ...]} over the k runs of the seed."""
    rates = {t: sum(r) / len(r) for t, r in by_task.items() if r}
    always = sorted(t for t, v in rates.items() if v == 1)
    never = sorted(t for t, v in rates.items() if v == 0)
    flips = sorted(t for t, v in rates.items() if 0 < v < 1)
    mean = sum(rates.values()) / len(rates) if rates else 0.0
    return {"mean": mean, "flips": flips, "always": always, "never": never}


def qualifies(summary):
    return MIN_MEAN <= summary["mean"] <= MAX_MEAN and len(summary["flips"]) >= MIN_FLIPS


def render(name, date, k, model, splits, spend):
    """splits: {split: {"summary": ..., "cost": usd, "evaluations": n}}"""
    lines = [f"# GEPA headroom: {name} ({date})", "",
             f"Seed run {k}x per task on `{model}`, no search.", "",
             "| split | mean | flips | always | never | cost / evaluation |", "|---|---|---|---|---|---|"]
    for s, d in splits.items():
        m = d["summary"]
        per = d["cost"] / d["evaluations"] if d["evaluations"] else 0.0
        lines.append(f"| {s} | {m['mean']:.2f} | {len(m['flips'])} | {len(m['always'])} | "
                     f"{len(m['never'])} | ${per:.4f} |")
    lines += ["", f"Total spend: ${spend:.2f}", ""]
    for s, d in splits.items():
        if d["summary"]["flips"]:
            lines += [f"Flip tasks ({s}):"] + [f"- {t}" for t in d["summary"]["flips"]] + [""]
    return "\n".join(lines)


def write(reports_dir, out_dir, name, date, k, model, splits, spend):
    reports_dir, out_dir = Path(reports_dir), Path(out_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"gepa-headroom-{name}-{date}.md"
    path.write_text(render(name, date, k, model, splits, spend), encoding="utf-8")
    data = {"name": name, "date": date, "k": k, "model": model, "spend": spend,
            "splits": {s: {**d, "qualifies": qualifies(d["summary"])} for s, d in splits.items()}}
    (out_dir / "headroom.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    return path


def load_partial(out_dir):
    p = Path(out_dir) / "headroom.json"
    if not p.exists():
        return {}
    return {s: {k: v for k, v in d.items() if k != "qualifies"}
            for s, d in json.loads(p.read_text(encoding="utf-8")).get("splits", {}).items()}


def save_partial(out_dir, splits):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "headroom.json").write_text(json.dumps({"partial": True, "splits": splits}, indent=1),
                                           encoding="utf-8")
