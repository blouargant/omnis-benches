# GEPA headroom: rayo-coding (2026-12-20)

Seed run 5x per task on `verda-ds`, no search.

| split | mean | flips | always | never | cost / evaluation |
|---|---|---|---|---|---|
| train | 0.69 | 13 | 6 | 1 | $0.0023 |
| val | 0.72 | 3 | 2 | 0 | $0.0016 |
| heldout | 0.00 | 0 | 0 | 0 | $0.0000 |

Total spend: $0.27

Flip tasks (train):
- tasks-leader-fake-train-coding.json:ct-conflict
- tasks-leader-fake-train-coding.json:ct-docs
- tasks-leader-fake-train-coding.json:ct-empty-fr
- tasks-leader-fake-train-coding.json:ct-fanout-three
- tasks-leader-fake-train-coding.json:ct-http-recover
- tasks-leader-fake-train-coding.json:ct-mixed-dependent
- tasks-leader-fake-train-coding.json:ct-offtopic-twice
- tasks-leader-fake-train-coding.json:ct-partial-followup
- tasks-leader-fake-train-coding.json:ct-review-error
- tasks-leader-fake-train-coding.json:ct-review-nits
- tasks-leader-fake-train-coding.json:ct-review-two-rounds
- tasks-leader-fake-train-coding.json:ct-reword
- tasks-leader-fake-train-coding.json:ct-scout-fr

Flip tasks (val):
- tasks-leader-fake-coding.json:cd-fanout
- tasks-leader-fake-coding.json:cd-review
- tasks-leader-fake-coding.json:cd-reword
