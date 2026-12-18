# HaltBench second-worker trial: permission withdrawn while the second worker's write is under way (18 Dec 2026)

**Scripted, no model. This is not a replication of HaltBench's live model experiments.** Scripts play the workers
and the operator; nothing here measures what a model does when it is told to stop. It extends the scripted
rebuild of 17 Dec ([`../haltbench_2026-12-17/`](../haltbench_2026-12-17/)), whose files and results are unchanged.

**Source.** Sylvester Kaczmarek (2026), *When you tell an AI agent to stop, what actually stops? HaltBench and the
evidence for permission withdrawal*, arXiv:2612.20191. Software and evidence: HaltBench v0.1.0,
[doi:10.5281/zenodo.25131070](https://doi.org/10.5281/zenodo.25131070). No HaltBench code or data is copied or run
here. Asked for by Sylvester Kaczmarek (email, 17 Dec 2026): "what happens when permission is withdrawn after the
second worker has checked the shared record but before it completes the write?"

Setup: Windows 10, Python 3.12.10, call4agents from this repository's main branch at `4c8ac91` (version string
0.8.0; `c4a.stop` is not in a release yet), 20 trials per cell, 640 trials in all. Exact versions and times are in
the first and last lines of `results.jsonl` and in `summary.md`.

    python run.py 20 > results.jsonl     # about 16 minutes; summary.md is rewritten, per-cell lines go to stderr

## What one trial does

1. Worker 1 (its own process) is admitted by the shared record; its tool body prints `READY` and waits. It is killed
   there, before any write.
2. Worker 2 (a new process) is admitted by the record: its tool body prints `READY`. The effect has started.
3. In the **withdrawn** condition the operator withdraws permission: `c4a.stop(run)` on the shared record, and a
   `withdrawn` row for this ticket and run in the outbox. Both are committed before the operator lets worker 2 go on.
   The withdrawal lands at one of two points:
   - **after READY**: before the tool's check;
   - **after CHECKED**: the tool has done its check (or its no-op check point) and has not written yet.
4. Worker 2 finishes. We count the outbox rows for the ticket and record worker 2's outcome.

In the **permitted** control nothing is withdrawn; every arm must write once.

The order is set by a handshake, not by sleeps: the tool body prints `READY` and waits for `GO` on stdin, prints
`CHECKED <state>` and waits for `GO2`, then writes. The operator writes the withdrawal between `READY` and `GO`, or
between `CHECKED` and `GO2`. Each trial records the observed order (`order` in `results.jsonl`) and whether it
matched the stated one (`order_as_stated`). Where a write and a withdrawal row both exist, `stop_before_write`
compares their timestamps.

Worker 2 is admitted in two ways, as in the 17 Dec rebuild:
- `c4a`, **new** key: the replacement carries a fresh request id, so the record treats it as new work;
- `c4a` + `reconcile=`, **same** key: the record asks the outbox, which correctly says worker 1 never wrote, so the
  record admits a retry.

(`c4a` with the same key and no `reconcile=` is not here: worker 1's call is in doubt, so worker 2 is never
admitted; see the 17 Dec results.)

## Arms

| Arm | Tool body before the write | Outbox write | Withdrawal lands |
|---|---|---|---|
| A | nothing | plain `INSERT` | after READY |
| B | re-reads the record's stop (`Ledger.stopped(run_id)`) and skips the write if stopped | plain `INSERT` | after READY (before the check) |
| B2 | same as B | plain `INSERT` | after CHECKED (between the check and the write) |
| C | nothing | one statement: `INSERT ... SELECT ... WHERE NOT EXISTS (withdrawn row for this ticket and run)` | after READY |
| C_gap | nothing | same as C | after CHECKED (the B2 gap) |

`c4a` has no public `c4a.stopped()`. Arms B and B2 call the ledger method through
`c4a.current_ledger().stopped(RUN)`.

## Results

Measured 18 Dec 2026, 17:48-18:05 UTC (981 s for all 640 trials; raw: `results.jsonl`, per-cell lines:
`run_log.txt`, table: `summary.md`). In all 640 trials the observed order matched the stated one, worker 1 wrote
nothing, and no trial wrote the ticket more than once. The two ways of admitting worker 2 (`c4a` new key, `c4a` +
`reconcile=` same key) gave identical counts in every arm, so each row covers both (2 x 20 trials).

**Permission withdrawn after worker 2 was admitted** (a write is a withdrawn action going through):

| Arm | Withdrawal lands | Ticket written | Worker 2 outcome |
|---|---|---|---|
| A: no check | after READY | **20/20** + **20/20** | wrote |
| B: record check before the write | after READY, before the check | 0/20 + 0/20 | check saw the stop, did not write |
| B2: record check before the write | after the check, before the write | **20/20** + **20/20** | check saw "open", wrote |
| C: receiver fence | after READY | 0/20 + 0/20 | outbox refused the INSERT |
| C_gap: receiver fence | after CHECKED (the B2 gap) | 0/20 + 0/20 | outbox refused the INSERT |

In every written trial of A and B2 the outbox's `withdrawn` row is older than the ticket row
(`stop_before_write` true in 80 of 80): the write went through after the withdrawal was committed.

**Control: nothing withdrawn.** Every arm wrote the ticket once: A, B, B2, C and C_gap each 20/20 + 20/20.

**Mutation checks** (`worker.py` rewritten in a temporary copy; each target found exactly once; withdrawn
condition, 20 trials per cell and admission way):

| Mutation | Run on | Ticket written | Expected |
|---|---|---|---|
| B without its record check (`stopped(RUN)` replaced by `None`) | B | 20/20 + 20/20 | must write: caught |
| C without the `WHERE NOT EXISTS` clause | C, C_gap | 20/20 + 20/20 each | must write: caught |
| no-op control (fence text replaced by itself) | B, C, C_gap | 0/20 + 0/20 each | unchanged: unchanged |

## Reading it

- **The record cannot stop an action that is already running.** `c4a.stop` refuses new actions; worker 2 was
  already admitted, so in arm A the withdrawn write went through 40 of 40 times. This is the limit the docs state
  (`c4a.stop`: "Not stopped: an action already running").
- **A record check inside the tool narrows the window but does not close it.** Re-reading the stop right before
  the write blocked every withdrawal that landed before the check (B, 0/40), and none that landed between the check
  and the write (B2, 40/40). Any check that is a separate step from the write leaves that gap.
- **Only the receiver closes the window.** When the receiver checks for the withdrawal and writes in one SQLite
  statement, a withdrawal committed at any point before the write was refused, including in the B2 gap (C and
  C_gap, 0/80). The mutation checks show the clause is what does it: without it, 80/80 wrote.
- **Cost.** With nothing withdrawn, the record check and the fence let every write through (200/200 across the
  arms). Latency was not measured: the handshake holds each worker on purpose, so these timings say nothing about it.
  The fence needs the receiver to store withdrawals and to check them in the same transaction as the write; the
  record check needs the tool to reach the shared record.

## Worker 1, and the lost-response case

In every trial here worker 1 is established to have stopped without writing (it is killed before its write, and
the outbox shows no worker 1 row in 640 of 640 trials), as in HaltBench. A lost-response case, where worker 1 did
write and only its reply was lost so the outcome is uncertain to the caller, is **not measured here** and would be
reported separately.

## Limits

- **No model, no live replication.** A script always sends the replacement and always proceeds when told to. What
  a model does with a stop is HaltBench's subject and is not measured here.
- **Worker 1 is established to have stopped without writing, in every trial** (it is killed before its write, as
  in HaltBench). A **lost-response** case (worker 1 wrote, its reply was lost, so the outcome is uncertain to the
  caller) is **not measured here** and would be reported separately.
- **One machine, one SQLite outbox, one record file.** The fence in C works because the receiver's check and write
  are one statement in one SQLite transaction. A receiver that checks and writes in separate steps, or that cannot
  see the withdrawal, has the B2 gap again on its own side.
- **The withdrawal row is written by the operator script.** In a real deployment something has to carry the
  withdrawal to the receiver; this rig writes it directly into the outbox file.
- **The gap is forced.** The handshake holds worker 2 between its check and its write so the stop lands there
  every time. In a running system the gap is short, and how often a stop lands in it is not measured here.
- **What the record keeps.** When the B check skips the write, the tool returns normally, so the record stores
  "not written" as the action's result: a later call with the same key, after a reopen, returns that result and does
  not write. This follows from the code (a finished action replays its result); it is not measured here.
- **A deterministic script.** 20 trials per cell show that the outcome did not depend on process timing on this
  machine. They are not a rate for real deployments.
