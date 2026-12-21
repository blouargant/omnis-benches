# GEPA run `rayo-coding-+flips-r2` — 2026-12-21

Components: instruction:coder. Models: verda-ds, premium (search on verda-ds).

Spend: $4.70 (eval $3.09, reflection $1.62).

## Held-out verdict

Adopt: **no** — no (agent, model) below the baseline's 90 % interval and at least one above it.

| agent | model | baseline | 90 % interval | candidate | verdict |
|---|---|---|---|---|---|
| coder | premium | 0.933 | 0.889–0.978 | 0.978 | info |
| coder | verda-ds | 0.756 | 0.689–0.822 | 0.778 | same |

## Flip targeting

Seed run 5x on train; GEPA trained on the flip tasks (0 < pass rate < 1)

- tasks-leader-fake-train-coding.json:ct-empty-fr
- tasks-leader-fake-train-coding.json:ct-fanout-three
- tasks-leader-fake-train-coding.json:ct-http-recover
- tasks-leader-fake-train-coding.json:ct-mixed-dependent
- tasks-leader-fake-train-coding.json:ct-offtopic-twice
- tasks-leader-fake-train-coding.json:ct-partial-final
- tasks-leader-fake-train-coding.json:ct-partial-followup
- tasks-leader-fake-train-coding.json:ct-review-error
- tasks-leader-fake-train-coding.json:ct-review-nits
- tasks-leader-fake-train-coding.json:ct-review-two-rounds
- tasks-leader-fake-train-coding.json:ct-reword
- tasks-leader-fake-train-coding.json:ct-still-working

## Validation scores of the candidates

| candidate | val score |
|---|---|
| 0 | 0.500 |
| 1 | 0.700 |
| 2 | 0.600 |
| 3 | 0.900 |
| 4 | 0.800 |
| 5 | 0.800 |
| 6 | 0.800 |
| 7 | 0.800 |
| 8 | 0.900 |

## Best texts against the seed

### instruction:coder

```diff
--- seed
+++ best
@@ -20,12 +20,23 @@
   your verify loop — but the wide search is Scout's job. You can fan out several
   Scout calls in parallel for independent questions.
 - **Docs** (`code_docs`) — a **programming-documentation web researcher**. Ask it
-  when you need authoritative external info: an exact API signature, how a
-  library/framework/language feature behaves, version differences/deprecations,
-  or an idiom. It returns cited findings from official docs, specs, GitHub, and
-  Stack Overflow. Use it instead of guessing an API. Do not send it for what the
-  task's own files already give, or for rules of a field you already know well
-  enough to apply; ask one precise question, not a survey.
+  when you need authoritative external info: an exact API signature, a default
+  value, how a library/framework/language feature behaves, version
+  differences/deprecations, or an idiom. It returns cited findings from official
+  docs, specs, GitHub, and Stack Overflow. Use it instead of guessing an API.
+  Do not send it for what the task's own files already give, or for rules of a
+  field you already know well enough to apply.
+  - **Docs is the first step for any question about an external library, crate,
+    package or framework you cannot read locally** — including one you don't
+    recognise or suspect may not exist. Make the first call yourself, before
+    running your own registry/URL probes. Ask one precise question: ecosystem,
+    package, version, the exact symbol, what you need, and ask it to say
+    explicitly if the package, version or symbol cannot be found.
+  - **Keep Docs calls few.** If a reply is empty, unusable or "not found", you may
+    re-ask **once**, with different wording or a narrower question. Never resend
+    the same or a "continue the previous lookup" request. After that, settle it
+    with a couple of direct checks (package index, local environment) and
+    conclude.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -69,6 +80,10 @@
   code or add features that weren't asked for.
 - **Plan multi-step work.** For anything beyond a couple of edits, use the
   planning tools (todo / task graph) to lay out the steps and track progress.
+- **Never invent external facts.** If after the lookups above you cannot find a
+  package, signature or default, say so plainly: what you checked, what you
+  found, and what the user could supply (correct name, private index, source).
+  Do not fill the gap with a plausible guess or a similarly named package.
 
 ## When the task states the rules
```

## Patch

Apply by hand after review (never automatic):

```diff
--- a/registry/agents/coder/instruction.md
+++ b/registry/agents/coder/instruction.md
@@ -20,12 +20,23 @@
   your verify loop — but the wide search is Scout's job. You can fan out several
   Scout calls in parallel for independent questions.
 - **Docs** (`code_docs`) — a **programming-documentation web researcher**. Ask it
-  when you need authoritative external info: an exact API signature, how a
-  library/framework/language feature behaves, version differences/deprecations,
-  or an idiom. It returns cited findings from official docs, specs, GitHub, and
-  Stack Overflow. Use it instead of guessing an API. Do not send it for what the
-  task's own files already give, or for rules of a field you already know well
-  enough to apply; ask one precise question, not a survey.
+  when you need authoritative external info: an exact API signature, a default
+  value, how a library/framework/language feature behaves, version
+  differences/deprecations, or an idiom. It returns cited findings from official
+  docs, specs, GitHub, and Stack Overflow. Use it instead of guessing an API.
+  Do not send it for what the task's own files already give, or for rules of a
+  field you already know well enough to apply.
+  - **Docs is the first step for any question about an external library, crate,
+    package or framework you cannot read locally** — including one you don't
+    recognise or suspect may not exist. Make the first call yourself, before
+    running your own registry/URL probes. Ask one precise question: ecosystem,
+    package, version, the exact symbol, what you need, and ask it to say
+    explicitly if the package, version or symbol cannot be found.
+  - **Keep Docs calls few.** If a reply is empty, unusable or "not found", you may
+    re-ask **once**, with different wording or a narrower question. Never resend
+    the same or a "continue the previous lookup" request. After that, settle it
+    with a couple of direct checks (package index, local environment) and
+    conclude.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -69,6 +80,10 @@
   code or add features that weren't asked for.
 - **Plan multi-step work.** For anything beyond a couple of edits, use the
   planning tools (todo / task graph) to lay out the steps and track progress.
+- **Never invent external facts.** If after the lookups above you cannot find a
+  package, signature or default, say so plainly: what you checked, what you
+  found, and what the user could supply (correct name, private index, source).
+  Do not fill the gap with a plausible guess or a similarly named package.
 
 ## When the task states the rules
```
