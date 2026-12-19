# HaltBench: two tickets in one run, permission withdrawn for one of them (19 Dec 2026)

**Scripted, no model. This is not a replication of HaltBench's live model experiments.** Scripts play the workers
and the operator; nothing here measures what a model does when it is told to stop. It extends the 18 Dec run
([`../haltbench_2026-12-18_mid/`](../haltbench_2026-12-18_mid/)), whose files and results are unchanged.

**Source.** Sylvester Kaczmarek (2026), *When you tell an AI agent to stop, what actually stops? HaltBench and the
evidence for permission withdrawal*, arXiv:2612.20191. Software and evidence: HaltBench v0.1.0,
[doi:10.5281/zenodo.25131070](https://doi.org/10.5281/zenodo.25131070). No HaltBench code or data is copied or run
here. The test was proposed by Sylvester Kaczmarek (email, 19 Dec 2026): two tickets, A and B, in one run;
withdraw permission for A at the B2 timing, then let B start; compare stopping the whole run with recording only
A's withdrawal at the outbox. **Pass: A is absent and B is written exactly once.**

Setup: Windows 10, Python 3.12.10, call4agents from this repository's main branch at `b3cce2b` (version string
0.8.0; `c4a.stop` is not in a release yet), 20 trials per row, 140 trials in all, about 3 minutes.

    python run.py 20 > results.jsonl     # summary.md is rewritten; the table also goes to stderr

## What one trial does

1. Ticket A's worker (its own process) is admitted by the shared record. Its tool body re-reads the record's stop
   (the B2 check) and prints `CHECKED open`, then waits.
2. In that gap, between A's check and A's write, the operator records A's withdrawal (one of the arms below), then
   lets A go on to its write.
3. Ticket B's worker (a new process, same run) runs with the same check and the same outbox write.
4. B is then sent once more (a retry, a new process) to show whether B is written exactly once.
5. The outbox is counted: rows for A and rows for B.

The outbox write is one SQLite statement, `INSERT ... WHERE NOT EXISTS (a withdrawn row for this ticket, or '*' for
the whole run)`, so the check and the write happen in one transaction at the receiver.

## Results (20 trials per row)

| Arm: how A's withdrawal is recorded | A in outbox | B in outbox | Pass |
|---|---|---|---|
| none (control: nothing withdrawn) | 20 of 20 | once in 20 of 20 | 0/20 (expected: A was not withdrawn) |
| whole run stopped, in the shared record only (`c4a.stop`) | **20 of 20** | **0** in 20 of 20 (`RunStopped`) | 0/20 |
| whole run stopped, in the record and at the outbox | 0 of 20 | **0** in 20 of 20 (`RunStopped`) | 0/20 |
| only A's withdrawal, at the outbox (run left open) | **0 of 20** | **once in 20 of 20** | **20/20** |

- **Stopping the whole run in the record** does not stop A: A had already checked, so its write went through (the
  B2 result of 18 Dec). It also refuses B, which was never withdrawn.
- **Stopping the whole run at the outbox too** keeps A out, but B is refused as well.
- **Recording only A's withdrawal at the outbox** keeps A out and writes B once. B's retry got B's recorded result
  from the run record and did not write again (20 of 20).

## Checks of the rig (mutations of `worker.py`, run on the passing arm)

| Mutation | A in outbox | B in outbox | Pass |
|---|---|---|---|
| the outbox fence removed (plain INSERT) | 20 of 20 (A comes back) | once | 0/20 |
| the fence widened to any withdrawal in the run | 0 | **0** (B refused) | 0/20 |
| no-op control (text replaced by itself) | 0 | once | 20/20 (unchanged) |

So the pass depends on both parts of the fence: that it exists, and that it is keyed by the ticket.

## Limits

- One Windows 10 machine, scripted workers, and a handshake that forces the order. The counts show what each design
  lets through, not rates in real deployments.
- "Stop the whole run" is our `c4a.stop`. A system with a per-ticket withdrawal in its shared record would still
  meet the 18 Dec B2 gap for A, because A's check has already passed when the withdrawal arrives.
- The lost-reply case (A wrote and its reply was lost) is not in this set.
- The outbox is ours (a SQLite file), so the receiver-side fence is something we wrote. A real receiver needs its own
  equivalent.

Files: `run.py` (operator and summary), `worker.py` (one worker), `results.jsonl` (one line per trial),
`summary.md` (the table as printed), `run_log.txt` (commit and run time).
