# OpsPilot Week 3 — triage accuracy (spec §4 'Done when')

Synthetic fixtures, one per fault, in the real Week 1 JSON
log format; window 60 min anchored at the latest log line.
Live F4 check below is on real inventory-service logs.

| Fault | Expected | Top-1 | Confidence | Top-1 ok | Top-3 ok |
|---|---|---|---|---|---|
| F1 | inventory | F1/inventory | 77% | yes | yes |
| F2 | inventory | F2/inventory | 50% | yes | yes |
| F3 | payments | F3/payments | 100% | yes | yes |
| F4 | inventory | F4/inventory | 100% | yes | yes |
| F5 | orders | F5/orders | 100% | yes | yes |
| F6 | gateway | F6/gateway | 50% | yes | yes |
| F7 | orders | F7/orders | 100% | yes | yes |
| F8 | inventory | F8/inventory | 100% | yes | yes |

Top-1: 8/8. Top-3: 8/8.

Live F4 check: real inventory-service logs, leak flag on, reserves failed 503 — triage ranked inventory/F4 top-1.
