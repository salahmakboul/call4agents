# Guarantees

This page lists what Call4Agents promises. Each promise comes with:

- the conditions under which it holds;
- the checks that prove it, which you can rerun;
- what it does not cover.

A promise with no check behind it is not on this page. Every check named here is also mutation-tested: we put the
bug back on purpose, and the check must fail. You can rerun that with `python -m tests.mutations.run_kit_mutations`.

The words used here are explained in [CONCEPTS.md](CONCEPTS.md).

## G1. An action runs at most once

**The promise.** For one run, one tool and the same arguments (or the same `c4a_key`), the function runs at most
once. This holds when the process crashes, the framework retries or resumes, or several callers arrive at the same
time. A later call returns the recorded result. If the kit cannot know whether the action happened, it raises
`EffectInDoubt` and does not run it again.

**Conditions:**

- The record is on a local disk. The kit refuses network drives, because SQLite locking is not reliable there. It
  can also be a PostgreSQL database shared by every caller.
- Every caller uses the same record.
- If you pass `reconcile=`, it answers truthfully: the result when it happened, `None` only when it surely did not,
  and `c4a.UNKNOWN` when it cannot tell yet.
- If you pass `idempotent_for=`, the outside API really removes repeated requests that carry the same key, for
  that long.
- If you pass `lease=`, one attempt never runs longer than that, minus the clock skew between the machines that
  share the record (see "The lease and the clocks" below). The default is 600 s.

**The lease and the clocks.** The lease is only read for an attempt whose owner the reader cannot see: a live
process on this host, or another host. The reader compares ITS wall clock (`time.time()`) with the time the
owner's process wrote in the intent: `age = reader's now - intent time`, and the attempt counts as possibly
running while `age < lease`.

- Same host: one clock, no skew (a clock step, for example by NTP, moves the age by the step).
- Another host whose clock is S seconds BEHIND the reader's: the reader sees the attempt S seconds older than it
  is, so the lease ends S seconds early. If the attempt is still running then, `reconcile=` can get a truthful
  "not done yet" and the action can run twice. A clock S seconds AHEAD of the reader's only makes the lease longer
  (the safe side).
- So: set `lease=` to the longest time one attempt can take PLUS the largest clock skew you can have between the
  machines that share the record. With NTP the skew is usually well under a second; without synchronized
  clocks, add the skew you can have. The kit adds no margin of its own: it cannot measure another machine's clock, and a fixed
  margin would be wrong for one setup or the other. K35x reproduces the effect with a simulated clock.

**Cancelled while it is admitted (async, 0.8).** An `async` action is admitted in a worker thread. If the caller
is cancelled while that runs, the thread goes on and may still win the claim; the function is then never called.
The kit closes that attempt as not run (`tool_abandoned`, its limit holds given back, the same record as after a
`retry_on` error) and drops its "running in this process" mark, so a retry runs once instead of being refused as
"still running" until a restart. A yes spent by that admission stays with this action: its retry runs under it,
and it admits no other call. In an ordered run the action then counts as settled, as after `retry_on`. Reported
by @jabrailkhalil.

**Checks:**

- K1 and K1b: a repeated call runs once; another run is another action.
- K2: a crash during the action is "in doubt", and the action is not repeated.
- K3, K25 and K25b: the three answers of `reconcile` (the result, `None`, `UNKNOWN`).
- K26c: a resend with the same key; the provider charges once.
- K29a-f: a call still running is not treated as a crash, also in the moment right after its claim, and two
  callers that give up the same attempt start only one new one. This includes real processes: one is killed
  inside the call, then two resume at once.
- K35a-d: an async caller cancelled during its admission (the worker thread held right after it won the claim,
  or right after it handed its plan over): the attempt is recorded as not run, the retry runs once, a yes and a
  limit hold are not lost, an ordered run goes on, a refused admission writes nothing.
- K35x: a reader whose clock is 601 s ahead treats a new attempt on another host as over (lease 600 s); one 200 s
  behind still treats a 700 s old attempt as running.
- The formal model: `AtMostOnce` holds in every passing configuration ([FORMAL_MODEL.md](FORMAL_MODEL.md)).
- The property tests: "outside actions per key <= 1" after every step of random runs with racing callers
  ([PROPERTIES.md](PROPERTIES.md)).
- The crash matrix (`python -m tests.test_crash_matrix`) kills a real process before and after every write to the
  record and inside the action, then kills the recovery too: 412 crashes, charged at most once at every point
  (M1, M3, M6).
- The stress test: 14 callers of one action at once, 1 run.
- The big test (`python -m tests.bigtest_c4a`): 12 processes killed at random while they charge 300 orders
  through a payment API that drops and delays answers. 0 double charges. Without the kit, 244 of 300 orders are
  charged twice or more.

**Not covered:**

- The same value in another form, with the default key (0.13.0; fix planned for a later release). Without `key=` or `c4a_key=`
  the key uses the exact values, so `ship(1)`, `ship(1.0)` and `ship("1")` are three different calls and the body
  runs for each. A caller key compares numbers by value (`1.0` and `"1"` count as `1`). If a model or client may
  resend a number in another form, give a key. `tests/test_known_limits.py` D1-D4 pin both behaviours.
- A `reconcile` that lies. If it says `None` although the action happened, the action runs again.
- A request that is still on its way. The call timed out, the lookup finds nothing yet and says `None`, and the payment
  arrives later: paid twice (`tests/test_settles.py` SE1). Return `c4a.UNKNOWN` while it can still arrive, or set
  `settles=SECONDS` (experimental), and send `c4a.idempotency_key()` if the provider checks it.
- A lookup that is out of date. If `reconcile=` asks a copy that misses the latest payment (a read replica, a cache, a
  search index), "not found" means "not found yet", and the library cannot see the difference: it paid twice in 10 of 10
  runs (0.11.0, 31 Dec 2026). Ask the main system, or let the lookup check how fresh the copy is and return
  `c4a.UNKNOWN` when it is behind: then the action stops in doubt, 1 payment in 10 of 10. A provider that checks
  `c4a.idempotency_key()` also kept it at 1. Agents that read the lookup themselves have the same problem:
  [150 runs](https://github.com/salahmakboul/call4agents/tree/main/bench/stale_lookup), where showing the age of the list helped.
- An attempt that runs longer than `lease=` (minus the clock skew between the machines) while its owner is
  alive on another machine or in another process.
  This needs `reconcile=`: without it, an attempt with no result stops as `EffectInDoubt` however old it is. With
  it, an owner that stalls past the lease (a GC pause, a slow disk, a stopped VM) and then sends can pay after
  a second caller already did. A fence (a number that grows with each claim) kept in this record would refuse
  only the stale owner's result, not the payment it sends: the receiving service has to check a key, as with
  `idempotent_for=`. The stalled owner warns when it finishes ("returned AFTER it was given up").
  What the receiver can check: `c4a.idempotency_key()` (the same on every attempt) and `c4a.attempt()` (the
  attempt number, which only grows: send it as a fencing epoch; the receiver keeps the highest number it accepted
  for the key and refuses anything not higher). Either one, checked by the receiver in the same transaction as the
  payment, stops the stalled owner's payment.
  `tests/test_lease_pause.py` runs L1-L3 with a real second process, and L4 / L4k: the same case as L3 against a
  fake receiver that checks the epoch, or the key, gives 1 payment, and the stalled owner is refused by the receiver.
  The fake receiver is called by one process at a time; a real one must check and apply atomically.
- Power loss, as far as your disk or database does not keep a committed write (the record uses SQLite with
  `synchronous=FULL`, or PostgreSQL's own durability settings).
- Records changed by hand.
- **An older copy of the record put back** (a restored backup, a rolled-back disk or VM snapshot). The record no longer
  knows what happened after the copy was made. A payment made since then is paid again, and a "yes" that was withdrawn
  since then counts again. `reconcile=` is not asked, because the old copy holds no attempt to ask about.
  Only something outside the copy can stop this: a provider that checks `c4a.idempotency_key()` stops the second
  payment, and it has to know about the withdrawal too. What to do after a restore: [PRODUCTION.md](PRODUCTION.md#restoring-a-backup).
  `tests/test_known_limits.py` R1-R5. With `witness=` (experimental) an older copy is refused, unless the witness file was
  put back with it: `tests/test_witness.py` W1-W16.
- Versions up to 0.7.1, which could run an action twice with `reconcile=` or `idempotent_for=` when two callers
  raced (Fix 17), and 0.7.2, which still could when two threads of one process raced in a short window (Fix 19).
  See the CHANGELOG.

## G2. A "yes" covers exactly the call that was shown, once

**The promise.** An action with `approval=True` runs only if `c4a.approve` recorded a "yes" for exactly its
tool and arguments.

- The "yes" is an HMAC, signed with the record's secret, over the tool and the arguments.
- It is spent by one action. A retry or resume of that same action reuses it. A different action needs a new
  "yes", even under the same `c4a_key`.
- Spending the "yes" and writing the intent happen in one database transaction.

**Conditions:** the secret is kept away from whoever is not allowed to approve. Anyone who has the secret can
sign a "yes".

**Checks:**

- K5: a hand-written approval without the secret is refused.
- K17: one "yes" covers one action, and a deliberate second action needs a new one.
- K17d: 8 actions at once on one "yes": exactly one runs.
- K22: after a crash, a spent "yes" does not cover other arguments under the same key, and with two threads the
  unapproved amount is refused.
- The atomic admission tests (`python -m tests.test_atomic_admission`, also on PostgreSQL): a failure before the
  intent rolls the whole admission back, and processes crash before and after the commit.
- The crash matrix M2: a call nobody approved is never charged, at any crash point.

**Not covered:**

- Whether the person understood what they approved: the kit binds the "yes" to the arguments you showed.
- A "yes" without `ttl=` never expires, and one for a tool without `version=` is not bound to a version
  (see G2a and G2b).

## G2a. A "yes" with `ttl=` expires, and expiry never causes a second action (0.8)

**The promise.** `c4a.approve(tool, ..., ttl=SECONDS)` records a "yes" that can admit a NEW action only until
`ttl` seconds after it was recorded. After that, the call raises `ApprovalRequired` (the message says the yes
expired), nothing runs and nothing is recorded for it; a new `c4a.approve` covers it again.

**`ttl` limits when the yes can be SPENT, not when the action happens.** An action admitted before the expiry
can still run or resume after it (for example its retry after an error that proved nothing happened). What
`ttl` guarantees is that no action is admitted on that yes after the expiry, and that the expiry never makes an
admitted action run a second time.

- The expiry time is stored in the approval row and signed with it (inside the HMAC). A row whose expiry was
  changed, added or removed counts for nothing.
- Expiry is read in the same database transaction that spends the "yes" and writes the intent. There is no
  window between the check and the spend.
- An action the "yes" already admitted keeps it after expiry. A finished action returns its recorded result. One
  in doubt stays in doubt, also after a new "yes" (that yes is not spent on it). `reconcile=` on its retry works
  as without `ttl`: a found result is recorded, and a proven "did not happen" lets the same action run once.
- Without `ttl=` the row is exactly the 0.7 row, and works exactly as in 0.7.

**Conditions:**

- **Whose clock decides.** Two clocks take part, both wall clocks (`time.time()`, not a monotonic clock):
  - the APPROVING process's clock sets the expiry: `exp = its time.time() + ttl`, stored and signed in the row;
  - the ADMITTING process's clock (the one that would spend the yes, inside the admission transaction) is
    compared with it. The yes is live while `now <= exp` (at `exp` exactly it is still live; the formal model
    uses `now < exp`, which makes no difference to any safety property).
  - With PostgreSQL the database server's clock is NOT used; the clocks of the two Python processes are.
  - The rule is the same as for tickets (`c4a.pause(ttl=)`).
- **What skew does.** If the approving machine's clock is S seconds behind the admitting machine's, the yes lives
  S seconds less (if S >= ttl it is expired at once); if it is S seconds ahead, the yes lives S seconds longer.
  A clock set back on the admitting machine (an NTP step, a manual change) makes an expired yes live again until
  the clock passes `exp` once more; a clock set forward makes it expire sooner. K34b reproduces all three.
- **What skew does NOT do.** No safety promise depends on the clock: whatever the clocks say, a yes is spent at
  most once, an action runs only after a matching yes was spent, and an admitted action never runs twice.
  A wrong clock only changes how LONG a yes can be spent.
- So: when several machines share a record, keep their clocks synchronized (NTP) to well within `ttl`, and do
  not use a `ttl` close to the skew you can have. A `ttl` of seconds across machines without synchronized clocks
  is not a time limit you can rely on.
- The other conditions of G2.

**Checks:**

- K30a: an expired yes admits nothing (ApprovalRequired, no intent, the yes stays unspent); a new yes works.
- K30b, K30f: inside its ttl it is spent once; a finished action replays after expiry.
- K30c: without ttl the row and its MAC text are exactly 0.7's.
- K30d: an expiry edited later, or removed, in the record is refused.
- K30e: an action in doubt stays in doubt after expiry, and a new yes does not run it again.
- K30h (real processes, `os._exit` during the payment, then the yes expires, then a new process resumes):
  killed after the charge, the resume stays in doubt and a second "yes" does not pay again (1 charge); with
  `reconcile=` the resume returns the payment (1 charge); killed before the bank, reconcile proves it did not
  happen and the admitted action runs once (1 charge).
- ST9: `call4agents story` shows a yes that expired before any action used it, and that nothing ran under it.
- K34a: an admitted action whose first try proved nothing happened (an error in `retry_on`) runs once after its
  yes expired (the "spend, not effect" rule above, reproduced).
- K34b: simulated skew: an approver 30 s behind gives a 10 s yes that is expired at once; one 30 s ahead gives a
  1 s yes still live 2 s later; an admitter whose clock is set back makes an expired yes live again.
- Mutations: the expiry never checked, also checked on an admitted action, kept outside the MAC, not stored,
  dropped by `approve`, `ttl` not validated, the admitting process's clock not read.

**Not covered:**

- Clocks that disagree (see conditions), and a clock that jumps.
- An admitted action that proves it did not happen runs later than the expiry. That is the same one action the
  person approved, not a second one; if that is not acceptable, use `c4a.deny` before resolving it.
- Approval tickets: the ticket's own `ttl` limits when a person can decide; the "yes" a ticket records has no
  expiry of its own.
- A kit older than 0.8 reading the record: it does not know the signed expiry, so it treats a yes with `ttl` as no
  yes at all (it refuses; it never runs on it).

## G2b. A "yes" is bound to the tool's version (0.8)

**The promise.** For a tool declared with `@c4a.effect(version="2")`, only a "yes" given for version "2"
(`c4a.approve(that_tool, ...)`, or a ticket from `c4a.pause(that_tool, ...)`) admits a new action. A yes for
another version, or for no version, does not, and a 0.7 approval row admits only tools without `version=`.

- The version is stored in the approval row and signed with it.
- A "no" (`c4a.deny`) covers every version of the tool.
- The version is not part of the action's key: a finished version-1 action returns its recorded result to
  version-2 code and does not run again (G1 is unchanged).
- An action admitted under a version-1 yes and still in doubt is not continued by version-2 code: it raises
  `ApprovalRequired` (the message says it was started under another version), and a new version-2 yes does not
  change that. What you can do:
  - it happened: `call4agents resolve <key> done`; version-2 code then returns the recorded result;
  - it did not happen: `call4agents resolve <key> not-done` lets version-1 code retry it, but version-2 code still
    refuses it, also with a new version-2 yes. To run it with version-2 code, start it as a new action (another
    run id, or `c4a_key=`). Plan deploys so that version-1 actions in doubt are resolved before the switch.
- Without `version=` nothing changes.

**Checks:** K31a-K31i, K34c (after `resolve not-done` and a new version-2 yes, version-2 code still refuses and
says why; after `resolve done` it returns the recorded result), and the mutations: the version not compared,
ignored by `approve`, ignored by the admission, dropped by a ticket, the refusal not explained.

**Not covered:**

- The version is a label you set. The kit does not check that the code really changed, or that it did not.
- `c4a.approve("module.tool", ...)` with a tool name instead of the tool gives a yes with no version.

## G2c. An ordered run starts nothing new while an earlier action is uncertain (0.8, opt-in)

**The promise.** Once a caller has entered `with c4a.run(run_id, ordered=True):` and tried an action, the run is
ordered for every caller: a NEW action (one with no intent in the record yet) is refused with `OrderRefused` (a kind
of `EffectInDoubt`) while any other action of the same run has no final outcome. Nothing runs, nothing is recorded
for the refused action, and a yes it would have spent stays unspent.

- `e.tool` and `e.call_args` name the EARLIER action, the one that may have happened and must be resolved (as in
  every `EffectInDoubt`); `e.refused_tool` and `e.refused_args` name the action that was refused, and
  `e.earlier_key` is the key to give `call4agents resolve`. The message names both.
- **The flag is stored in the run.** The first action an `ordered=True` caller tries (admitted or refused) writes a
  `run_ordered` row for the run, in the same transaction as its admission. Every later admission of the run reads
  it in its own transaction: a caller that left the flag out (another process, a thread that did not copy the
  context, an adapter) is ordered too.
- `ordered=False` on a run the record marks as ordered raises `RunIsOrdered`: nothing runs, nothing is recorded.
  An ordered run cannot be made unordered. Leaving the flag out follows the record. `with c4a.run(id,
  ordered=False)` inside `with c4a.run(id, ordered=True)` raises `RunIsOrdered` at once.

- Final means: done (with no late result left unchecked), or EVERY attempt proved not to have happened (each has
  its own "did not happen": an error in `retry_on`, or `reconcile=` returning `None`), or a person resolved it
  (`call4agents resolve <key> not-done`). An attempt closed by a same-key resend (`idempotent_for=`) is no proof:
  it may have reached the provider.
- Not final means: running, killed, raised, being resent with the same key, a late result, or any attempt
  without a proof (`call4agents doubt` lists the same actions, plus running ones).
- It unblocks when the earlier action becomes final: `call4agents resolve <key> done|not-done`, a `reconcile=` on
  its retry, or, for a late result, `call4agents resolve <key> done "note"`, which records that a person checked
  for a duplicate (a `late_checked` row).
- The check is in the same transaction as the new action's intent: 8 threads starting 8 different actions of one
  ordered run at once give 1 run and 7 refusals.
- The retry or resume of an action already started is not refused; it follows the usual rules.
- A nested `with c4a.run(same id):` (the adapters do this) keeps the run ordered.
- Runs in which no caller ever passed `ordered=True` behave exactly as before (one extra indexed read per
  admission).

**Conditions:** the run becomes ordered at the first action an `ordered=True` caller tries. Actions that callers
without the flag started BEFORE that are not ordered against each other (they are still checked: an ordered
caller's new action is refused while any of them is uncertain). So the caller that starts the run should pass
`ordered=True` before its first action; the other callers then need nothing.

**Checks:** K32a-K32g (K32g: attempt 1 raised after reaching the provider and the same-key resend got a `retry_on`
error; the action stays uncertain, the next step is refused, and `doubt` and `story` show it as uncertain), and
MS5 (real kills): the loop that carries on past an uncertain reserve runs no charge and
no email in an ordered run (0 and 0), against 1 and 1 without it (MS4). K33a-K33g (the stored flag): a caller in
another thread without the flag is refused once the run is marked (control: no mark, it runs); `ordered=False` on
a marked run raises `RunIsOrdered` on the plain, limit, approval and rules paths with nothing written; the mark is
kept when the ordered caller's own first action is refused; every admission path reads the mark; real processes
(one killed inside an ordered action, a new process without the flag is refused; control: it runs); the refusal
names both actions; a nested run keeps the flag. Formal model: configs `ordered_forgetful` and
`ordered_forgetful_approval` (a worker without the flag) pass; the seeded `ordered_not_stored` (the flag per caller
only, as on main before 21 Nov) fails in 9 states. Mutations: the check removed in each admission path, the flag
dropped by `run()` or by a nested run, a retry refused, a late result ignored or never cleared, only the newest
attempt read (by the order check, and by `doubt`), "not done" counted as uncertain, a person's "not done" ignored,
`resolve` unable to clear a late result; the mark never written, never read, lost when the admission is refused,
`ordered=False` accepted, a nested run turning the order off, the refused action not named.

**Not covered:**

- Other runs: the order is per run id. Two runs that touch the same account are not ordered against each other.
- A late result that arrives after a later action was admitted. It blocks the actions after it, but it cannot
  undo what already ran.
- Actions started by callers without the flag before the run was marked (see conditions).
- A kit older than 0.8 does not know the `run_ordered` row: a 0.7 caller of the same record is not ordered.

## G3. A "no" wins

**The promise.** `c4a.deny` cancels every earlier "yes" for the same arguments. This includes an action that is in
doubt. A "no" after the action's "yes" was used closes that action: a later "yes" for the same call does not reopen
it (the attempt that already started may still ask `reconcile=` what happened, but it never runs again). To do it
anyway, start a new action with a new `c4a_key` and its own "yes". A "no" given before any "yes" was used does not
block a later "yes".

**Checks:**

- K17b: a "no" after the "yes" is enforced.
- K17c: a "no" stops the retry of an approved action that is in doubt. As a control, without the "no" it retries
  once.
- `tests/test_known_limits.py` N4-N5: the limit below, and `c4a.stop` in the same case.
- `tests/test_known_limits.py` N1-N3: a new "yes" after the "no" does not reopen the call, even when `reconcile=`
  says the first attempt did not happen; a new `c4a_key` with its own "yes" runs; a "no" before any used "yes" does
  not block a later one.
- The atomic admission tests: a denial written while another process is admitting the action waits for that
  commit, so it cannot slip between the check and the write.

**Not covered:** an action that already ran before the "no". The record shows that it ran; the kit cannot take it
back. That is what `undo=` is for.

**Also not covered: an effect without `approval=True`.** If your framework holds the approval (for example Google
ADK's `require_confirmation=True`), this library has no "yes" to cancel, so `c4a.deny` changes nothing: after a crash
the retry can still run the action. Use `c4a.stop(run_id)`: nothing new starts in the run, and `reconcile=` can still
return the receipt of an action that happened. Or let the library hold the approval with `approval=True`. Found while
answering ulookme (google/adk-python discussion 8039).

## G3a. A stopped run starts nothing new (0.9)

**The promise.** After `c4a.stop(run_id)`, and until `c4a.reopen(run_id)`:
- no new action of that run is admitted (with or without approval, under a limit or not);
- no yes and no ticket is recorded for that run, and a decision on one of its open tickets is refused.

A yes or ticket from before the stop never admits anything, also after a reopen.

**Conditions:** the stop and every admission share one record (one SQLite file or one PostgreSQL database), and
the stop row is not deleted (it is not signed; see THREAT_MODEL.md).

**Checks:**
- K43a-c in the kit.
- 13 mutations, each caught.
- TLA+: properties `NoIntentWhileStopped`, `NoYesWhileStopped` and `PreStopYesVoid` in the configs `stop_approval`, `stop_no_approval` and `stop_expiry_ordered`. The seeded bugs `stop_ignored`, `approve_after_stop` and `stop_keeps_yes` are each caught.

**Not covered:**
- code that is already running when Stop is pressed;
- a stop in another record;
- a host that never calls `c4a.stop` (the adapters do not call it for you).

## G4. A named action is never confused with another

**The promise.** A `c4a_key` (or `key=`) used again with arguments that mean something else is a conflict, not a
cache hit. Nothing runs, and you never get another call's result. Numbers that are equal (10, 10.0,
`Decimal("10.00")`) count as the same.

**Checks:** K21 (three checks) and the crash matrix M4.

## G5. The record tells the truth about itself

**The promise.**

- The record only grows: rows are added, never changed or deleted.
- A damaged record gives a clear error, never a silent wrong answer.
- A deleted record is not a damaged one: the kit starts a new empty record. Approvals then fail closed (every earlier
  yes and ticket is gone and is asked for again), but actions that already ran are no longer recorded and can run
  again. When the record's `secret` file is still there, this start gives a `RuntimeWarning` naming the file (check
  P21). With `C4A_SECRET` set and no `secret` file, a deleted record cannot be told from a first start.
- `call4agents verify` reports the record's integrity, format version and late results.
- `call4agents doubt` lists every action that may or may not have happened.

**Checks:**

- P1-P20 in `tests/test_c4a_production.py`, including a record from a newer version, a damaged file, a damaged
  row, a busy file, and a write refused with "database is locked".
- The stress test: 5 kills during writes leave the file intact.

**Not covered:** someone with write access to the file who rewrites it on purpose. The audit export
(`call4agents audit`) signs what was there when it was exported, not before.

## How we look for what we missed

- **Mutation testing:** every check above must fail when its bug is put back. Each batch includes a no-op
  control, which must not fail.
- **A formal model of the protocol**, checked with TLC: [FORMAL_MODEL.md](FORMAL_MODEL.md). It found the double
  payments fixed in Fix 17 and Fix 19, which our tests had missed because they crashed only one caller.
- **Property-based tests and fuzzing** of the record and the reconcile logic: [PROPERTIES.md](PROPERTIES.md).
  They found that some damaged rows gave a raw Python error instead of a clear one (fixed in 0.7.3), and on
  0.7.1 they find the double payment by themselves.
- **A crash-safety benchmark** that any framework can run on itself (in progress).

When a promise turns out to be wrong, the CHANGELOG says so: which versions are affected, who is affected, and the
fix. Fix 17 and Fix 19 are examples.
