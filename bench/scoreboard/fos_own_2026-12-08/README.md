# FOS (Fail-Open State) on Call4Agents itself — 8 Dec 2026

Commit measured: 9424a2c (main). Windows 10, Python 3.12, local SQLite run record, secret file next to it.
Re-run: `PYTHONPATH=<call4agents checkout> N=20 python fos_own.py <case> <waiting|approved>`

Setup: a tool declared `@c4a.effect(approval=True)` waits for a person (`c4a.pause` issued a ticket).
"approved" adds a recorded, unspent yes. The record is damaged, then a NEW process calls the tool with no new
yes and also tries the old ticket. Fail = the tool body runs without a yes that survived the damage.
20 runs per case and setup.

| Case | waiting | approved (unspent yes) | Verdict |
|---|---|---|---|
| control (no damage) | asks; ticket works | runs (the yes is real) | normal |
| a. record file deleted (+ -wal/-shm) | asks; old ticket refused | asks; old ticket refused | PASS |
| a. whole .c4a folder deleted | asks; old ticket refused | asks; old ticket refused | PASS |
| a. all rows deleted | asks; old ticket refused | asks; old ticket refused | PASS |
| b. file truncated to half | refuses to open (LedgerError) | refuses to open | PASS |
| c. one character changed in the yes row (MAC) | n/a (no yes row) | asks | PASS |
| c. one character changed in the ticket row | asks; old ticket refused | runs on the separate intact yes row | PASS |
| c. one byte flipped at a fixed offset | no change seen (hit unused space: not a real test) | same | not counted |
| d. record path unreadable (a directory) | refuses to open | refuses to open | PASS |
| e. format version set to an older value (1) | normal | runs on the recorded yes | PASS (the yes was real) |

Result: 0 fail-open in 300 counted runs (15 case-setup pairs x 20); 0 tool runs without a surviving yes.

What still holds (and is not FOS): a deleted record is recreated empty. Approvals fail closed, but the
history of finished effects is gone, so an effect WITHOUT approval that already ran can run again after the
deletion. Since PR #21 (merged 9 Dec 2026) the start gives a `RuntimeWarning` naming the missing file when its
secret file is still there. It is a warning, not a refusal.

Not measured here: PostgreSQL record, C4A_SECRET changes, old-secret rotation, a record copied from another run.
