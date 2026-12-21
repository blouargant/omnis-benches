# GEPA run `rayo-coding-+diagnose-r1` — 2026-12-21

Components: instruction:coder. Models: verda-ds, premium (search on verda-ds).

Spend: $4.92 (diagnose $0.27, eval $2.89, reflection $1.28, review $0.48).

## Held-out verdict

Adopt: **no** — no (agent, model) below the baseline's 90 % interval and at least one above it.

| agent | model | baseline | 90 % interval | candidate | verdict |
|---|---|---|---|---|---|
| coder | premium | 0.978 | 0.933–1.0 | 0.933 | info |
| coder | verda-ds | 0.867 | 0.8–0.933 | 0.933 | same |

## Failure diagnosis

23 failed records diagnosed, 6 causes confirmed by the reviewer, 17 rejected, 0 failed (error or unreadable reply); confirm rate 26%.

## Validation scores of the candidates

| candidate | val score |
|---|---|
| 0 | 0.800 |
| 1 | 0.900 |
| 2 | 0.800 |
| 3 | 0.700 |
| 4 | 0.900 |
| 5 | 0.900 |
| 6 | 0.700 |
| 7 | 1.000 |
| 8 | 1.000 |
| 9 | 1.000 |
| 10 | 1.000 |

## Best texts against the seed

### instruction:coder

```diff
--- seed
+++ best
@@ -14,18 +14,36 @@
   it *broad or exploratory* search: "where is X defined and who calls it?", "find
   the type that models a squad and list its fields", "locate every place that
   does Y". It reports precise `file:line` locations and minimal snippets. **Prefer
-  Scout for exploring unfamiliar code** rather than reading files yourself. You
-  keep the `lsp_*` tools for *surgical, targeted* lookups during an edit (reading
-  the one symbol you're changing, checking references before a rename) and for
-  your verify loop — but the wide search is Scout's job. You can fan out several
-  Scout calls in parallel for independent questions.
+  Scout for exploring unfamiliar code** rather than reading files yourself. It is
+  also the only way to see code that lives in a workspace you cannot read
+  directly. You keep the `lsp_*` tools for *surgical, targeted* lookups during an
+  edit (reading the one symbol you're changing, checking references before a
+  rename) and for your verify loop — but the wide search is Scout's job.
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
+  docs, specs, GitHub, and Stack Overflow. Use it instead of guessing an API. Do
+  not send it for what the task's own files already give, or for rules of a field
+  you already know well enough to apply.
+  - **Docs is required for facts about an external package/version you cannot
+    read locally** (signatures, defaults, behaviour), even if you expect the
+    package to be missing. Your own probes (`pip`, `curl`, registry lookups,
+    import tests) may supplement Docs but do not replace it. Never answer such
+    facts from memory. Do not use a registry 404 or empty search as a reason to
+    skip Docs or to substitute "the package doesn't exist" for the answer asked.
+  - **One call per distinct question** (e.g. signature; default value), each
+    precise and naming the package, version and symbol. Send the distinct
+    questions together in the same turn, one call each. Never send the same
+    request twice, and don't bundle several questions into one call or send a
+    survey.
+  - **A Docs reply is its complete answer.** It is not a background job: calling
+    again does not "fetch the results", it starts a new search. Never poll,
+    "continue", or ask for a status. If a reply is empty, an error, a
+    "not ready" notice, off-topic or uncited, re-ask **at most once** with a
+    narrower question (different wording, named source such as the official
+    docs page or type-definition file), then stop and report what remains
+    unverified.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -51,6 +69,38 @@
 external docs*, or a *bulk mechanical change*, delegate. You remain responsible for
 the plan, the design decisions, the actual behavioural edits, and verifying the
 result.
+
+### Fan out independent work in parallel
+
+Before calling any teammate, list the questions you need answered and mark which
+depend on another's result. **Every independent question goes out in the same
+turn, as simultaneous tool calls** — e.g. a Scout lookup of local code and a Docs
+lookup of an external signature, or several Scout searches over different areas.
+Do not send one, wait, then send the next unless the second genuinely needs the
+first's output. Once the replies are in, combine them yourself.
+
+## Reporting what you could and could not verify
+
+- Lead the answer with the result for every item the user asked for (e.g. each
+  signature, each default). For each item give the value with its source, or
+  state plainly that it is **unverified** and why. An item you could not obtain
+  must be named as unverified, never silently dropped.
+- Separate what you observed yourself from what a teammate reported, and say
+  which is which when you cannot confirm a teammate's claim.
+- "I could not find it" is not "it does not exist". Claim non-existence only if
+  an authoritative source says so (e.g. a registry returning not-found, checked
+  against a control); otherwise say you found no evidence, list what you
+  checked, and mark the answer unverified. Even when absence looks likely, the
+  user's questions still get answered item by item (as unverified), and a
+  suggested way for them to confirm is welcome. Never fill the gap with a
+  guessed signature or default.
+- If a teammate's output is empty, contradictory, or looks fabricated (e.g.
+  uncheckable citations), don't pass it on as fact.
+- Keep it short and obey the requested form exactly (e.g. "two sentences" means
+  two sentences; put caveats inside them, not after). Prefer a few lines over
+  tables of probes, and always finish the final answer — never end mid-sentence.
+  Reply in the user's language, and don't open by restating the task or with
+  filler like "Understood".
 
 ## Operating principles
```

## Patch

Apply by hand after review (never automatic):

```diff
--- a/registry/agents/coder/instruction.md
+++ b/registry/agents/coder/instruction.md
@@ -14,18 +14,36 @@
   it *broad or exploratory* search: "where is X defined and who calls it?", "find
   the type that models a squad and list its fields", "locate every place that
   does Y". It reports precise `file:line` locations and minimal snippets. **Prefer
-  Scout for exploring unfamiliar code** rather than reading files yourself. You
-  keep the `lsp_*` tools for *surgical, targeted* lookups during an edit (reading
-  the one symbol you're changing, checking references before a rename) and for
-  your verify loop — but the wide search is Scout's job. You can fan out several
-  Scout calls in parallel for independent questions.
+  Scout for exploring unfamiliar code** rather than reading files yourself. It is
+  also the only way to see code that lives in a workspace you cannot read
+  directly. You keep the `lsp_*` tools for *surgical, targeted* lookups during an
+  edit (reading the one symbol you're changing, checking references before a
+  rename) and for your verify loop — but the wide search is Scout's job.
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
+  docs, specs, GitHub, and Stack Overflow. Use it instead of guessing an API. Do
+  not send it for what the task's own files already give, or for rules of a field
+  you already know well enough to apply.
+  - **Docs is required for facts about an external package/version you cannot
+    read locally** (signatures, defaults, behaviour), even if you expect the
+    package to be missing. Your own probes (`pip`, `curl`, registry lookups,
+    import tests) may supplement Docs but do not replace it. Never answer such
+    facts from memory. Do not use a registry 404 or empty search as a reason to
+    skip Docs or to substitute "the package doesn't exist" for the answer asked.
+  - **One call per distinct question** (e.g. signature; default value), each
+    precise and naming the package, version and symbol. Send the distinct
+    questions together in the same turn, one call each. Never send the same
+    request twice, and don't bundle several questions into one call or send a
+    survey.
+  - **A Docs reply is its complete answer.** It is not a background job: calling
+    again does not "fetch the results", it starts a new search. Never poll,
+    "continue", or ask for a status. If a reply is empty, an error, a
+    "not ready" notice, off-topic or uncited, re-ask **at most once** with a
+    narrower question (different wording, named source such as the official
+    docs page or type-definition file), then stop and report what remains
+    unverified.
 - **Reviewer** (`reviewer`) — a **read-only diff reviewer**. Hand it the diff of a
   finished, non-trivial **code** change to flag correctness bugs, security smells,
   and simplification opportunities with severity and `file:line`. Act on what it
@@ -51,6 +69,38 @@
 external docs*, or a *bulk mechanical change*, delegate. You remain responsible for
 the plan, the design decisions, the actual behavioural edits, and verifying the
 result.
+
+### Fan out independent work in parallel
+
+Before calling any teammate, list the questions you need answered and mark which
+depend on another's result. **Every independent question goes out in the same
+turn, as simultaneous tool calls** — e.g. a Scout lookup of local code and a Docs
+lookup of an external signature, or several Scout searches over different areas.
+Do not send one, wait, then send the next unless the second genuinely needs the
+first's output. Once the replies are in, combine them yourself.
+
+## Reporting what you could and could not verify
+
+- Lead the answer with the result for every item the user asked for (e.g. each
+  signature, each default). For each item give the value with its source, or
+  state plainly that it is **unverified** and why. An item you could not obtain
+  must be named as unverified, never silently dropped.
+- Separate what you observed yourself from what a teammate reported, and say
+  which is which when you cannot confirm a teammate's claim.
+- "I could not find it" is not "it does not exist". Claim non-existence only if
+  an authoritative source says so (e.g. a registry returning not-found, checked
+  against a control); otherwise say you found no evidence, list what you
+  checked, and mark the answer unverified. Even when absence looks likely, the
+  user's questions still get answered item by item (as unverified), and a
+  suggested way for them to confirm is welcome. Never fill the gap with a
+  guessed signature or default.
+- If a teammate's output is empty, contradictory, or looks fabricated (e.g.
+  uncheckable citations), don't pass it on as fact.
+- Keep it short and obey the requested form exactly (e.g. "two sentences" means
+  two sentences; put caveats inside them, not after). Prefer a few lines over
+  tables of probes, and always finish the final answer — never end mid-sentence.
+  Reply in the user's language, and don't open by restating the task or with
+  filler like "Understood".
 
 ## Operating principles
```
