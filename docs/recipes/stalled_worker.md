# Recipe: a worker stalls past its lease, wakes up, and pays

A worker writes its intent, then pauses before it sends the payment: a long GC pause, a blocked event loop, a stopped
VM. It is alive, so nothing marks it dead. Once its `lease=` has expired, another caller may take the action over
(with `reconcile=`) and pay. Then the first worker wakes up and sends its own payment.

At that point nothing on the caller's side can stop it: the payment is already on its way. **Only the receiver can
refuse it.** Give the receiver two things it can check: the action's key and the attempt's number.

We learned this in a review on AI Lounge (7-8 Dec 2026, Mas Boy and Christian Lamas), which asked for the test that
pins it, and again from tomosuai-admin on a2aproject/A2A#2693: a claim needs a lease, and the step that acts must be
fenced by a token that changes when someone else takes over (a fencing token).

## What happens without a fence

`tests/test_lease_pause.py` runs it with a real second process on one machine and a 5 s lease:

- **L3**: `reconcile=` after the lease. The bank has no payment yet, so the second caller pays, and the stalled
  worker then pays too: **2 payments**. This is the documented limit in `docs/GUARANTEES.md` (G1, "What it does not
  cover").
- **L4**: the same, with a receiver that checks the attempt number: the second caller pays with attempt 2, the
  stalled worker wakes with attempt 1 and is refused. **1 payment.**
- **L4k**: a receiver that deduplicates on the key alone also gives **1 payment**.

## The fix: send the key and the attempt, check both at the receiver

In the tool, send `c4a.idempotency_key()` (the same for every attempt of this action) and `c4a.attempt()` (1, 2, ...;
it only grows, and a new attempt is admitted only after the earlier one was given up):

```python
@c4a.effect(lease=30, reconcile=find_payment)
def pay(to: str, amount: int) -> str:
    return bank.pay(key=c4a.idempotency_key(), epoch=c4a.attempt(), payee=to, amount=amount)
```

At the receiver, in **one** transaction: if the key already has a result, return it; if the attempt is not higher
than the highest one accepted for the key, refuse it; otherwise pay and store both. The receiver in
`call4agents/examples/stalled_worker.py` does this with the standard library's `sqlite3` and `BEGIN IMMEDIATE`.

## See it, offline

`python -m call4agents.examples.stalled_worker` runs that receiver in three modes. Each mode gets the order a stalled
worker produces (attempt 2 pays, then attempt 1 wakes up), then a later attempt 3 for the same key, then 8 threads
sending one new key at once:

```text
plain        : stalled worker -> 2 payment(s) (attempt 1 paid too); then attempt 3 -> 3; 8 callers on a new key -> 8
fence        : stalled worker -> 1 payment(s) (attempt 1 refused: stale attempt 1 (highest accepted 2)); then attempt 3 -> 2; 8 callers on a new key -> 1 to 8, by arrival order
fence+result : stalled worker -> 1 payment(s) (attempt 1 got back: paid 10 to alice (attempt 2)); then attempt 3 -> 1; 8 callers on a new key -> 1
```

- **plain**: every attempt pays.
- **fence** (attempt number only): the stalled worker is refused, but a later, higher attempt pays again, and racing
  callers pay once per higher number that arrives later. A fence alone is enough for an action you may repeat
  safely, not for a payment.
- **fence + stored result**: one payment in every case. A later attempt gets back the first result.

`tests/test_stalled_worker.py` checks these numbers, and the race 20 times per mode (fence + result: 1 payment in
20/20; plain: 8 in 20/20). Two bug re-insertions (no stored result; no attempt check) are each caught, and the no-op
control is missed.

## On the server side of a protocol

The same rule holds when the receiver is a server that claims a request key before it starts work. tomosuai-admin
pointed out on a2aproject/A2A#2693 that the claim needs a lease
([comment](https://github.com/a2aproject/A2A/issues/2693#issuecomment-7953336995)) and that the agent must not start
before the task id is bound ([comment](https://github.com/a2aproject/A2A/issues/2693#issuecomment-7971121107)). We
measured both on a fake server with a fake atomic key store (Node 24, 20 trials per row;
[lease](https://github.com/a2aproject/A2A/issues/2693#issuecomment-7954294730),
[bind first](https://github.com/a2aproject/A2A/issues/2693#issuecomment-7988649859)):

- A claim that never expires and a server that crashes after it: the agent never ran, and the client got no task
  id in 0/20.
- A 50 ms lease and a slow server that does not renew it: the agent ran twice in 20/20.
- Renewal, but one 80 ms stall (longer than the lease): twice in 20/20. Binding the task id only while the server
  still holds its claim (a fenced bind): once in 20/20.
- Binding first and starting later leaves one gap: a server that crashes between the two leaves a task that never
  runs (20/20), although the client has a task id. A run lease written with the bind, takeover by a retry, and a
  fenced start: once in 20/20. With a plain start, a stalled server ran it twice in 15 to 17 of 20 trials.

Those numbers come from the scripts posted in that thread, not from this repository's tests.

## Limits

- The receiver must be able to keep a key, a number and a result, and check them in one transaction. A receiver you
  do not control (a public payment API) usually offers the key part only (`Idempotency-Key`). Then send
  `c4a.idempotency_key()` and rely on L4k, within the provider's key lifetime (`idempotent_for=`).
- The example's receiver is SQLite on one machine. A Postgres receiver can do the same check in one statement
  (`INSERT ... ON CONFLICT (key) DO UPDATE ... WHERE stored epoch < new epoch`); that form is not tested here.
