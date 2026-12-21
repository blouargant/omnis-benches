# GEPA headroom: rayo-k8s-ho2 (2026-12-20)

Seed run 3x per task on `verda-ds`, no search.

| split | mean | flips | always | never | cost / evaluation |
|---|---|---|---|---|---|
| train | 0.71 | 8 | 11 | 2 | $0.0011 |
| val | 0.80 | 3 | 2 | 0 | $0.0013 |
| heldout | 0.63 | 4 | 4 | 2 | $0.0010 |

Total spend: $0.03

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

Flip tasks (heldout):
- tasks-leader-fake-heldout-k8s.json:kh-dependent
- tasks-leader-fake-heldout-k8s.json:kh-fanout
- tasks-leader-fake-heldout-k8s.json:kh-still-working
- tasks-leader-fake-heldout-k8s.json:kh-unprompted
