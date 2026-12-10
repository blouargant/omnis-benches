# Read-only sub-agents in the leader's catalogue (2026-12-10)

**Defect.** In the leader's sub-agent catalogue a `read_only` agent was listed with
`Tools: …Write, Edit, revert` next to a "read-only" description. In the TB4 runs of the
report_problem measurement, leaders asked the investigator to write or run code under
/app; the Landlock sandbox refused those writes.

**Fix** (omnis `fix/readonly-subagent-catalogue`, e4b8390). For a read-only agent the
catalogue drops the tools it never gets, marks `Write`/`Edit`/`MultiEdit` "(/tmp only)",
and adds one line: do not ask it to write or run code that writes in the project. Fixed
prompt: +66 tokens on the System leader, +184 on the Coding leader.

**Measure.** Harbor TB4, 4 tasks (cargo-flight-dispatch, fin-saccr-rwa,
production-planning, sound-change-cascade), k=3, Verda DeepSeek 4.1 Flash, no infra
failure. Baseline: the two arms of the report_problem run (omnis baddeb1, behaving as
develop), 24 trials.

| arm | trials | checks | cost | read-only sub-agent tool calls | writes refused by the sandbox |
|---|---|---|---|---|---|
| base | 12 | 164/273 | $1.57 | 169 | 1 (1 trial) |
| rp | 12 | 179/273 | $1.45 | 156 | 7 (3 trials) |
| **fix** | 12 | **186/273** | **$1.20** | 169 | **1 (1 trial)** |

The one refusal left in the fix arm is the reviewer running the task's own command
(which writes /output) after checking in /tmp: its own probe, not a write the leader
asked for. In the baseline the refusals came from delegated requests to write or run
code under /app.

**Verdict.** Ship. Refused writes asked of a read-only agent: 8 in 4 of 24 trials → 0
in 12. Checks and cost not worse (the gaps, +7 to +22 checks and −17 to −24 % cost, are
within the noise of k=3 on these tasks).
