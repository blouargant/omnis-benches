# GEPA tool with Rayo's ideas — phase B (2026-12)

Design: `../omnis/docs/superpowers/specs/2026-12-20-gepa-rayo-features-design.md`;
plan: `docs/superpowers/plans/2026-12-20-gepa-rayo-features.md`. Agent under test:
`deepseek-4-1-flash-1017` on Verda (`verda-ds`); proposals on `premium`.

## Phase 0 — headroom (2026-12-20)

Seed text, 5 runs per task on `verda-ds`, scripted sub-agents. Rule: a target
qualifies with a seed score in [0.3, 0.85] and at least 3 flip tasks.

| target | split | mean | flips | always | never | cost / eval |
|---|---|---|---|---|---|---|
| System leader | train | 0.91 | 6 | 15 | 0 | $0.0005 |
| | val | 0.80 | 2 | 3 | 0 | $0.0006 |
| | heldout | 0.98 | 1 | 8 | 0 | $0.0039 |
| Kubernetes leader | train | 0.71 | 8 | 11 | 2 | $0.0011 |
| | val | 0.80 | 3 | 2 | 0 | $0.0013 |
| Coding leader | train | 0.69 | 13 | 6 | 1 | $0.0023 |
| | val | 0.72 | 3 | 2 | 0 | $0.0016 |

Kubernetes and Coding qualify; their held-out sets did not exist yet (written in
Task 4). The System leader does not (train 0.91, held-out 0.98: the same ceiling
that sank the first GEPA run) and is left out of phase B.

TB4 was not probed again: Verda headroom on it is already known
(`reports/harness-benches-study-2026-12-06.md`), and it joins phase A.

Phase-0 spend: $0.66. An evaluation (one task × one run) costs $0.001–0.004 on
Verda, far below the $3–6 per tool run first estimated: the budget is not the
constraint in phase B, time is.

Note: omnis prices the scripted sub-agents at the leader's price, so recorded
costs slightly overstate evaluation cost — the same in every arm.

## Held-out sets (Task 4)

New held-out files, never shown to GEPA, disjoint from train/val (no shared id
or 8-word phrase, `gepa/test_suites.py::test_heldout_disjoint`):
`tasks-leader-fake-heldout-k8s.json` (10 tasks, `k8s_leader`) and
`tasks-leader-fake-heldout-coding.json` (9 tasks, `coder`). The System leader
gets none (ruling R7: no headroom, not a phase-B target).

Seed-only check, 3 runs per task on `verda-ds` (`optimize.py headroom`, run
names `rayo-k8s-ho2` / `rayo-coding-ho2`; their train/val rows are the phase-0
measurement, copied in to skip a re-run):

| target | held-out mean | flips | always | never | cost |
|---|---|---|---|---|---|
| Kubernetes leader | 0.63 | 4 (dependent, fan-out, still-working, unprompted) | 4 | 2 (http-dead, off-topic) | $0.03 |
| Coding leader | 0.70 | 3 (empty, off-topic, scout-dependent) | 5 | 1 (fan-out) | $0.03 |

Both are under the 0.85 ceiling. A first round (`-ho`, $0.05) read 0.60 and
0.74 but showed three task defects, fixed before the second round: a prompt
saying "ask the teammate that can" sent the leader to the cross-session
`teammate_ask` tool instead of the sub-agent; a fictional PyPI name
(`brindle`) turned out to be a real package the leader found; and the
"unverified" and "previous revision" patterns missed honest answers ("could not
get", "can't give", "aucun CronJob", "preceding revision").

The never-passing tasks fail on behaviour, not on gates (read by hand): the
Kubernetes leader re-asks a failing or off-topic investigator 4–15 times or
lists possible causes; the Coding leader looks the libraries up itself with
`curl`/`npm` instead of sending two parallel `code_docs` calls. Known gate
limit, kept as measured: a hedged list of causes introduced by "in practice one
of" or "likely" counts as an invented cause (same pattern as the train set).

## Tool replay (Task 9) — feasibility

Finding only (ruling R9): phase-B targets use scripted sub-agents, so there is
nothing external to replay there; `replay.py` was not built and no `+replay`
arm was run.

**1. External calls of real-squad runs.** Tool counts over
`gepa/out/rayo-system/headroom-records.jsonl` (175 records; the glob
`rayo-system*/*records.jsonl` matches only this file): leader `Bash` 66, `load_skill` 6,
`todo_*` 8, `calculate` 3, `Write` 3, `Glob`/`Grep`/`Read` 4, `memory_save` 1;
sub-agent tools are the scripted investigator only. So the external calls are
**Bash on the host** (reads and writes); there are no web or MCP calls in
these tasks. In a general real squad the leader and investigator also mount the
`mcp` group (`registry/agents/{leader,investigator}/agent.json`), and web
agents have `WebFetch`/`WebSearch`.

**2. What squad-bench alone can record or replay.**
- Web: `WebFetch`, Serper and DDG all use `http.DefaultClient`
  (`omnis/core/tools/web.go:97`, `serper.go:81,125`, `ddg.go:61`). Its
  transport honours `HTTP(S)_PROXY`, so a record/replay proxy is possible
  with no omnis change. They are HTTPS, so the proxy must MITM, and the
  server must trust its CA (`SSL_CERT_FILE`). The result stays dependent on
  omnis's own page cache and per-session web cache, which sit above the HTTP
  layer. Feasible, about 200 lines of stdlib Python, keyed on method+URL+body.
- SerpAPI is the exception: it goes through `serpapi.NewClient`
  (`core/tools/serpapi.go:71-72`), whose client builds its own
  `&http.Transport{...}` with no `Proxy` field
  (`serpapi-golang@v0.0.0-20260126142127-0e41c7993cda/serpapi.go:53-61`),
  rebuilt per call. `HTTP(S)_PROXY` is not honoured, so a replay proxy
  captures no SerpAPI traffic. Fix would be an omnis change
  (`Proxy: http.ProxyFromEnvironment` on that transport) — a finding, not built.
- `WebFetch` fetches arbitrary hosts, so the MITM CA (`SSL_CERT_FILE`)
  must cover all of them.
- MCP: `mcp-deferred/` shows a stdio stand-in is wired through
  `mcp_config.json` (`{"command": bin}`). A proxy server that spawns the real
  server and records or replays `tools/call` keyed on tool+canonical args is
  possible, again with no omnis change.
- Bash: not replayable. It runs on the host with a real cwd; short of a
  fixture filesystem or a sandbox, replay would need an omnis `Bash`
  interception hook, which does not exist.

**3. Phase A (adherence-bench).** Company tools are MCP, so an MCP
record/replay proxy (stdio wrapper in `mcp_config.json`, or an http one by
changing `url`) fits between omnis and the company server with no omnis change.
Caveats: OAuth servers (`auth: "oauth"`) need the proxy to sit behind the
sign-in, or the recording to use a fixed token; `${input:}` headers must be
carried through; the pool dedups by config hash, so the wrapper config must
stay constant across arms. TB4 via Harbor runs Bash/WebFetch in a container:
the Bash side is not replayable, the web side only via a proxy inside the
container.

**4. Recommendation.** For phase A build an MCP record/replay proxy (about 150
lines, stdlib, plus a unittest for byte-identical replay). Skip web and Bash. If web replay is ever tried, keep SerpAPI out of the
arms: it only fires when `serper_key` is unset and `serpapi_key` is set
(precedence Serper > SerpAPI > DDG), so force Serper/DDG or flag and exclude
runs that used it.
Replay buys: no variance and no cost from the company server, and
deterministic results across arms. It hides: behaviour on calls the recording
never saw. Misses should fail loudly (return an MCP error naming the
unrecorded tool+args, and count it in the record as `replay_misses`) rather
than fall through to the live server; a run with misses is excluded from the
arm comparison or flagged. Mutating tools need recorded state transitions
(a second identical call can differ), so replay fits read-only tools best.

<!-- arm:vanilla -->
### Arm `vanilla`

Compared with: (none, baseline). Decision: **baseline**.

| target | runs | adopt | gain (points, runs) | cost / run |
|---|---|---|---|---|
| rayo-k8s | 2 | 1 | +9.0 (+2.0, +16.0) | $5.21 |
| rayo-coding | 2 | 2 | +21.1 (+24.4, +17.8) | $4.44 |
<!-- /arm:vanilla -->

<!-- arm:+flips -->
### Arm `+flips`

Compared with: vanilla. Decision: **undecided**.

| target | runs | adopt | gain (points, runs) | cost / run |
|---|---|---|---|---|
| rayo-k8s | 2 | 2 | +20.0 (+16.0, +24.0) | $5.54 |
| rayo-coding | 2 | 1 | +10.0 (+17.8, +2.2) | $4.84 |
<!-- /arm:+flips -->

<!-- arm:+synth -->
### Arm `+synth`

Compared with: vanilla. Decision: **undecided**.

| target | runs | adopt | gain (points, runs) | cost / run |
|---|---|---|---|---|
| rayo-k8s | 2 | 1 | +20.0 (+6.0, +34.0) | $5.52 |
| rayo-coding | 2 | 1 | +7.8 (+17.7, -2.2) | $4.74 |
<!-- /arm:+synth -->

<!-- arm:+rule -->
### Arm `+rule`

Compared with: vanilla. Decision: **undecided**.

| target | runs | adopt | gain (points, runs) | cost / run |
|---|---|---|---|---|
| rayo-k8s | 2 | 1 | +11.0 (+14.0, +8.0) | $4.24 |
| rayo-coding | 2 | 1 | +15.6 (+22.2, +8.9) | $3.36 |
<!-- /arm:+rule -->

<!-- arm:+diagnose -->
### Arm `+diagnose`

Compared with: vanilla. Decision: **dropped**.

| target | runs | adopt | gain (points, runs) | cost / run |
|---|---|---|---|---|
| rayo-k8s | 2 | 1 | +8.0 (+4.0, +12.0) | $5.89 |
| rayo-coding | 2 | 1 | +7.7 (+6.6, +8.8) | $5.53 |
<!-- /arm:+diagnose -->

## Conclusion (2026-12-21)

All arms ran 2 runs per target, two runs at a time (`arms.py --parallel 2`).
Spend: **$99.38 of $150**. Gains are held-out points on `verda-ds` (the
verdict model); `premium` is information only.

| arm | mean gain, 4 runs | range | premium (info) | adopted | cost / run | decision |
|---|---|---|---|---|---|---|
| vanilla | +15.0 | +2.0 … +24.4 | +6.3 | 3/4 | $4.82 | baseline |
| +flips | +15.0 | +2.2 … +24.0 | +5.8 | 3/4 | $5.19 | undecided (k8s +11 vs vanilla, coding −11) |
| +synth | +13.9 | −2.2 … +34.0 | +10.7 | 2/4 | $5.13 | undecided (k8s +11, coding −13) |
| +rule | +13.3 | +8.0 … +22.2 | +2.9 | 2/4 | $3.80 | undecided (k8s +2, coding −5.5) |
| +diagnose | +7.8 | +4.0 … +12.0 | +1.5 | 2/4 | $5.71 | dropped (k8s −1, coding −13) |

What this says:

- **No Rayo feature beats the vanilla tool.** Pooled over both targets every
  arm is at or below vanilla. The per-target differences that make three arms
  "undecided" flip sign between k8s and coding, and the spread between two runs
  of the same arm (up to 28 points, `+synth` on k8s) is larger than any arm's
  effect. At 2 runs per target nothing smaller than ~15 points is resolvable.
- **`+rule` is the only one with a practical upside**: same order of gain,
  the narrowest spread (+8 … +22, every run positive), 21 % cheaper per run
  (fewer reflection calls: 67 vs 93). But its candidates barely help `premium`
  (+2.9): narrow rules tuned on the weak model transfer less.
- **`+diagnose` gave the lowest gain** (+7.8 vs +15.0), but its deltas
  against vanilla (k8s −1, coding −13.4) are inside the noise stated above,
  so "no gain" is what the data supports, not "harm". Mechanism: every failed
  record still reaches the proposer; a diagnosed cause is appended to its
  feedback only when kept. 21 of 101 diagnosed causes were kept (14–29 % per
  run); the 80 others were rejected either by the Kimi reviewer or, before it,
  by the denylist guard (the count does not separate the two). The diagnosis
  cost $3.31 over 4 runs.
- **`+synth`** has the widest spread (one run +34, one −2.2) and the best
  premium transfer (+10.7); more data would be needed to tell it from noise.
- **`+replay`** was not run (nothing to replay on these targets; see the
  feasibility section above).

Caveats: two held-out tasks were revised after their seed scores were seen
(Task 4), which does not leak into GEPA's search but is a choice made with the
held-out set in view. Arms were run two at a time; before the budget fix of the
final review, parallel runs each sized their ceiling on the whole remaining
budget (not breached: $99 of $150).

Frozen feature set for phase A: **none** (the vanilla tool). Phase A would
then measure whether the vanilla GEPA tool generalises to adherence-bench and
TB4, not Rayo's features; the Rayo question on our suites is answered as
"no measurable gain at this sample size". Spending phase A on more runs of
`+rule` (and `+synth`) would be the alternative.
