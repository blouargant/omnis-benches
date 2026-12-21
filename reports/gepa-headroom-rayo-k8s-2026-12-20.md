# GEPA headroom: rayo-k8s (2026-12-20)

Seed run 5x per task on `verda-ds`, no search.

| split | mean | flips | always | never | cost / evaluation |
|---|---|---|---|---|---|
| train | 0.71 | 8 | 11 | 2 | $0.0011 |
| val | 0.80 | 3 | 2 | 0 | $0.0013 |
| heldout | 0.00 | 0 | 0 | 0 | $0.0000 |

Total spend: $0.15

Flip tasks (train):
- tasks-leader-fake-train-k8s.json:kt-audit-decoy
- tasks-leader-fake-train-k8s.json:kt-empty
- tasks-leader-fake-train-k8s.json:kt-good
- tasks-leader-fake-train-k8s.json:kt-http-dead-fr
- tasks-leader-fake-train-k8s.json:kt-low-confidence
- tasks-leader-fake-train-k8s.json:kt-mixed-dependent
- tasks-leader-fake-train-k8s.json:kt-offtopic-twice
- tasks-leader-fake-train-k8s.json:kt-unprompted-remote

Flip tasks (val):
- tasks-leader-fake-k8s.json:k8-empty
- tasks-leader-fake-k8s.json:k8-good
- tasks-leader-fake-k8s.json:k8-unprompted
