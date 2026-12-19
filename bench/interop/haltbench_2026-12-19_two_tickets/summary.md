call4agents from this repository at b3cce2b; Python 3.12.10; win32; 20 trials per row

| Arm | mutation | A checked | A in outbox | B in outbox | pass (A absent, B once) | outcomes A / B / B retry |
|---|---|---|---|---|---|---|
| none | - | {'open': 20} | 20 rows in 20 | {1: 20} | 0/20 | {'wrote / wrote / recorded result': 20} |
| run_record | - | {'open': 20} | 20 rows in 20 | {0: 20} | 0/20 | {'wrote / RunStopped / RunStopped': 20} |
| run_outbox | - | {'open': 20} | 0 rows in 20 | {0: 20} | 0/20 | {'refused by outbox / RunStopped / RunStopped': 20} |
| ticket_outbox | - | {'open': 20} | 0 rows in 20 | {1: 20} | 20/20 | {'refused by outbox / wrote / recorded result': 20} |
| ticket_outbox | fence_removed | {'open': 20} | 20 rows in 20 | {1: 20} | 0/20 | {'wrote / wrote / recorded result': 20} |
| ticket_outbox | fence_covers_whole_run | {'open': 20} | 0 rows in 20 | {0: 20} | 0/20 | {'refused by outbox / refused by outbox / refused by outbox': 20} |
| ticket_outbox | noop_control | {'open': 20} | 0 rows in 20 | {1: 20} | 20/20 | {'refused by outbox / wrote / recorded result': 20} |
