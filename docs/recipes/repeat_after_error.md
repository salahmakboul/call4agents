# Recipe: the tool raises after it paid, and the model calls it again

A refund goes through, the reply is lost, and the tool raises a timeout. The agent loop sends the error to the model.
The model reads it as "it failed" and calls the tool again. The second call has a new tool call id, so removing
repeats by call id does not help.

We learned this case from shmindmaster on [vercel/ai#26220](https://github.com/vercel/ai/issues/26220), who posted a
script that shows it.

## What we measured

`python -m tests.test_repeat_after_error` runs a fake refund that pays and then raises, and calls it a second time.
Refunds sent:

| Second call | no guard | `@c4a.effect` (default key) | `@c4a.effect(key=...)` on the order |
|---|---|---|---|
| the same input | 2 | 1 (`EffectInDoubt`) | 1 (`EffectInDoubt`) |
| the free-text `reason` is worded differently | 2 | **2** | 1 (`KeyConflict`) |
| another order (2 is correct) | 2 | 2 | 2 |

The default key is the run, the tool and **all** the arguments. A model that rewords one free-text argument makes a
new action, and the default key lets it run.

## The fix: name the action by the fields that identify it

```python
@c4a.effect(key=lambda **a: a["order_id"])
def refund(order_id: str, amount: float, reason: str) -> str:
    return bank.refund(order_id, amount, reason)
```

A repeat with the same key and the same arguments raises `EffectInDoubt`, because the first try may have paid. A
repeat with the same key and other arguments raises `KeyConflict`. Nothing is sent in either case.

## One of two approved calls fails

A person approves two calls, `transfer` and `notify`. `notify` fails, the framework drops the results of both, and the
next step runs both again on the same yes. suirindo reported this for Google ADK Java
([google/adk-java#2127](https://github.com/google/adk-java/issues/2127)); in 2.0.1 we saw up to 4 transfers for one
approval, and [a callback that stops it](https://github.com/google/adk-java/issues/2127#issuecomment-8223825828).

The test (RE4) has a Python loop that behaves the same way, with 4 steps:

| Order of the calls | no guard | `@c4a.effect` (default key) |
|---|---|---|
| `transfer`, then `notify` | 4 transfers | 1, and each repeat gets the first receipt |
| `notify`, then `transfer` | 0 | 0 |

The second row is a limit: a guard stops a repeat, but it cannot run a call that the framework never reached.

## Limits

- A key on the order alone also blocks a real second partial refund on the same order in the same run. If you allow
  those, use a refund request id that your app creates, not the model.
- The key counts inside one run (`c4a.run(...)`). Resume with the same run id.
- An action in doubt needs an answer: `reconcile=` asks the provider, or a person decides.
- The model is not run here. The test makes the second call itself.

The [same test in the Vercel AI SDK](https://github.com/vercel/ai/issues/26220#issuecomment-8068618261), with a small
wrapper that needs no library, gave the same counts (ai 7.1.4, a scripted model).
