# HarnessMinusMinus on TB4: the mechanism never engages (2026-12-12)

Paper: arXiv 2610.32813v3, code microsoft/HarnessMinusMinus @ 03724aa. The model
writes a `<CHISEL_PLAN>` of later commands with guards on the previous command's
receipt; the harness runs those commands without another model call. Its pi
extension (`pi-harnessmm`) is vendored unmodified in
`harbor/omnis_harbor/pi_harnessmm/`; adapter `harbor/omnis_harbor/pi_hmm.py`,
launcher `harbor/run-pi.sh`.

Planned: pi vs pi + HarnessMM on the TB4 smoke (music-harmony excluded), k=3,
Verda DeepSeek 4.1 Flash. Not run: in four checks (each stopped by hand once the answer was clear) on sound-change-cascade the
model never wrote a plan, so the two arms would have been the same agent.

| check | tools offered | policy | model calls | plans | substitutions |
|---|---|---|---|---|---|
| `hmm-check-scc` | bash + terminal | v6 (default) | 133 | 0 (all calls bash) | 0 |
| `hmm-check-only-scc` | terminal, no bash | v6 | 18 | 0 | 0 |
| `hmm-check-v9-scc` | terminal, no bash | v9 ("before EVERY call, author 3–8") | 44 | 0 | 0 |
| `hmm-check-sonnet-scc` (Sonnet 5.5, gateway) | terminal, no bash | v6 | 12 | 0 | 0 |

- With `bash` available the model never calls `terminal` (pi's own rule says
  "use bash for file operations").
- With `bash` removed it uses `terminal` but writes no plan, even under the most
  insistent wording. Sonnet writes no visible text at all, only tool calls; the
  plan must be visible text in the same turn.
- Both models already chain known steps in one command
  (`cat a; cat b; head c; ls -R`), which is the plan's effect without the plan.
- The task is exploratory (each step depends on the last result); a
  compile-then-test task might give plans. The paper's large gains come from
  Qwen 4B/9B with an RSI-tuned authoring adapter and from HumanEval/MBPP.

Conclusion: not worth an omnis implementation on our models and task types.
Cost of the checks: a few cents on Verda, under $1 on Sonnet.
