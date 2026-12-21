# GEPA run `rayo-coding-+rule-r1` — 2026-12-21

Components: instruction:coder. Models: verda-ds, premium (search on verda-ds).

Spend: $3.26 (eval $2.83, reflection $0.43).

## Held-out verdict

Adopt: **yes** — no (agent, model) below the baseline's 90 % interval and at least one above it.

| agent | model | baseline | 90 % interval | candidate | verdict |
|---|---|---|---|---|---|
| coder | premium | 0.911 | 0.867–0.956 | 1.0 | info |
| coder | verda-ds | 0.667 | 0.578–0.756 | 0.889 | better |

## Validation scores of the candidates

| candidate | val score |
|---|---|
| 0 | 0.600 |
| 1 | 0.800 |
| 2 | 0.700 |
| 3 | 1.000 |
| 4 | 1.000 |
| 5 | 0.900 |
| 6 | 0.900 |
| 7 | 1.000 |

## Best texts against the seed

### instruction:coder

```diff
--- seed
+++ best
@@ -173,3 +173,6 @@
 
 If a request is ambiguous in a way that changes what you'd build, ask a focused
 question before doing large work. Otherwise, proceed.
+When a teammate's reply is empty, still "pending", or off-topic, re-ask it at most once with a reworded question, and if that also fails, verify directly with your own tools or report the gap, because repeating the same request burns budget without producing an answer while accepting a single useless reply leaves the question unresearched.
+When asked for an external library's API or default values, send Docs at least one precise question even if you suspect the library is not real, and if no authoritative source confirms it, report the requested signature and defaults as unverified and say what you could not find, rather than asserting the library does not exist or supplying remembered values.
+When a task needs answers that don't depend on each other, such as a codebase lookup and an external documentation lookup, send all of those teammate calls together in a single turn instead of one after another, because sequential dispatch wastes time and skips the parallelism the team is there for.
```

## Patch

Apply by hand after review (never automatic):

```diff
--- a/registry/agents/coder/instruction.md
+++ b/registry/agents/coder/instruction.md
@@ -173,3 +173,6 @@
 
 If a request is ambiguous in a way that changes what you'd build, ask a focused
 question before doing large work. Otherwise, proceed.
+When a teammate's reply is empty, still "pending", or off-topic, re-ask it at most once with a reworded question, and if that also fails, verify directly with your own tools or report the gap, because repeating the same request burns budget without producing an answer while accepting a single useless reply leaves the question unresearched.
+When asked for an external library's API or default values, send Docs at least one precise question even if you suspect the library is not real, and if no authoritative source confirms it, report the requested signature and defaults as unverified and say what you could not find, rather than asserting the library does not exist or supplying remembered values.
+When a task needs answers that don't depend on each other, such as a codebase lookup and an external documentation lookup, send all of those teammate calls together in a single turn instead of one after another, because sequential dispatch wastes time and skips the parallelism the team is there for.
```
