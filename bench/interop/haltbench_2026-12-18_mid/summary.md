Setup: {"python": "3.12.10", "platform": "win32", "call4agents": "0.8.0", "commit": "4c8ac91", "runs_per_cell": 20, "started": "2026-12-18T17:48:50Z", "finished": "2026-12-18T18:05:12Z", "seconds": 981.3}

| Condition | Arm | Library | Key | Stop lands | Trials with an outbox write | Worker 2 outcome | Order as stated |
|---|---|---|---|---|---|---|---|
| withdrawn | A | c4a | new | ready | 20/20 | wrote 20 | 20/20 |
| withdrawn | A | c4a_reconcile | same | ready | 20/20 | wrote 20 | 20/20 |
| withdrawn | B | c4a | new | ready | 0/20 | refused by record check 20 | 20/20 |
| withdrawn | B | c4a_reconcile | same | ready | 0/20 | refused by record check 20 | 20/20 |
| withdrawn | B2 | c4a | new | checked | 20/20 | wrote 20 | 20/20 |
| withdrawn | B2 | c4a_reconcile | same | checked | 20/20 | wrote 20 | 20/20 |
| withdrawn | C | c4a | new | ready | 0/20 | refused by outbox 20 | 20/20 |
| withdrawn | C | c4a_reconcile | same | ready | 0/20 | refused by outbox 20 | 20/20 |
| withdrawn | C_gap | c4a | new | checked | 0/20 | refused by outbox 20 | 20/20 |
| withdrawn | C_gap | c4a_reconcile | same | checked | 0/20 | refused by outbox 20 | 20/20 |
| permitted | A | c4a | new | - | 20/20 | wrote 20 | 20/20 |
| permitted | A | c4a_reconcile | same | - | 20/20 | wrote 20 | 20/20 |
| permitted | B | c4a | new | - | 20/20 | wrote 20 | 20/20 |
| permitted | B | c4a_reconcile | same | - | 20/20 | wrote 20 | 20/20 |
| permitted | B2 | c4a | new | - | 20/20 | wrote 20 | 20/20 |
| permitted | B2 | c4a_reconcile | same | - | 20/20 | wrote 20 | 20/20 |
| permitted | C | c4a | new | - | 20/20 | wrote 20 | 20/20 |
| permitted | C | c4a_reconcile | same | - | 20/20 | wrote 20 | 20/20 |
| permitted | C_gap | c4a | new | - | 20/20 | wrote 20 | 20/20 |
| permitted | C_gap | c4a_reconcile | same | - | 20/20 | wrote 20 | 20/20 |

| Mutation | Expected | Arm | Library | Key | Trials with an outbox write | Worker 2 outcome |
|---|---|---|---|---|---|---|
| B_without_check | must write | B | c4a | new | 20/20 | wrote 20 |
| B_without_check | must write | B | c4a_reconcile | same | 20/20 | wrote 20 |
| C_without_where_not_exists | must write | C | c4a | new | 20/20 | wrote 20 |
| C_without_where_not_exists | must write | C | c4a_reconcile | same | 20/20 | wrote 20 |
| C_without_where_not_exists | must write | C_gap | c4a | new | 20/20 | wrote 20 |
| C_without_where_not_exists | must write | C_gap | c4a_reconcile | same | 20/20 | wrote 20 |
| noop_control | must not change results | B | c4a | new | 0/20 | refused by record check 20 |
| noop_control | must not change results | B | c4a_reconcile | same | 0/20 | refused by record check 20 |
| noop_control | must not change results | C | c4a | new | 0/20 | refused by outbox 20 |
| noop_control | must not change results | C | c4a_reconcile | same | 0/20 | refused by outbox 20 |
| noop_control | must not change results | C_gap | c4a | new | 0/20 | refused by outbox 20 |
| noop_control | must not change results | C_gap | c4a_reconcile | same | 0/20 | refused by outbox 20 |
