#!/usr/bin/env python3
"""Build the omnis *system config layer* used inside a Harbor sandbox.

omnis embeds no defaults: it reads its config + agent/skill registry from a
3-layer chain (.agents → $OMNIS_HOME → system). In the sandbox we ship ONE
directory and point ``OMNIS_SYSTEM_CONFIG_DIR`` at it (never
``OMNIS_CONFIG_PATH``, which bypasses the layer merge — see omnis CLAUDE.md).

The tree is the shipped omnis config (``config/`` + ``registry/`` +
``softskills/`` from the pinned omnis source tarball) with a small, explicit
set of bench overrides:

* ``models.json``  — one provider whose base_url / api_key are env-var NAMES
  (``OPENAI_BASE_URL`` / ``OPENAI_API_KEY``, resolved at runtime from the agent
  env — no secret is ever written to disk), every catalogue tier re-pointed at
  the bench model, and the single-model override switched on so every agent
  (leader and sub-agents) runs on that one model, as the leaderboard requires.
* ``permissions.json`` — ``bypassPermissions`` (no human in the loop).
* ``agents.json`` — ``start_squad: coding``, routing off (``router_squad:
  none``), no per-turn spend ceiling, curator/reflector disabled.
* ``hooks.json`` — removed: its only entry is the Kubernetes change guard
  (``fail_closed``, needs python3 on every Bash call) — irrelevant to coding
  tasks and it would block every Bash call in an image without python3.
* variant ``full-noreview`` — ``full`` minus the ``reviewer``: it is dropped
  from the Coding squad's members and its paragraph is cut from the coder's
  instruction (so the coder never calls a tool that is not mounted). Everything
  else is identical, so ``full`` vs ``full-noreview`` isolates the reviewer.
* variants ``general`` / ``knowledge`` (non-coding datasets) — routing kept
  (every task through the router) or the Knowledge squad as start squad;
  ``serper_key`` points at the ``SERPER_KEY`` env var.
* variant ``lean`` — the Coding squad becomes leaderless with ``coder`` alone,
  tools ``fs`` + ``tests`` only, and an instruction stripped of the team /
  LSP / ast-grep sections (those tools are not mounted).

Stdlib only. Pure function ``build(...)`` is unit-tested.
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import tarfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "squad-bench"))
import shape_overlay  # noqa: E402

VARIANTS = ("full", "lean", "full-noreview", "general", "knowledge", "advised")
# Advised arms (variant "advised"): who the leader is and which advisors it may call.
ADVISORS = ("none", "full", "advice")
LEADER_MODELS = ("deepseek", "sonnet")
CODING_VARIANTS = ("full", "lean", "full-noreview")
# Non-coding variants (GAIA, DABstep…): omnis as shipped for a general user.
#   general   — routing on: every task enters through the Omnis router, which
#               picks the squad (what a new chat does in production).
#   knowledge — routing off, every task starts on the Knowledge squad (its
#               leader has Bash + file tools + web search/fetch).
# Both point serper_key at the SERPER_KEY env var (empty ⇒ DuckDuckGo fallback).

# Catalogue tiers the shipped agents reference via model_ref. All are aliased
# to the bench model so no agent can resolve to an unreachable endpoint even
# if the override were ever ignored.
_TIERS = ("premium", "high", "balanced", "simple", "hosted", "imagegen")

LEAN_INSTRUCTION = """\
You are **Coder**, a software-engineering agent. You work directly in the
user's project, in its working directory, with a shell and file tools.

## Operating principles

- **Understand before you change.** Look at the relevant code first (`Grep`,
  `Glob`, `Read` the spans you need). Don't re-read a file you already read and
  haven't changed.
- **Verify everything you change.** An edit is not done until the build/tests
  pass. Never claim something works without checking.
- **Make the smallest change that fully solves the task.** Match the
  surrounding code's style. Don't reformat unrelated code or add features that
  weren't asked for.

## The edit → verify loop

1. Locate and understand the target (`Grep` / `Glob` / `Read`, or `Bash`).
2. Edit with `Edit` (one surgical change), `MultiEdit` (several changes at
   once) or `Write` (new/replaced file).
3. Run `run_tests` (auto-detects the framework; pass `scope` to run just what
   you touched) or the project's own command via `Bash`.
4. Only report done once the relevant checks pass — and say plainly what you
   verified and what you did not.

If a request is ambiguous, state your assumption and proceed.
"""


# --- variant "advised": a DeepSeek leader with Sonnet advisors (see
# docs/superpowers/specs/2026-12-14-advised-leader-design.md). The leader is
# adv_lead in every arm; S / D run it alone, A / A' give it three advisors.

ADV_LEAD_BASE = """\
You are the agent that does this task, alone in its working directory, with a
shell and file tools. Nobody will answer questions during the run.

## How to work

- **Understand the task first.** Read the whole statement and every file it
  names. List the deliverables (files, paths, formats) and every stated
  requirement before you start.
- **Produce exactly what is asked**, at the paths asked, in the format asked.
- **Verify against every requirement.** Re-read the statement before you
  finish and check each requirement against what you produced, with a command
  when one can check it. Never claim something works without checking.
- If something is ambiguous, pick the most reasonable reading, state it, and
  go on.
"""

_ADV_TEAM_HEAD = """
## Your advisors

Three advisors run on a stronger model than yours. Call them when they help;
each call is one tool call and returns its answer. An advisor sees nothing but
your request: give it the full task statement, the paths of the files
involved, and what you have done or tried.

- **adv_planner** — reads the task and the workspace and returns a numbered
  plan, with the check each step must pass. Never changes anything.
- **adv_checker** — reviews your deliverables against the task: re-reads
  them, runs checks on copies, and returns findings (evidence + one-line fix)
  or OK. Never changes anything.
"""
ADV_TEAM_FULL = _ADV_TEAM_HEAD + """\
- **adv_mentor** — takes over a step you find too hard: it does that step
  itself in the workspace and reports what it changed and verified.
"""
ADV_TEAM_ADVICE = _ADV_TEAM_HEAD + """\
- **adv_mentor** — for a step you find too hard: it studies it and returns a
  worked solution precise enough to apply. It does not change files; you
  apply its answer yourself.
"""
_ADV_REMINDER_HEAD = ("[Advisors — a multi-step task: call adv_planner first. Before you declare "
                      "the task done: call adv_checker, then fix what it reports. ")
ADV_REMINDER_FULL = _ADV_REMINDER_HEAD + (
    "A step that failed twice, or that you judge too hard: hand it to adv_mentor, which does it. "
    "Every call carries the full task statement, the file paths and what you tried.]")
ADV_REMINDER_ADVICE = _ADV_REMINDER_HEAD + (
    "A step that failed twice, or that you judge too hard: ask adv_mentor how to do it, then apply "
    "its answer yourself. Every call carries the full task statement, the file paths and what you tried.]")

ADV_PLANNER = """\
You are a planner. You receive a task and the paths of its files. Read the
task and the relevant files, then return a numbered plan that reaches every
deliverable the task asks for. For each step give what to do and the check
that shows it is done (a command or an observable result). Name the risky
steps and the requirements that are easy to miss. You never change anything
in the workspace; use /tmp for any scratch work.
"""
ADV_CHECKER = """\
You are a checker. You receive a task and the deliverables produced for it.
Re-read the task and list every requirement. Check each one against the
deliverables: read them, and run checks on copies under /tmp (never change
the originals). Return either OK, or a list of findings, each with the
requirement, the evidence (command and output, or quote) and a one-line fix.
Report only real problems.
"""
ADV_MENTOR_FULL = """\
You are a senior engineer to whom a step of a task was handed because it is
hard. You receive the task, the paths of its files and what was tried. Do the
step yourself in the working directory, verify it, and report what you
changed (paths) and how you verified it. Stay within the step you were given.
"""
ADV_MENTOR_ADVICE = """\
You are a senior engineer consulted on a hard step of a task. You receive the
task, the paths of its files and what was tried. Study the files (you cannot
change them; use /tmp for scratch work), then return a worked solution
precise enough to apply as is: the exact commands, code or values, and how to
verify the result.
"""


def advised_models(shipped: dict, *, deepseek_model: str, in_price: float, out_price: float,
                   cache_price: float | None, context_length: int, max_output_tokens: int,
                   leader_model: str = "deepseek", force_resume: bool = False) -> dict:
    """Two providers: bench (DeepSeek, OPENAI_* env vars) and advisor (Sonnet on
    the gateway, ADVISOR_* env vars). `sonnet` is the shipped premium entry on
    the advisor provider; every shipped tier is aliased to `deepseek`."""
    ds = bench_models(deepseek_model, context_length=context_length, max_output_tokens=max_output_tokens,
                      in_price=in_price, out_price=out_price, cache_price=cache_price)["models"]["bench"]
    models = {t: dict(ds) for t in _TIERS}
    models["deepseek"] = dict(ds)
    models["sonnet"] = {**shipped["models"]["premium"], "provider_ref": "advisor"}
    if force_resume:  # keep the advisors' resumed context cached between calls
        models["sonnet"]["prompt_cache_ttl"] = "1h"
        models["sonnet"]["cache_creation_token_price_per_million"] = round(
            2 * float(models["sonnet"]["input_token_price_per_million"]), 6)  # Anthropic 1h write = 2x input
    return {
        "providers": {"bench": {"kind": "openai_compat", "base_url": "OPENAI_BASE_URL", "api_key": "OPENAI_API_KEY"},
                      "advisor": {"kind": "openai_compat", "base_url": "ADVISOR_BASE_URL",
                                  "api_key": "ADVISOR_API_KEY"}},
        "models": models,
        "embed_model_ref": "",
        "eval_model_ref": leader_model,  # so arm S never calls the bench model
        "override_model_ref": "",
        "override_model_enabled": False,
    }


def _adv_agents(advisors: str, leader_model: str, force_resume: bool = False) -> dict[str, tuple[dict, str]]:
    """name -> (agent.json, instruction.md) for one advised arm."""
    team = advisors != "none"
    lead = {"name": "adv_lead", "description": "Does the task itself, with a shell and file tools.",
            "enabled": True, "leader": team, "model_ref": leader_model, "skills": [],
            "tools": ["fs", "planning", "bg", "tests"]}
    instr = ADV_LEAD_BASE
    out = {}
    if team:
        lead["turn_reminder"] = ADV_REMINDER_FULL if advisors == "full" else ADV_REMINDER_ADVICE
        instr += ADV_TEAM_FULL if advisors == "full" else ADV_TEAM_ADVICE
        ro = {"enabled": True, "leader": False, "model_ref": "sonnet", "skills": [], "read_only": True,
              "tools": ["fs"]}
        out["adv_planner"] = ({**ro, "name": "adv_planner",
                               "description": "Returns a numbered plan for a task, with the check of each step. Read-only."},
                              ADV_PLANNER)
        out["adv_checker"] = ({**ro, "name": "adv_checker",
                               "description": "Checks deliverables against a task and returns findings or OK. Read-only."},
                              ADV_CHECKER)
        if advisors == "full":
            out["adv_mentor"] = ({"name": "adv_mentor", "enabled": True, "leader": False, "model_ref": "sonnet",
                                  "skills": [], "tools": ["fs", "bg", "tests"],
                                  "description": "Does a hard step of a task itself and reports what it changed."},
                                 ADV_MENTOR_FULL)
        else:
            out["adv_mentor"] = ({**ro, "name": "adv_mentor",
                                  "description": "Returns a worked solution for a hard step. Read-only."},
                                 ADV_MENTOR_ADVICE)
    if force_resume:
        for cfg, _ in out.values():
            cfg["resume"] = "always"
    return {"adv_lead": (lead, instr), **out}


def _load(p: Path) -> dict:
    return json.loads(p.read_text())


def _dump(p: Path, obj: dict) -> None:
    p.write_text(json.dumps(obj, indent=2) + "\n")


def bench_models(model: str, *, context_length: int, max_output_tokens: int,
                 in_price: float, out_price: float, cache_price: float | None,
                 prompt_cache: bool | None = None, auto_compact_window: int = 0) -> dict:
    entry: dict = {
        "provider_ref": "bench",
        "model": model,
        "context_length": context_length,
        "max_output_tokens": max_output_tokens,
        "input_token_price_per_million": in_price,
        "output_token_price_per_million": out_price,
    }
    if cache_price is not None:
        entry["cached_input_token_price_per_million"] = cache_price
    if prompt_cache is not None:
        entry["prompt_cache"] = prompt_cache
    if auto_compact_window:
        # Compact earlier than the window: omnis's compaction pipeline (dedupe,
        # truncate old tool results, then summarise) runs once the request
        # passes ~75 % of this value.
        entry["auto_compact_window"] = auto_compact_window
    models = {t: dict(entry) for t in _TIERS}
    models["bench"] = dict(entry)
    return {
        "providers": {"bench": {"kind": "openai_compat",
                                "base_url": "OPENAI_BASE_URL",
                                "api_key": "OPENAI_API_KEY"}},
        "models": models,
        "embed_model_ref": "",
        "eval_model_ref": "bench",
        "override_model_ref": "bench",
        "override_model_enabled": True,
    }


def parse_prices(spec: str) -> tuple[float, float, float | None]:
    """'IN,OUT[,CACHE]' ($/M) -> (in, out, cache or None)."""
    parts = [x.strip() for x in spec.split(",") if x.strip()]
    if len(parts) not in (2, 3):
        raise ValueError("judge prices must be IN,OUT[,CACHE]")
    v = [float(x) for x in parts]
    return v[0], v[1], (v[2] if len(v) == 3 else None)


def add_judge(models: dict, judge_model: str, *, max_output_tokens: int = 16384,
              prices: str = "", own_provider: bool = False) -> dict:
    """Add the `judge` catalogue entry (same provider as the bench model; context
    length from it too) and point stop_judge_model_ref at it. Returns a copy."""
    m = json.loads(json.dumps(models))
    cat = m["models"]
    base = cat.get("bench") or next(iter(cat.values()))
    entry = {"provider_ref": base["provider_ref"], "model": judge_model,
             "context_length": base.get("context_length", 200000),
             "max_output_tokens": max_output_tokens}
    if prices:
        i, o, c = parse_prices(prices)
        entry["input_token_price_per_million"] = i
        entry["output_token_price_per_million"] = o
        if c is not None:
            entry["cached_input_token_price_per_million"] = c
    if own_provider:  # the judge lives on another endpoint than the bench model
        entry["provider_ref"] = "judge"
        m["providers"]["judge"] = {"kind": "openai_compat", "base_url": "JUDGE_BASE_URL",
                                   "api_key": "JUDGE_API_KEY"}
    cat["judge"] = entry
    m["stop_judge_model_ref"] = "judge"
    return m


def tiered_models(shipped: dict) -> dict:
    """The shipped catalogue, unchanged tiers and prices (production tiering),
    with every provider reading the gateway from the env and no override."""
    m = json.loads(json.dumps(shipped))
    for prov in (m.get("providers") or {}).values():
        prov["base_url"], prov["api_key"] = "OPENAI_BASE_URL", "OPENAI_API_KEY"
    m["override_model_enabled"], m["override_model_ref"], m["embed_model_ref"] = False, "", ""
    return m


def overlay_seed_cmd(sysconf: str, home: str) -> str:
    """Shell that copies a squad-shape overlay into the omnis user layer."""
    return f"if [ -d {sysconf}/overlay ]; then cp -r {sysconf}/overlay/. {home}/; fi"


def patch_agents(agents: dict, variant: str, advisors: str = "none") -> dict:
    a = json.loads(json.dumps(agents))
    a["agents"] = [n for n in a["agents"] if n not in ("curator", "reflector")]
    a["turn_budget"] = {"max_tool_calls": 0, "max_tokens": 0}
    if variant == "advised":
        team = ["adv_planner", "adv_checker", "adv_mentor"] if advisors != "none" else []
        a["agents"] += ["adv_lead"] + team
        a["router_squad"] = "none"
        a["start_squad"] = "advised"
        a["squads"] = list(a.get("squads") or []) + [
            {"name": "Advised", "leader": "adv_lead", "members": team} if team
            else {"name": "Advised", "leader": "none", "members": ["adv_lead"]}]
        return a
    if variant not in CODING_VARIANTS:
        a["serper_key"] = "SERPER_KEY"
        if variant == "knowledge":
            a["router_squad"] = "none"
            a["start_squad"] = "knowledge"
        else:  # general: keep the shipped router, no start squad
            a.pop("start_squad", None)
        return a
    a["router_squad"] = "none"
    a["start_squad"] = "coding"
    coding = [s for s in a["squads"] if s["name"].lower() == "coding"]
    if not coding:
        raise SystemExit("no Coding squad in the shipped agents.json")
    if variant == "full-noreview":
        coding[0]["members"] = [m for m in coding[0].get("members", []) if m != "reviewer"]
    if variant == "lean":
        coding[0]["leader"] = "none"
        coding[0]["members"] = ["coder"]
    return a


def strip_reviewer(instruction: str) -> str:
    """Cut the coder instruction's ``- **Reviewer** (`reviewer`)`` bullet (up to
    the next top-level bullet). Refuses when it is missing: a variant that
    silently kept the paragraph would no longer isolate the reviewer."""
    lines = instruction.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if l.startswith("- **Reviewer** (`reviewer`)")), None)
    if start is None:
        raise SystemExit("full-noreview: no Reviewer bullet in the coder instruction (instruction changed?)")
    end = start + 1
    while end < len(lines) and lines[end].startswith("  "):  # the bullet's indented continuation
        end += 1
    return "".join(lines[:start] + lines[end:])


PROMPT_ARMS = ("", "concise", "explore", "batch", "stops")

# Arm "concise": the root operating contract (contract.root, every squad root
# but the router) asks for short text and forbids ending a turn on an announced
# action. Step 5 ("REPORT after each action") invited a narration per step.
_REPORT_STEP = """  5. REPORT after each action: what you did, what you saw, what comes next."""
_CONCISE_REPORT_STEP = """  5. REPORT only what the user needs: the result, what you verified, what
     is left. No narration between tool calls, no recap of the request."""
_CONCISE_TAIL = """

Be brief: spend your output on tool calls and results, not prose. Never end a
turn on an action you announce ("I'll write the file…", "next I will…"): make
that tool call now. End the turn only when the work is done or you are truly
blocked."""


# Arm "explore": stop searching once a plan meets every stated constraint.
# Long trials kept trying variants for marginal gains after a valid plan existed.
_EXPLORE_TAIL = """

Once you have a result that meets every requirement of the task, deliver it:
write the files and verify them. Do not keep trying alternatives for a better
score the task did not ask for. Search further only when a requirement is not
met, and say which one."""

# Arm "batch": one script per round of experiments, not one tool call per variant.
# Each tool call re-sends the whole context, so N variants in N calls cost N times
# the context; in one script they cost it once.
_BATCH_TAIL = """

Each tool call re-sends your whole context, so make few, larger calls. When you
want to compare several variants, parameters or checks, write ONE script that
runs them all and prints a compact summary table, instead of one call per
variant. Keep printed output short: print what you need to decide, not raw
dumps."""


# Arm "stops": name the four ways an unattended run ends early (what the stop
# judge catches), in the contract itself.
_STOPS_TAIL = """

Nobody will answer during this run. Do not end your turn in any of these four ways: asking permission to continue; stopping at a milestone or summarising instead of doing the next step; waiting on a decision that does not block the work (pick the most reasonable option, state it, and go on); announcing an action without taking it. End only when the task is done or a real blocker (access or data you cannot obtain) stops you."""


def tail_contract(default: str, tail: str) -> str:
    """Append tail unless the shipped contract already ends with it (omnis
    ships the batch rule in contract.root since 2026-12-08)."""
    if default.rstrip("\n").endswith(tail.strip("\n")):
        return default
    return default.rstrip("\n") + tail


def concise_contract(default: str) -> str:
    """The shipped contract.root with the concise edits; refuses a contract
    that no longer has the step it rewrites."""
    if _REPORT_STEP not in default:
        raise SystemExit("prompt arm concise: contract.root changed (no REPORT step)")
    return default.rstrip("\n").replace(_REPORT_STEP, _CONCISE_REPORT_STEP) + _CONCISE_TAIL


def build(src_tar: Path, out: Path, variant: str, models: dict | None, shape: str = "",
          prompt_arm: str = "", judge: dict | None = None, advisors: str = "none",
          leader_model: str = "deepseek", force_resume: bool = False) -> Path:
    """models None = production tiering (tiered_models of the shipped catalogue).
    shape = a squad-bench/shapes.json arm, written to <out>/overlay/.
    prompt_arm = one of PROMPT_ARMS, written as prompt_overrides.json.
    judge = {"model", "max_output_tokens", "prices"}: add the stop-judge entry."""
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}")
    if prompt_arm not in PROMPT_ARMS:
        raise ValueError(f"prompt_arm must be one of {PROMPT_ARMS}")
    if variant == "advised" and (advisors not in ADVISORS or leader_model not in LEADER_MODELS):
        raise ValueError(f"advised: advisors in {ADVISORS}, leader_model in {LEADER_MODELS}")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    golden = "agent/testdata/prompts_golden/contract_root.txt"
    with tarfile.open(src_tar) as tf:
        if prompt_arm:
            default = tf.extractfile(golden).read().decode()
            text = {"concise": lambda: concise_contract(default),
                    "explore": lambda: tail_contract(default, _EXPLORE_TAIL),
                    "batch": lambda: tail_contract(default, _BATCH_TAIL),
                    "stops": lambda: tail_contract(default, _STOPS_TAIL)}[prompt_arm]()
            _dump(out / "prompt_overrides.json", {"prompts": {"contract.root": text}})
        for m in tf.getmembers():
            top = m.name.split("/", 1)[0]
            if top not in ("config", "registry", "softskills"):
                continue
            if m.issym() or m.islnk() or ".." in Path(m.name).parts:
                continue
            rel = Path(m.name)
            if top == "config":
                rel = Path(*rel.parts[1:]) if len(rel.parts) > 1 else Path(".")
            dest = out / rel
            if m.isdir():
                dest.mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(tf.extractfile(m).read())
                dest.chmod(m.mode & 0o755 | 0o644)

    (out / "hooks.json").unlink(missing_ok=True)
    if models is None:
        models = tiered_models(_load(out / "models.json"))
    if judge:
        models = add_judge(models, judge["model"],
                           max_output_tokens=judge.get("max_output_tokens", 16384),
                           prices=judge.get("prices", ""),
                           own_provider=bool(judge.get("own_provider")))
    _dump(out / "models.json", models)
    _dump(out / "permissions.json", {"permissions": {
        "defaultMode": "bypassPermissions", "deny": [], "ask": [], "allow": []}})
    _dump(out / "agents.json", patch_agents(_load(out / "agents.json"), variant, advisors))
    if variant == "advised":
        for name, (cfg, instr) in _adv_agents(advisors, leader_model, force_resume).items():
            d = out / "registry" / "agents" / name
            d.mkdir(parents=True, exist_ok=True)
            _dump(d / "agent.json", cfg)
            (d / "instruction.md").write_text(instr)

    if variant == "lean":
        coder = out / "registry" / "agents" / "coder"
        cfg = _load(coder / "agent.json")
        cfg["tools"] = ["fs", "tests"]
        cfg["skills"] = []
        cfg.pop("subagents", None)
        cfg["leader"] = False
        _dump(coder / "agent.json", cfg)
        (coder / "instruction.md").write_text(LEAN_INSTRUCTION)
    if variant == "full-noreview":
        instr = out / "registry" / "agents" / "coder" / "instruction.md"
        instr.write_text(strip_reviewer(instr.read_text()))
    if shape:
        shape_overlay.build_overlay(out, shape_overlay.load_arm(shape), out / "overlay")
    tag = f"+{advisors}+{leader_model}{'+resume' if force_resume else ''}" if variant == "advised" else ""
    (out / "BENCH_VARIANT").write_text(variant + tag + (f"+{prompt_arm}" if prompt_arm else "") + "\n")
    return out


def tar_dir(d: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(d, arcname="sysconf")
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", required=True, type=Path, help="omnis src.tar (from build-omnis.sh)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--variant", choices=VARIANTS, default="full")
    ap.add_argument("--model", required=True)
    ap.add_argument("--context-length", type=int, default=200000)
    ap.add_argument("--auto-compact-window", type=int, default=0)
    ap.add_argument("--max-output-tokens", type=int, default=32768)
    ap.add_argument("--in-price", type=float, default=0.0)
    ap.add_argument("--out-price", type=float, default=0.0)
    ap.add_argument("--cache-price", type=float, default=None)
    ap.add_argument("--judge-model", default="")
    ap.add_argument("--judge-max-output-tokens", type=int, default=16384)
    ap.add_argument("--judge-prices", default="", help="IN,OUT[,CACHE] $/M")
    ap.add_argument("--judge-own-provider", action="store_true",
                    help="judge provider reads JUDGE_BASE_URL / JUDGE_API_KEY")
    args = ap.parse_args()
    models = bench_models(args.model, context_length=args.context_length,
                          max_output_tokens=args.max_output_tokens,
                          in_price=args.in_price, out_price=args.out_price,
                          cache_price=args.cache_price,
                          auto_compact_window=args.auto_compact_window)
    judge = ({"model": args.judge_model, "max_output_tokens": args.judge_max_output_tokens,
              "prices": args.judge_prices,
              "own_provider": args.judge_own_provider} if args.judge_model else None)
    print(build(args.src, args.out, args.variant, models, judge=judge))


if __name__ == "__main__":
    main()
