# Recipe: one request, one payment

Status: experimental. `c4a.request`, `request=True`, `same=` and `unchanged=` can still change in a 1.x release.

A customer asks for a refund. Your app gives that request an id. The refund should be paid once for that id, also
when the program dies, the reply is lost or the model uses other words. If a person refunds by hand after the tool's
first try, the tool stops and asks. Some cases still pay twice: see [Limits](#limits).

```python
import call4agents as c4a

@c4a.effect(
    request=True,                              # one action per request id, not per wording
    same=("order_id", "amount"),               # these must not change on a repeat; `reason` may
    reconcile=find_refund,                     # ask the payment service: did it happen?
    settles=120,                               # a refund can still arrive this long after a timeout (your provider's number)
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
    return found.receipt if found else None    # None: not there (believed only after `settles`)

def refunded_total(order_id, amount, reason):
    return payments.order(order_id).refunded_total

with c4a.run("thread-42"), c4a.request("REQ-1001"):     # the id comes from your app, never from the model
    agent.run(...)
```

`current_request_id()` is your own function. If one request can refund several lines of an order, add
`key=lambda **a: a["line_id"]`. The line id must come from your order data. If the model writes it ("1", then "line 1"),
both are paid.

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

**These cases still pay twice** (R16 to R18 in the test):

- One customer request reaches your app under two ids, for example an e-mail and a chat message, or a webhook sent again
  with a new id. Your app must give both the same id.
- Support refunded by hand before the tool's first try. `unchanged=` compares with the first try, not with the time of
  the customer's request. If your app knows the refunded total at that time, compare it inside the tool.
- Two tools can both refund. The tool's name is part of the action's name, so each tool pays once per request.

**Other limits**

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

## Earlier work

The parts are not our ideas. AWS Lambda
[Powertools](https://docs.aws.amazon.com/powertools/python/latest/utilities/idempotency/) lets the app choose the key and
name the fields that must not change. [Stripe](https://docs.stripe.com/api/idempotent_requests) refuses a used key with
other parameters. [Nango](https://nango.dev/blog/how-to-make-agent-tool-calls-safe-to-retry) describes both for agent
tools. The closest to `request=` with `unchanged=` is guard-bench's
[own guard](https://github.com/Ravjot03/guard-bench/blob/main/docs/own-guard.md).

The cases follow the scenarios of [guard-bench](https://github.com/Ravjot03/guard-bench) by Ravjot03, which found that
Call4Agents 0.8.0 paid twice when the model reworded a request, and when support had refunded by hand.
