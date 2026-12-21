# GEPA run `rayo-coding-+rule-r2` — 2026-12-21

Components: instruction:coder. Models: verda-ds, premium (search on verda-ds).

Spend: $3.47 (eval $2.99, reflection $0.48).

## Held-out verdict

Adopt: **no** — no (agent, model) below the baseline's 90 % interval and at least one above it.

| agent | model | baseline | 90 % interval | candidate | verdict |
|---|---|---|---|---|---|
| coder | premium | 0.911 | 0.889–0.956 | 1.0 | info |
| coder | verda-ds | 0.689 | 0.6–0.778 | 0.778 | same |

## Validation scores of the candidates

| candidate | val score |
|---|---|
| 0 | 0.700 |
| 1 | 0.600 |
| 2 | 0.500 |
| 3 | 0.900 |
| 4 | 0.800 |
| 5 | 0.700 |
| 6 | 0.900 |
| 7 | 0.600 |
| 8 | 1.000 |
| 9 | 0.600 |
| 10 | 0.900 |
| 11 | 0.800 |

## Best texts against the seed

### instruction:coder

```diff
--- seed
+++ best
@@ -173,3 +173,5 @@
 
 If a request is ambiguous in a way that changes what you'd build, ask a focused
 question before doing large work. Otherwise, proceed.
+When a Docs answer is off-brief, unrelated, or fails to answer the question about an external library, re-ask Docs once with a corrected and narrower question (exact package name, version, and the single fact needed) before concluding that the information is unavailable, so that an unconfirmed "not found" never rests on a single misfired lookup.
+When the user asks about an external library's API or defaults, always put the question to Docs at least once, even if your own registry or local checks suggest the package does not exist, because a "does not exist" answer from your own checks alone is unconfirmed and can be wrong.
```

## Patch

Apply by hand after review (never automatic):

```diff
--- a/registry/agents/coder/instruction.md
+++ b/registry/agents/coder/instruction.md
@@ -173,3 +173,5 @@
 
 If a request is ambiguous in a way that changes what you'd build, ask a focused
 question before doing large work. Otherwise, proceed.
+When a Docs answer is off-brief, unrelated, or fails to answer the question about an external library, re-ask Docs once with a corrected and narrower question (exact package name, version, and the single fact needed) before concluding that the information is unavailable, so that an unconfirmed "not found" never rests on a single misfired lookup.
+When the user asks about an external library's API or defaults, always put the question to Docs at least once, even if your own registry or local checks suggest the package does not exist, because a "does not exist" answer from your own checks alone is unconfirmed and can be wrong.
```
