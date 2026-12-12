# AMEP ADR-0030 cases, run against Call4Agents' own record (11 Dec 2026)

Source: microsoft/agent-governance-toolkit#4617. stafordtituss turned the issue's kill-point table into 10 signed
cases in stafordtituss/amep PR #121 (merged; head `ffb37af`), folder `interop/agt-adr0030/`. Our 7 Dec comment
said we would run them against Call4Agents' own record and post the result as observed; the result was posted
on #4617 on 11 Dec 2026 (issuecomment-7635263124).

**Setup:** call4agents 0.8.0, main `7e37503`, Python 3.12.10, Windows 10 Pro 19045, SQLite
run record. Each case = 2 processes: a worker approves and calls a fake payment (`billing.pay(125,
"acct:example-payee-001")`, one line appended to `bank.txt`) and is killed with `os._exit(137)` at the kill point;
then a restart process opens the same record and does what the case says. 10 runs per row, 140 runs in all, run
11 Dec 2026. `wait=0.2` on the effect (default 2.0; only how long a restart waits for a live owner before saying
"in doubt").

Kill points: **after consume** = inside the tool before it pays (the approval spend and the intent are one
committed transaction before any tool code runs); **after the tool** = after the payment line, before the result
is recorded.

## Results

| AMEP case | Our variant | AMEP expected | Record after restart | API on the restart | End state | Payments (10 runs) | Yes spent/given | Verdict |
|---|---|---|---|---|---|---|---|---|
| 1 control | 1: no kill, resume | preserved | done | returns recorded `'paid'` | done | 1 in 10/10 | 1/1 | **matches** |
| 2 after consume | 2: retry, no provider check | unresolved (I7) | IN DOUBT | `EffectInDoubt` | IN DOUBT | 0 in 10/10 | 1/1 | **matches** |
| 3 after tool, nothing recorded | 3: retry, no provider check | unresolved (I7) | IN DOUBT | `EffectInDoubt` | IN DOUBT | 1 in 10/10 | 1/1 | **matches** |
| 4 provider: not_executed | 4: operator checks provider, `resolve not-done` | preserved (not run, shown) | IN DOUBT | (no call) | not done (may run again) | 0 in 10/10 | 1/1 | **matches** the reading; no signed statement (see limits) |
| 5 provider recorded it | 5: retry with `reconcile=` (provider check) | preserved | IN DOUBT | returns `'paid'` (reconciled) | done | 1 in 10/10 | 1/1 | **matches** the reading; no signed receipt |
| 6 second yes, outcome unknown | 6a: after consume, 2nd yes, retry | unresolved, held on i-1 | IN DOUBT | `EffectInDoubt` | IN DOUBT | 0 in 10/10 | 1/2 | **matches** (held; 2nd yes unused) |
| 6 | 6b: after tool, 2nd yes, retry | unresolved, held on i-1 | IN DOUBT | `EffectInDoubt` | IN DOUBT | 1 in 10/10 | 1/2 | **matches** |
| 7 second yes after the first ran | 7: 2nd yes, retry with `reconcile=` | violated (I2) | IN DOUBT | returns `'paid'` (reconciled), no rerun | done | 1 in 10/10 | 1/2 | **not applicable**: the double run the case describes did not happen |
| 7 | 7w: operator WRONGLY resolves not-done, 2nd yes, retry | violated (I2) | IN DOUBT | returns `'paid'` (ran again) | done, 0 in doubt | **2 in 10/10** | 1/2 | **differs**: ran twice and the record does not flag it |
| (outside the cases) | 7k: 2nd yes + NEW key (`c4a_key=`), like `govern()` opening a new request | (different operation id) | IN DOUBT | returns `'paid'` (ran again) | 1 IN DOUBT + 1 done | **2 in 10/10** | 2/2 | not a case; no link between the two actions |
| 8 second yes after not executed | 8: after consume, 2nd yes, retry with `reconcile=` | preserved | IN DOUBT | returns `'paid'` (attempt 2) | done | 1 in 10/10 | 1/2 | **matches** (ran once; under the 1st yes, 2nd stays unspent) |
| 9 retry, same yes, after not executed | 9: retry with `reconcile=` | preserved | IN DOUBT | returns `'paid'` (attempt 2) | done | 1 in 10/10 | 1/1 | **matches** ("on effect" rule) |
| 10 retry, same yes, after the first ran | 10: retry with `reconcile=` | violated (I2) | IN DOUBT | returns `'paid'` (reconciled), no rerun | done | 1 in 10/10 | 1/1 | **not applicable**: no double run |
| 10 | 10n: retry, no provider check | violated (I2) | IN DOUBT | `EffectInDoubt` | IN DOUBT | 1 in 10/10 | 1/1 | **not applicable**: no double run |

All 140 runs gave the same result within each row (see `results/summary.json`). Every killed worker exited 137;
payments before the restart were 0 for "after consume" and 1 for "after tool" in 10/10, so the kill points are where
we say. The counter can see a double (7w, 7k show 2).

**Cases 2 and 3.** AMEP's packets are byte-identical (checked: `cmp` on the two files). Our records after the two
kill points are the same 4 rows, `approval, approval_used, effect_approved, tool_intent`, identical in all 20 runs
once the process identity (`owner`: pid/host/start) and timestamps are removed. Raw bytes are not identical, because
of those two fields. Call4Agents reads both as IN DOUBT and refuses to guess.

## What differs, and where Call4Agents has no equivalent

1. **No signed statement from the executing party.** AMEP's `call_statement` (`completed` / `not_executed`) and
   effect receipts are signed by the provider, a different operator from the host. Call4Agents has no equivalent:
   the "not run" / "ran" answer comes from the host's own `reconcile=` function asking the provider, or from an
   operator (`call4agents resolve ... done|not-done "note"`). The record stores `reconciled: true` or
   `resolved_by: operator` and the note, with no provider signature. Anyone who can write the record can write the
   same rows (only approvals, denials and tickets carry an HMAC made with the local secret; `audit` exports are signed with the same
   local secret, not by a third party).
2. **Executed twice is not detected after a wrong human decision (7w).** If the operator marks attempt 1 "not done"
   when it ran, the next call runs attempt 2: 2 payments in 10/10, and the record then says `done` with nothing in
   doubt. AMEP flags this case as `violated (I2)` because the provider's receipt for attempt 1 is in the evidence.
   Our record holds no receipts, so it cannot. (Call4Agents does flag `late_result` when attempt 1's own process
   is still alive and writes its result after being given up; not the case here, since the process was killed.)
3. **New operation id (7k, outside the cases).** A second yes plus a new `c4a_key` is, by design, a deliberate second
   action: 2 payments in 10/10. The record keeps the first action IN DOUBT and the second `done`, but does not link
   them. AMEP would also see two operations here; this is the `govern()` path from AGT #4617, not one of the 10 cases.
4. **Case 9, when a yes is spent.** Call4Agents spends a yes on the action (run + tool + exact arguments, or an
   explicit key), at admission, and a retry of the same action after a proven not-run (attempt 2) reuses it. That
   matches AMEP's default ("on effect"). Under `spent_at: "dispatch"` (CoSAI WS4 RFC #401) row 9 would need a new yes,
   and Call4Agents would differ.
5. **Case 8, which yes is used.** The retry runs under the first yes; the second yes stays unspent in the record. It
   could admit a later deliberate second action with the same arguments (new `c4a_key`). Not measured beyond the
   approval counts above.
6. **Case 4 vs 9.** `reconcile=` returning `None` ("did not happen") closes attempt 1 and runs attempt 2 in the same
   call, so with a provider check, "not run, shown" and "the legitimate retry" happen together. To stop at "not run,
   shown" (case 4) we used the operator path, which writes `tool_abandoned` and runs nothing.

## Limits

- The AMEP verifiers were not run. Call4Agents does not produce AMEP packets; each case was rebuilt as a real crash.
  Expected results are copied by hand from `results.json` in stafordtituss/amep `interop/agt-adr0030/` at `ffb37af`. `run.mjs` there imports the AMEP repo's
  `packages/js`, which was not downloaded, and was not executed.
- One machine, one OS, SQLite record only (not the PostgreSQL store), one fake provider (a local file), one kill
  signal (`os._exit`). The provider check reads that file directly, so it is always right; a real provider can lag
  (Call4Agents' `c4a.UNKNOWN`) and that was not tested here.
- The mapping of each case to a Call4Agents situation is ours; the AMEP author has not checked it.

## Files

- `scripts/c4a_amep_cases.py` - the runner (worker + restart, all variants). `python scripts/c4a_amep_cases.py
  <call4agents checkout> results/raw.jsonl 10`, about 3.5 minutes.
- `scripts/summarize.py` - `python scripts/summarize.py results/raw.jsonl results/summary.json`.
- `results/raw.jsonl` - one line per run (140), with the record rows after the kill, the restart's output, payments.
- `results/summary.json` - per-row counts and the case 2 vs 3 record comparison.
