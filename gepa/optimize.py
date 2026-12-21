#!/usr/bin/env python3
"""Evolve omnis agent texts with GEPA against the squad-bench suites.

  optimize.py denylist  <run.json>   print the scenario names a proposal may not contain
  optimize.py calibrate <run.json>   one seed minibatch; suggests max_metric_calls
  optimize.py run       <run.json>   search, held-out check, report (resumable)

Needs `pip install -r gepa/requirements.txt` and the gateway credentials in the
environment (`set -a; . ./.env; set +a`). Nothing is written to omnis: the
report carries a patch to review and apply by hand.
"""
import argparse
import datetime
import json
import logging
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gepa_omnis import components, flips as flipmod, guards, headroom, report, score, suites, verdict  # noqa: E402
from gepa_omnis import synth as synthmod  # noqa: E402
from gepa_omnis.ledger import DollarStopper, Ledger  # noqa: E402

DEFAULTS = {"omnis_src": "../omnis", "repeat_search": 2, "repeat_heldout": 5, "workers": 2,
            "max_metric_calls": 150, "ceiling_usd": 60, "reflection_ref": "premium",
            "keep_check_ref": "hosted", "reflection_minibatch_size": 3, "seed": 0,
            "heldout_ok_missing": [], "port_base": 18900, "search_share": 0.5,
            "merge": None, "info_models": []}


def load_config(path):
    cfg = dict(DEFAULTS, **json.loads(Path(path).read_text(encoding="utf-8")))
    for k in ("name", "omnis_ref", "components", "models"):
        if not cfg.get(k):
            raise SystemExit(f"{path}: missing {k!r}")
    cfg["verdict_models"] = list(cfg.get("verdict_models")
                                 or [m for m in cfg["models"] if m not in cfg["info_models"]])
    src = Path(cfg["omnis_src"])
    cfg["omnis_src"] = str(src if src.is_absolute() else (HERE.parent / src).resolve())
    return cfg


def _fetch_prompts(cfg):
    """The /api/prompts catalogue of a throwaway server on the run's omnis ref,
    on the real config (no fakes): it gives prompt:<id> seeds and their reach."""
    from gepa_omnis.worker import Worker
    w = Worker(90, HERE / "out" / cfg["name"] / "work", cfg["omnis_ref"], cfg["models"][0], [], [],
               cfg["omnis_src"], port_base=cfg["port_base"])
    try:
        w.start()
        return w.prompts()
    finally:
        w.stop()


def prepare(cfg, prompts=None):
    src = Path(cfg["omnis_src"])
    if prompts is None and any(components.parse(c)[0] == "prompt" for c in cfg["components"]):
        prompts = _fetch_prompts(cfg)
    kept = []
    for c in cfg["components"]:
        kind, target = components.parse(c)
        if kind == "prompt" and components.is_dropped(prompts, target):
            print(f"skipping {c}: its text is dropped by the served override", file=sys.stderr)
            continue
        kept.append(c)
    cfg["components"] = kept
    reach = {c: components.agents_reached(c, src, prompts) for c in cfg["components"]}
    agents = set().union(*reach.values())
    try:
        suites.load(agents, cfg["heldout_ok_missing"])
    except suites.MissingSuites as e:
        raise SystemExit(f"refusing to run: {e}")
    seeds = components.read_seed(src, cfg["components"], prompts)
    split = {s: suites.items(agents, s) for s in suites.SPLITS}
    deny = guards.denylist([i for s in suites.SPLITS for i in split[s]], list(seeds.values()))
    keep = {c: guards.load_keep(c) for c in cfg["components"]}
    leaders = sorted(agents)     # the agents under test run on the search model
    return {"src": src, "reach": reach, "agents": agents, "seeds": seeds, "split": split,
            "deny": deny, "keep": keep, "leaders": leaders, "fake": suites.fake_agents(agents)}


def search_ceiling(cfg):
    """The search stops here; the rest of the ceiling is kept for the held-out check."""
    return cfg["ceiling_usd"] * cfg["search_share"]


def split_heldout(items):
    """(scripted, real): tasks with a `fake` script run on fake sub-agents, the
    others on the real squad."""
    return [i for i in items if "fake" in i.task], [i for i in items if "fake" not in i.task]


def _workers(cfg, prep, workdir, model, n, fake=True, first=0):
    from gepa_omnis.worker import Worker
    return [Worker(first + i, workdir, cfg["omnis_ref"], model, prep["leaders"],
                   prep["fake"] if fake else [], prep["src"], port_base=cfg["port_base"],
                   merge=(HERE / cfg["merge"]) if cfg.get("merge") else None)
            for i in range(n)]


def _start(workers):
    for w in workers:
        w.start()


def _stop(workers):
    for w in workers:
        w.stop()


def cmd_denylist(cfg):
    for w in sorted(prepare(cfg)["deny"]):
        print(w)


def cmd_calibrate(cfg):
    from gepa_omnis.adapter import OmnisAdapter
    prep = prepare(cfg)
    out = HERE / "out" / cfg["name"]
    ledger = Ledger(out / "calibrate-ledger.jsonl")
    before = ledger.spent()
    workers = _workers(cfg, prep, out / "work", cfg["models"][0], 1)
    batch = prep["split"]["train"][:cfg["reflection_minibatch_size"]]
    try:
        _start(workers)
        ad = OmnisAdapter(workers, cfg["repeat_search"], ledger, prep["reach"])
        res = ad.evaluate(batch, prep["seeds"])
    finally:
        _stop(workers)
    per_call = (ledger.spent() - before) / len(batch)
    print(f"seed scores on {len(batch)} train tasks: {res.scores}")
    print(f"cost per metric call (one task x {cfg['repeat_search']} repeats): ${per_call:.4f}")
    if per_call > 0:
        print(f"max_metric_calls fitting half of ${cfg['ceiling_usd']}: "
              f"{int(cfg['ceiling_usd'] / 2 / per_call)}")


def _heldout(adapter, items, candidate, repeat):
    adapter.repeat = repeat
    batch = adapter.evaluate(items, candidate, capture_traces=True)
    by_task = {}
    for traj in batch.trajectories:
        recs = [r for r in traj["records"] if not score.is_infra(r)]
        by_task[f"{traj['item'].task_file}:{traj['item'].task_id}"] = [score.passed(r) for r in recs]
    return by_task


def _heldout_phase(cfg, prep, out, ledger, best):
    """Seed and best on the held-out tasks, on every model: scripted tasks on
    fake sub-agents, the others on the real squad (its own workers, no fakes)."""
    from gepa_omnis.adapter import OmnisAdapter
    from gepa_omnis.adapter import CeilingReached
    scripted, real = split_heldout(prep["split"]["heldout"])
    base, cand = {}, {}
    stop = (f"ceiling ${cfg['ceiling_usd']} reached during the held-out check; "
            "raise ceiling_usd and resume")
    for model in cfg["verdict_models"] + cfg["info_models"]:
        if ledger.spent() >= cfg["ceiling_usd"]:
            raise SystemExit(stop)
        for items, fake, first in ((scripted, True, 0), (real, False, cfg["workers"])):
            if not items:
                continue
            workers = _workers(cfg, prep, out / "work", model, cfg["workers"], fake, first)
            try:
                _start(workers)
                ad = OmnisAdapter(workers, cfg["repeat_heldout"], ledger, prep["reach"])
                ad.records_path = out / "heldout-records.jsonl"
                ad.ceiling = cfg["ceiling_usd"]      # checked before every task
                for agent in sorted(prep["agents"]):
                    its = [i for i in items if i.agent == agent]
                    if not its:
                        continue
                    for store, c in ((base, prep["seeds"]), (cand, best)):
                        store.setdefault((agent, model), {}).update(
                            _heldout(ad, its, c, cfg["repeat_heldout"]))
            except CeilingReached:
                raise SystemExit(stop) from None
            finally:
                _stop(workers)
    return base, cand


def _headroom_split(items, adapter_for, seeds, k, agents):
    """Seed on `items` k times: scripted tasks on fake sub-agents, the others on
    the real squad. `adapter_for(items, fake)` is a context manager yielding an adapter."""
    scripted, real = split_heldout(items)
    by_task = {}
    for part, fake in ((scripted, True), (real, False)):
        if not part:
            continue
        with adapter_for(part, fake) as ad:
            for agent in sorted(agents):
                its = [i for i in part if i.agent == agent]
                if its:
                    by_task.update(_heldout(ad, its, seeds, k))
    return by_task


def _headroom_splits(names, measure, out):
    """Measure each split once; each result is persisted to headroom.json as soon as
    it is done, and a split already there is not re-run after an interruption."""
    splits = headroom.load_partial(out)
    for s in names:
        if s in splits:
            print(f"headroom: {s} already measured, skipped", file=sys.stderr)
            continue
        splits[s] = measure(s)
        headroom.save_partial(out, splits)
    return splits


def cmd_headroom(cfg, k=5):
    import contextlib
    from gepa_omnis.adapter import OmnisAdapter

    prep = prepare(cfg)
    out = HERE / "out" / cfg["name"]
    out.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(out / "headroom-ledger.jsonl")
    model = cfg["verdict_models"][0]

    @contextlib.contextmanager
    def adapter_for(items, fake):
        workers = _workers(cfg, prep, out / "work", model, cfg["workers"], fake,
                           0 if fake else cfg["workers"])
        try:
            _start(workers)
            ad = OmnisAdapter(workers, k, ledger, prep["reach"])
            ad.records_path = out / "headroom-records.jsonl"
            yield ad
        finally:
            _stop(workers)

    def measure(s):
        before = ledger.spent()
        by_task = _headroom_split(prep["split"][s], adapter_for, prep["seeds"], k, prep["agents"])
        return {"summary": headroom.summarize(by_task), "cost": ledger.spent() - before,
                "evaluations": sum(len(v) for v in by_task.values())}

    splits = _headroom_splits(suites.SPLITS, measure, out)
    path = headroom.write(HERE.parent / "reports", out, cfg["name"], datetime.date.today().isoformat(),
                          k, model, splits, ledger.spent())
    print(f"report: {path}")


def _flip_train(cfg, prep, out, ledger, train=None):
    """(train items, flip info|None). The seed runs flip_k times on train; reused on resume."""
    import contextlib
    from gepa_omnis.adapter import OmnisAdapter
    train = prep["split"]["train"] if train is None else train
    if not cfg.get("target_flips"):
        return train, None
    saved = flipmod.load(out)
    if saved is not None:
        names = set(saved["flips"])
        chosen = [i for i in train if flipmod.key(i) in names]
        if saved.get("warning") or not chosen:
            chosen = train
        return chosen, saved
    k = cfg.get("flip_k", 5)

    @contextlib.contextmanager
    def adapter_for(items, fake):
        workers = _workers(cfg, prep, out / "work", cfg["models"][0], cfg["workers"], fake,
                           0 if fake else cfg["workers"])
        try:
            _start(workers)
            ad = OmnisAdapter(workers, k, ledger, prep["reach"])
            ad.records_path = out / "flips-records.jsonl"
            ad.ceiling = search_ceiling(cfg)      # checked before every task
            yield ad
        finally:
            _stop(workers)

    from gepa_omnis.adapter import CeilingReached
    if ledger is not None and ledger.spent() >= search_ceiling(cfg):
        raise SystemExit(f"search ceiling ${search_ceiling(cfg)} already reached: not starting "
                         "the flip seed runs")
    try:
        by_task = _headroom_split(train, adapter_for, prep["seeds"], k, prep["agents"])
    except CeilingReached:
        raise SystemExit(f"search ceiling ${search_ceiling(cfg)} reached during the flip seed "
                         "runs; raise ceiling_usd and resume") from None
    chosen, warning = flipmod.select(train, by_task, cfg["reflection_minibatch_size"])
    if warning:
        print(f"flip targeting: {warning}", file=sys.stderr)
        logging.warning("flip targeting: %s", warning)
    names = headroom.summarize(by_task)["flips"]
    flipmod.save(out, k, names, warning)
    return chosen, {"k": k, "flips": sorted(names), "warning": warning}


SYNTH_FAILURES = "synth-failures.json"
SYNTH_MAX_FAILURES = 6      # per agent, in the generation prompt


def _seed_adapter(cfg, prep, out, ledger, repeat, records):
    """adapter_for(items, fake): seed workers on the search model, gated by the search ceiling."""
    import contextlib
    from gepa_omnis.adapter import OmnisAdapter

    @contextlib.contextmanager
    def adapter_for(items, fake):
        workers = _workers(cfg, prep, out / "work", cfg["models"][0], cfg["workers"], fake,
                           0 if fake else cfg["workers"])
        try:
            _start(workers)
            ad = OmnisAdapter(workers, repeat, ledger, prep["reach"])
            ad.records_path = out / records
            ad.ceiling = search_ceiling(cfg)      # checked before every task
            yield ad
        finally:
            _stop(workers)
    return adapter_for


def _seed_failures(cfg, prep, out, ledger, train):
    """{agent: [feedback of a failed train task]}: the seed once on train
    (repeat_search runs per task). Reused on resume."""
    saved = synthmod.load(out, SYNTH_FAILURES)
    if saved is not None:
        return saved
    adapter_for = _seed_adapter(cfg, prep, out, ledger, cfg["repeat_search"], "synth-records.jsonl")
    fails = {}
    for part, fake in zip(split_heldout(train), (True, False)):
        if not part:
            continue
        with adapter_for(part, fake) as ad:
            batch = ad.evaluate(part, prep["seeds"], capture_traces=True)
        for traj, sc in zip(batch.trajectories, batch.scores):
            if sc < 1:
                fails.setdefault(traj["item"].agent, []).append(score.feedback(traj["item"], traj["records"]))
    synthmod.save(out, SYNTH_FAILURES, fails)
    return fails


def _synth_items(out):
    return suites.load_file(None, str(out / synthmod.KEPT))


def _synth_info(data):
    return {k: data[k] for k in ("k", "generated", "rejected", "filtered", "kept")}


def _synth_train(cfg, prep, out, ledger, train=None):
    """(train items + discriminating synthesised tasks, synth info|None). Generation
    (reflection model, ledger kind "synth"), the filter, then the seed k times on
    the tasks that passed it; the result is kept in synth-tasks.json for resume.
    Synthesised tasks only ever join the train set."""
    from gepa_omnis import llm
    from gepa_omnis.adapter import CeilingReached
    train = list(prep["split"]["train"] if train is None else train)
    sc = cfg.get("synth")
    if not sc:
        return train, None
    saved = synthmod.load(out, synthmod.KEPT)
    if saved is not None:
        return train + _synth_items(out), _synth_info(saved)
    ceiling = search_ceiling(cfg)
    stop = (f"search ceiling ${ceiling} reached during task synthesis; raise ceiling_usd and resume")
    if ledger.spent() >= ceiling:
        raise SystemExit(f"search ceiling ${ceiling} already reached: not starting task synthesis")
    n, k = int(sc.get("n", 9)), int(sc.get("k", 5))
    pool = synthmod.load(out, synthmod.POOL)
    if pool is None:
        try:
            failures = _seed_failures(cfg, prep, out, ledger, train)
        except CeilingReached:
            raise SystemExit(stop) from None
        chat = llm.from_omnis(prep["src"], cfg["reflection_ref"], ledger, "synth")
        guard_items = list(prep["split"]["heldout"]) + list(prep["split"]["val"])
        kept, rejected, generated, nxt = [], [], 0, 1
        for agent in sorted(failures):
            if ledger.spent() >= ceiling:
                raise SystemExit(stop)
            examples = [i.task for i in prep["split"]["train"] if i.agent == agent and "fake" in i.task][:2]
            gen = synthmod.parse(chat(synthmod.prompt(failures[agent][:SYNTH_MAX_FAILURES], examples, n)),
                                 start=nxt)
            nxt += len(gen)
            generated += len(gen)
            for t in gen:
                t.update(gepa_agent=agent, squad=suites.squad(agent), cwd="sandbox")
            ok, rej = synthmod.filter(gen, guard_items, prep["deny"], suites.fake_agents([agent]),
                                      prep["split"]["train"])
            kept += ok
            rejected += [{"id": t["id"], "agent": agent, "reason": why} for t, why in rej]
        for r in rejected:
            logging.info("synth: rejected %s (%s): %s", r["id"], r["agent"], r["reason"])
        pool = {"generated": generated, "rejected": rejected, "tasks": kept}
        synthmod.save(out, synthmod.POOL, pool)
    pool_path = out / synthmod.POOL
    pool_items = suites.load_file(None, str(pool_path))
    names = set()
    if pool_items:
        if ledger.spent() >= ceiling:
            raise SystemExit(stop)
        adapter_for = _seed_adapter(cfg, prep, out, ledger, k, "synth-records.jsonl")
        try:
            by_task = _headroom_split(pool_items, adapter_for, prep["seeds"], k, prep["agents"])
        except CeilingReached:
            raise SystemExit(stop) from None
        names = set(headroom.summarize(by_task)["flips"])
    kept = [i.task for i in pool_items if f"{i.task_file}:{i.task_id}" in names]
    data = {"k": k, "generated": pool["generated"],
            "rejected": synthmod.reason_counts([r["reason"] for r in pool["rejected"]]),
            "filtered": len(pool_items), "kept": len(kept), "tasks": kept}
    synthmod.save(out, synthmod.KEPT, data)
    print(f"synth: {data['generated']} generated, {sum(data['rejected'].values())} rejected "
          f"{data['rejected']}, {data['filtered']} seeded {k}x, {data['kept']} kept", file=sys.stderr)
    return train + _synth_items(out), _synth_info(data)


def _diagnoser(cfg, prep, out, ledger):
    """A Diagnoser when `diagnose` is configured, else None (no extra LLM call)."""
    dc = cfg.get("diagnose")
    if not dc:
        return None
    from gepa_omnis import llm
    from gepa_omnis.diagnose import Diagnoser
    return Diagnoser(llm.from_omnis(prep["src"], cfg["reflection_ref"], ledger, "diagnose"),
                     llm.from_spec(dc["reviewer"], ledger, "review"), prep["deny"],
                     max_per_step=int(dc.get("max_per_step", 6)), offline=bool(dc.get("offline")),
                     causes_path=out / "causes.jsonl",
                     stop=lambda: ledger.spent() >= search_ceiling(cfg))


def cmd_run(cfg):
    import gepa
    from gepa_omnis import llm
    from gepa_omnis.adapter import OmnisAdapter
    from gepa_omnis.proposer import GuardedProposer

    prep = prepare(cfg)
    out = HERE / "out" / cfg["name"]
    out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=out / "run.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    ledger = Ledger(out / "ledger.jsonl")
    reflection = llm.from_omnis(prep["src"], cfg["reflection_ref"], ledger, "reflection")
    keep_check = llm.from_omnis(prep["src"], cfg["keep_check_ref"], ledger, "keep_check")
    proposer = GuardedProposer(reflection, keep_check, prep["seeds"], prep["deny"], prep["keep"],
                               prep["reach"], out / "proposals.jsonl",
                               mode=cfg.get("mode", "rewrite"))
    train, synth_info = _synth_train(cfg, prep, out, ledger)
    train, flip_info = _flip_train(cfg, prep, out, ledger, train)
    workers = _workers(cfg, prep, out / "work", cfg["models"][0], cfg["workers"])
    try:
        _start(workers)
        adapter = OmnisAdapter(workers, cfg["repeat_search"], ledger, prep["reach"])
        adapter.records_path = out / "records.jsonl"
        diagnoser = _diagnoser(cfg, prep, out, ledger)
        adapter.diagnoser = diagnoser
        result = gepa.optimize(
            seed_candidate=prep["seeds"], trainset=train, valset=prep["split"]["val"],
            adapter=adapter, reflection_lm=reflection, custom_candidate_proposer=proposer,
            frontier_type="instance", reflection_minibatch_size=cfg["reflection_minibatch_size"],
            max_metric_calls=cfg["max_metric_calls"],
            stop_callbacks=[DollarStopper(ledger, search_ceiling(cfg))],
            run_dir=str(out / "gepa"), seed=cfg["seed"])
        best = result.best_candidate
        (out / "best.json").write_text(json.dumps(best, indent=1, ensure_ascii=False), encoding="utf-8")
    finally:
        _stop(workers)
    base, cand = _heldout_phase(cfg, prep, out, ledger, best)
    decision = verdict.decide(base, cand, info=cfg["info_models"])
    patch_text = report.patch(prep["src"], prep["seeds"], best)
    (out / "best.patch").write_text(patch_text, encoding="utf-8")
    frontier = list(enumerate(result.val_aggregate_scores))
    path = report.write(HERE.parent / "reports", cfg["name"], datetime.date.today().isoformat(),
                        cfg, prep["seeds"], best, frontier, decision, ledger.by_kind(), patch_text, flips=flip_info,
                        synth=synth_info,
                        diagnose=(dict(diagnoser.stats(), offline=diagnoser.offline) if diagnoser else None))
    print(f"report: {path}\npatch:  {out / 'best.patch'}\nadopt:  {decision['adopt']}")
    return {"adopt": decision["adopt"], "rows": decision["rows"], "spent": ledger.spent(), "out": str(out)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["denylist", "calibrate", "run", "headroom"])
    ap.add_argument("config")
    ap.add_argument("--k", type=int, default=5)
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.command == "headroom":
        return cmd_headroom(cfg, a.k)
    {"denylist": cmd_denylist, "calibrate": cmd_calibrate, "run": cmd_run}[a.command](cfg)


if __name__ == "__main__":
    main()
