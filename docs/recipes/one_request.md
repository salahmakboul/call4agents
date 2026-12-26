# Recipe: one request, one payment

Status: experimental. `c4a.request`, `request=True`, `same=` and `unchanged=` can still change in a 1.x release.

A customer asks for a refund. Your app gives that request an id. The refund should be paid once for that id, also
when the program dies, the reply is lost, the model uses other words, or a person already refunded by hand.

```python
import call4agents as c4a

@c4a.effect(
    request=True,                              # one action per request id, not per wording
    same=("order_id", "amount"),               # these must not change on a repeat; `reason` may
    reconcile=find_refund,                     # ask the payment service: did it happen?
    unchanged=refunded_total,                  # did anyone touch the order meanwhile?
    retry_on=(NothingWasPaid,),                # errors that prove nothing was paid
)
def refund(order_id: str, amount: float, reason: str) -> str:
    return payments.refund(order_id, amount, metadata={"request": current_request_id()})

def find_refund(order_id, amount, reason):
    try:
        found = payments.find(metadata={"request": current_request_id()})
    except ServiceDown:
        return c4a.UNKNOWN                     # cannot tell: stay in doubt
    return found.receipt if found else None    # None means: it really did not happen

def refunded_total(order_id, amount, reason):
    return payments.order(order_id).refunded_total

with c4a.run("thread-42"), c4a.request("REQ-1001"):     # the id comes from your app, never from the model
    agent.run(...)
```

`current_request_id()` is your own function. If one request can refund several lines of an order, add
`key=lambda **a: a["line_id"]`.

## What happens

`python -m tests.test_one_request` runs these cases with real process deaths and a fake payment service that accepts
every payment.

| Case | Result |
|---|---|
| The program dies after paying | the service is asked, one refund |
| The program dies before paying | one refund |
| It dies before paying, then support refunds by hand | `EffectInDoubt`: a person decides |
| The reply is lost and the model rewords the reason, or sends `20.0` for `20` | one refund |
| The reply is lost and the model changes the amount | `KeyConflict`, nothing more is paid |
| The payment service cannot be asked | `EffectInDoubt` |
| Two customers send equal requests | two refunds |
| Eight runs work on the same request at once | one refund |
| No request id | `RequestMissing`, nothing runs |

## Limits

- A request id must be unique in the run record, for all time. The run id is not part of the name.
- Request ids are compared exactly. `REQ-1` and `req-1` are two requests and pay twice.
- Put every argument that matters in `same=`. If you leave out `amount`, a repeat with another amount is not paid and
  returns the first receipt, without an error. Without `same=`, all arguments must stay the same.
- If `unchanged=` cannot read the state, let it raise. Nothing runs then.
- `unchanged=` leaves a small gap between the check and the payment. A person who refunds by hand in that moment is not
  seen. Only the payment service can close this gap, for example with an idempotency key.
- `unchanged=` reports any change of the value you return, also a harmless one. Return only what matters.
- `same=` does not loosen an approval. With `approval=True`, a new try with other words needs a new yes.
- After a crash, `reconcile=` is asked only when the first process is provably gone (see `lease=` in the API docs).

The cases follow the scenarios of [guard-bench](https://github.com/Ravjot03/guard-bench) by Ravjot03, which found that
Call4Agents 0.8.0 paid twice when the model reworded a request, and when support had refunded by hand.
