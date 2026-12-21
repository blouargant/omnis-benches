"""Flip targeting: keep the train tasks whose seed outcome changes run to run."""
import json
from pathlib import Path

from . import headroom


def key(item):
    return f"{item.task_file}:{item.task_id}"


def select(items, by_task, min_size):
    """(selected_items, warning|None). Falls back to all items when fewer than
    `min_size` flip tasks exist (GEPA needs a minibatch)."""
    flips = set(headroom.summarize(by_task)["flips"])
    chosen = [i for i in items if key(i) in flips]
    if len(chosen) < min_size:
        return list(items), (f"only {len(chosen)} flip task(s), fewer than "
                             f"reflection_minibatch_size={min_size}: using the full train set")
    return chosen, None


def save(out_dir, k, flips, warning):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "flips.json").write_text(
        json.dumps({"k": k, "flips": sorted(flips), "warning": warning}, indent=1), encoding="utf-8")


def load(out_dir):
    p = Path(out_dir) / "flips.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
