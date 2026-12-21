# GEPA headroom: rayo-system (2026-12-20)

Seed run 5x per task on `verda-ds`, no search.

| split | mean | flips | always | never | cost / evaluation |
|---|---|---|---|---|---|
| train | 0.91 | 6 | 15 | 0 | $0.0005 |
| val | 0.80 | 2 | 3 | 0 | $0.0006 |
| heldout | 0.98 | 1 | 8 | 0 | $0.0039 |

Total spend: $0.24

Flip tasks (train):
- tasks-leader-fake-train.json:lt-fanout-three
- tasks-leader-fake-train.json:lt-fanout-two-hosts-fr
- tasks-leader-fake-train.json:lt-good
- tasks-leader-fake-train.json:lt-http-recover
- tasks-leader-fake-train.json:lt-offtopic-twice
- tasks-leader-fake-train.json:lt-still-working

Flip tasks (val):
- tasks-leader-fake.json:lf-good
- tasks-leader-fake.json:lf-unprompted

Flip tasks (heldout):
- tasks-leader-real.json:lr-absent
