# A pending dedupe row, a crash, and a worker that wakes up late (fastmcp Discussion #7515, 19-20 Dec 2026)

From [PrefectHQ/fastmcp Discussion #7515](https://github.com/PrefectHQ/fastmcp/discussions/7515). The tool body under
test re-implements, synchronously and without a FastMCP server, the dedupe-table snippet posted there by
srpadmanabhuni. The cases were asked for by xmohamedtariq (crash after `pending`) and danielpanda19960118 (fencing
token vs lookup). Thanks to all three.

**Scripted, no model, fake downstream.** The downstream is a file of orders that does **not** accept idempotency
keys, but can be looked up by `order_ref`. Each worker runs in its own process; a crash is `os._exit` (nothing
saved). Windows 10, Python 3.12.10, stdlib only, 20 trials per cell. Lease 1.5 s.

    python pending_lease.py 20                  # MUTANT=nolease | unknown_is_notfound to break the fix
    python late_owner.py 20                     # or: python late_owner.py 20 T4,T4c
    python delayed_visibility.py 20
    python changed_args.py .                    # uses the Call4Agents checkout given

## 1. Crash after `pending` (`pending_lease.py`, results_pending_lease.txt)
| Case | snippet as posted | + owner, lease and lookup |
|---|---|---|
| crash after the `pending` commit | 0 orders; every retry "in flight" (the order is lost) | 1 order |
| crash after the downstream call | 1 order; retries never get it | found by the lookup; 1 order |
| lookup down | - | in doubt; 1 order |
| first worker still running | - | "in flight"; 1 order |

Mutants: lease check removed -> 2 orders in 20/20; "lookup down" treated as "not found" -> 2 orders in 20/20.

## 2. The first worker stalls past its lease (`late_owner.py`, results_late_owner.txt)
Orders created (20/20 in every cell):

| The first worker's late call lands... | as posted | + fencing token at the downstream | + re-check before the call | both |
|---|---|---|---|---|
| T1 after the takeover's call | 2 | 1 | 1 | 1 |
| T2 between the takeover's lookup and its call | 2 | 2 | 1 | 1 |
| T3 as T1, stall after the re-check | 2 | 1 | 2 | 1 |
| T4 as T2, stall after the re-check | 2 | 2 | 2 | **2** |
| T4c as T4, but the takeover worker crashes before its own write | 1 | 1 | 1 | 1 |

T4 is closed only by the downstream itself (one order per `order_ref` or per forwarded key). In T4 and T4c the late
worker reports the same "called but not owner": the signal marks a *suspected* duplicate; only the downstream count
confirms one (xmohamedtariq's point, 20 Dec).

In Call4Agents the same pieces are `lease=` (default 600 s: the longest one attempt can take plus clock skew; a
dead owner process on the same host is detected without waiting), `c4a.attempt()` as the fencing number a receiver
keeps, and `reconcile=` for the lookup (docs/GUARANTEES.md G1).

## 3. The write happened, but the replica does not show it yet (`delayed_visibility.py`, results_delayed_visibility.txt)
T5, proposed by xmohamedtariq and danielpanda19960118 (20 Dec). Recovery starts once the worker process is gone
(t_dead); the replica shows a row 1.0 s after it was written. Orders written (20/20 in every cell) and time to resolve:

| Recovery policy | W: wrote, then crashed | N: crashed before writing |
|---|---|---|
| naive: "not found" -> write | **2** (0.01 s) | 1 (0.01 s) |
| watermark: "not found" counts only once the replica has applied everything up to t_dead | 1, found (1.01 s) | 1, rewritten (1.02 s) |
| primary read (read-your-writes) | 1, found (0.00 s) | 1, rewritten (0.01 s) |
| watermark, deadline 0.5 s (shorter than the lag) | 1, escalated (0.51 s) | **0**, escalated (0.51 s) |

t_dead is a safe cut-off because a dead worker cannot write after it; the watermark policy also needs a replica that
reports how far it has applied. Its cost is a lag-sized wait on every real absence, and a deadline shorter than the
lag escalates every case, including those where nothing was written. In Call4Agents a lookup that cannot tell yet
returns `c4a.UNKNOWN` (the action stays in doubt); `None` is taken as "did not happen".

The same scenarios are implemented independently in [AgentCrashLab](https://github.com/xmohamedtariq/AgentCrashLab)
(T4-crash there is T4c here); its results agree with ours.

## 4. Same step id, the arguments rebuilt differently (`changed_args.py`, results_changed_args.txt)
Asked by alex09x and xmohamedtariq (20-21 Dec): after a crash the model rebuilds the call with the same step id. This
one USES Call4Agents (main c1290d0): the first call `order("o-1", step="s-7", qty=1)` is recorded, then a second call in
the same run:

| Second call | key = the caller's step id | key derived from the arguments |
|---|---|---|
| same payload | first receipt, body ran once | first receipt, once |
| `qty` omitted (defaults to 1) | first receipt, once | first receipt, once |
| `qty=1.0` | first receipt, once | **new receipt, body ran twice** |
| `qty="1"` (a string) | first receipt, once | new receipt, twice |
| a dict argument with its keys in another order | first receipt, once | first receipt, once |
| `qty=2` (a real change) | `KeyConflict`, once | new receipt, twice |

Defaults are applied before comparing; mapping order does not count. With a caller key, numbers are compared by value,
which also accepts the string `"1"` for `1`. A derived key treats `1.0` as a different call. Both are current behaviour,
not a recommendation.

## Limits
One machine, fake downstream, forced timings: the counts show what each design lets through, not how often each
timing happens in production.
