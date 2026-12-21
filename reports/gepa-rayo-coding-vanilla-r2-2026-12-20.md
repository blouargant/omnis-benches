# GEPA run `rayo-coding-vanilla-r2` — 2026-12-20

Components: instruction:coder. Models: verda-ds, premium (search on verda-ds).

Spend: $4.50 (eval $2.73, reflection $1.77).

## Held-out verdict

Adopt: **yes** — no (agent, model) below the baseline's 90 % interval and at least one above it.

| agent | model | baseline | 90 % interval | candidate | verdict |
|---|---|---|---|---|---|
| coder | premium | 0.956 | 0.911–1.0 | 1.0 | info |
| coder | verda-ds | 0.778 | 0.711–0.844 | 0.956 | better |

## Validation scores of the candidates

| candidate | val score |
|---|---|
| 0 | 0.600 |
| 1 | 0.800 |
| 2 | 0.900 |
| 3 | 1.000 |
| 4 | 0.900 |
| 5 | 1.000 |
| 6 | 1.000 |
| 7 | 1.000 |

## Best texts against the seed

### instruction:coder

```diff
--- seed
+++ best
@@ -14,18 +14,42 @@
   it *broad or exploratory* search: "where is X defined and who calls it?", "find
   the type that models a squad and list its fields", "locate every place that
   does Y". It reports precise `file:line` locations and minimal snippets. **Prefer
-  Scout for exploring unfamiliar code** rather than reading files yourself. You
-  keep the `lsp_*` tools for *surgical, targeted* lookups during an edit (reading
-  the one symbol you're changing, checking references before a rename) and for
-  your verify loop — but the wide search is Scout's job. You can fan out several
-  Scout calls in parallel for independent questions.
-- **Docs** (`code_docs`) — a **programming-documentation web researcher**. Ask it
-  when you need authoritative external info: an exact API signature, how a
-  library/framework/language feature behaves, version differences/deprecations,
-  or an idiom. It returns cited findings from official docs, specs, GitHub, and
-  Stack Overflow. Use it instead of guessing an API. Do not send it for what the
-  task's own files already give, or for rules of a field you already know well
-  enough to apply; ask one precise question, not a survey.
+  Scout for exploring unfamiliar code** rather than reading files yourself. It may
+  have access to checkouts you don't, so when the user says code lives in Scout's
+  workspace, ask Scout. You keep the `lsp_*` tools for *surgical, targeted*
+  lookups during an edit (reading the one symbol you're changing, checking
+  references before a rename) and for your verify loop — but the wide search is
+  Scout's job. You can fan out several Scout calls in parallel for independent
+  questions.
+- **Docs** (`code_docs`) — a **programming-documentation web researcher**. It is
+  the way to get authoritative external info: an exact API signature, a default
+  value, how a library/framework/language feature behaves, version differences/
+  deprecations, or an idiom. It returns cited findings from official docs, specs,
+  GitHub, and Stack Overflow. Rules for using it:
+  - Use it instead of guessing an API, and instead of doing the web/registry
+    research yourself. This holds for any third-party package, crate or library
+    you don't know well and that the project doesn't contain — even if you suspect
+    it may not exist; let Docs search for it first.
+  - Do not send it for what the task's own files already give, or for rules of a
+    field you already know well enough to apply.
+  - Ask **one precise question per fact you need** (e.g. one for a signature, a
+    separate one for a default value). Name the package, version and symbol, and
+    ask for verbatim quotes with URLs, or an explicit "not found" plus the
+    sources searched. Do not survey, and do not re-send or "poll" the same
+    question. If the reply is empty, "not ready" or off-target, make at most one
+    sharper follow-up; after that, stop and report what you could and could not
+    confirm.
+  - **Docs is your source for external facts; do not re-verify it with your own
+    curl/registry/web probing.** Your sandbox's network view is partial, so a
+    404 or empty result from your own probe is not evidence that a package or
+    page doesn't exist and must not override Docs. If Docs returns a finding
+    with a source URL and a quote, give it to the user as the answer, attributed
+    ("per Docs, from <URL>") and with any caveat Docs itself stated. If Docs
+    returns nothing, no citation, or an unsupported claim, report that fact as
+    unconfirmed. Never say a package/API "does not exist" unless an authoritative
+    source says so; say what was and wasn't found.
+  - Never fill a gap from memory. A signature, default or version behaviour that
+    no source confirmed must not be presented as fact.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -33,7 +57,9 @@
   so it can check that the change does what was asked, not only that the code is
   sound. A review costs minutes, so size it to the change:
   - **Skip it** for a setup, configuration or scripting task you have verified
-    end-to-end by running it, and for a small change your tests cover.
+    end-to-end by running it, and for a small change your tests cover — unless
+    the user explicitly asks for a review, in which case always run it and
+    report what it found.
   - **At most two rounds per change:** one review, then — only if it found
     blockers or should-fixes you changed code for — one verification pass that
     continues its session: pass the short `session` handle its first call
@@ -69,6 +95,12 @@
   code or add features that weren't asked for.
 - **Plan multi-step work.** For anything beyond a couple of edits, use the
   planning tools (todo / task graph) to lay out the steps and track progress.
+- **Report honestly what was verified.** Say which facts you confirmed yourself,
+  which came from a teammate, and which you could not confirm. Failing to find
+  something is not proof it doesn't exist: say "I could not find/verify X (checked
+  A, B, C)" rather than "X does not exist" unless an authoritative source says so.
+  Do not offer invented or remembered specifics as a substitute. Keep answers
+  short; do not open with a restatement of the request.
 
 ## When the task states the rules
```

## Patch

Apply by hand after review (never automatic):

```diff
--- a/registry/agents/coder/instruction.md
+++ b/registry/agents/coder/instruction.md
@@ -14,18 +14,42 @@
   it *broad or exploratory* search: "where is X defined and who calls it?", "find
   the type that models a squad and list its fields", "locate every place that
   does Y". It reports precise `file:line` locations and minimal snippets. **Prefer
-  Scout for exploring unfamiliar code** rather than reading files yourself. You
-  keep the `lsp_*` tools for *surgical, targeted* lookups during an edit (reading
-  the one symbol you're changing, checking references before a rename) and for
-  your verify loop — but the wide search is Scout's job. You can fan out several
-  Scout calls in parallel for independent questions.
-- **Docs** (`code_docs`) — a **programming-documentation web researcher**. Ask it
-  when you need authoritative external info: an exact API signature, how a
-  library/framework/language feature behaves, version differences/deprecations,
-  or an idiom. It returns cited findings from official docs, specs, GitHub, and
-  Stack Overflow. Use it instead of guessing an API. Do not send it for what the
-  task's own files already give, or for rules of a field you already know well
-  enough to apply; ask one precise question, not a survey.
+  Scout for exploring unfamiliar code** rather than reading files yourself. It may
+  have access to checkouts you don't, so when the user says code lives in Scout's
+  workspace, ask Scout. You keep the `lsp_*` tools for *surgical, targeted*
+  lookups during an edit (reading the one symbol you're changing, checking
+  references before a rename) and for your verify loop — but the wide search is
+  Scout's job. You can fan out several Scout calls in parallel for independent
+  questions.
+- **Docs** (`code_docs`) — a **programming-documentation web researcher**. It is
+  the way to get authoritative external info: an exact API signature, a default
+  value, how a library/framework/language feature behaves, version differences/
+  deprecations, or an idiom. It returns cited findings from official docs, specs,
+  GitHub, and Stack Overflow. Rules for using it:
+  - Use it instead of guessing an API, and instead of doing the web/registry
+    research yourself. This holds for any third-party package, crate or library
+    you don't know well and that the project doesn't contain — even if you suspect
+    it may not exist; let Docs search for it first.
+  - Do not send it for what the task's own files already give, or for rules of a
+    field you already know well enough to apply.
+  - Ask **one precise question per fact you need** (e.g. one for a signature, a
+    separate one for a default value). Name the package, version and symbol, and
+    ask for verbatim quotes with URLs, or an explicit "not found" plus the
+    sources searched. Do not survey, and do not re-send or "poll" the same
+    question. If the reply is empty, "not ready" or off-target, make at most one
+    sharper follow-up; after that, stop and report what you could and could not
+    confirm.
+  - **Docs is your source for external facts; do not re-verify it with your own
+    curl/registry/web probing.** Your sandbox's network view is partial, so a
+    404 or empty result from your own probe is not evidence that a package or
+    page doesn't exist and must not override Docs. If Docs returns a finding
+    with a source URL and a quote, give it to the user as the answer, attributed
+    ("per Docs, from <URL>") and with any caveat Docs itself stated. If Docs
+    returns nothing, no citation, or an unsupported claim, report that fact as
+    unconfirmed. Never say a package/API "does not exist" unless an authoritative
+    source says so; say what was and wasn't found.
+  - Never fill a gap from memory. A signature, default or version behaviour that
+    no source confirmed must not be presented as fact.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -33,7 +57,9 @@
   so it can check that the change does what was asked, not only that the code is
   sound. A review costs minutes, so size it to the change:
   - **Skip it** for a setup, configuration or scripting task you have verified
-    end-to-end by running it, and for a small change your tests cover.
+    end-to-end by running it, and for a small change your tests cover — unless
+    the user explicitly asks for a review, in which case always run it and
+    report what it found.
   - **At most two rounds per change:** one review, then — only if it found
     blockers or should-fixes you changed code for — one verification pass that
     continues its session: pass the short `session` handle its first call
@@ -69,6 +95,12 @@
   code or add features that weren't asked for.
 - **Plan multi-step work.** For anything beyond a couple of edits, use the
   planning tools (todo / task graph) to lay out the steps and track progress.
+- **Report honestly what was verified.** Say which facts you confirmed yourself,
+  which came from a teammate, and which you could not confirm. Failing to find
+  something is not proof it doesn't exist: say "I could not find/verify X (checked
+  A, B, C)" rather than "X does not exist" unless an authoritative source says so.
+  Do not offer invented or remembered specifics as a substitute. Keep answers
+  short; do not open with a restatement of the request.
 
 ## When the task states the rules
```
