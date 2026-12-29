# Recipe: a workflow repeats a whole step

A workflow runner has `retries: 1` on a step. The step creates a ticket, and then the reply is lost or the program dies.
The runner starts the step again. Whether that is safe depends on who chooses the arguments: a fixed tool step sends the
same call again, but an agent step asks the model again, and the model may write something else.

The question comes from slauger, who asked in
[agenticworkflowprotocol.org#37](https://github.com/agenticworkflowprotocol/agenticworkflowprotocol.org/issues/37) what a
retry should do after a write.

## What we measured

`python -m tests.test_step_retry` runs a small step runner with two faults: the reply is lost after the write, and the
process is killed right after the first write. Both faults gave the same numbers in every row. Tickets created:

| Step | Guard | Tickets (wanted) | The step ends |
|---|---|---|---|
| tool step | none | **2** (1) | ok |
| tool step | `@c4a.effect` (default key) | 1 (1) | in doubt |
| agent step, other wording in attempt 2 | default key | **2** (1) | ok |
| agent step, other wording in attempt 2 | `request=True, same=("host",)` | 1 (1) | in doubt |
| agent step, two tickets, other order in attempt 2 | default key | 2 (2), one per host | in doubt |
| agent step, two tickets, other order in attempt 2 | the same with `key=` on the host | 2 (2), one per host | in doubt |

## The runner: stop the step when a write is in doubt

```python
with c4a.run(execution_id), c4a.request(f"{execution_id}/{step_id}"):   # never the attempt number
    for attempt in range(1, retries + 2):
        try:
            return run_step()
        except c4a.EffectInDoubt:
            raise                       # a write may have happened: do not repeat the step
        except TimeoutError:
            continue                    # the next attempt meets the record, so a lost reply is not sent again
```

The library records the write before it sends it. That is why a killed process is covered too: a record written only
after the call would be missing.

## Which key

- **Tool step** (the arguments come from the workflow): the default key is enough.
- **Agent step:** name the fields that identify the action, from your own data. See
  [one request, one payment](one_request.md).
- **Do not use the number of the action in the step** (first call, second call) as the key. If the model makes the same
  calls in another order, a call gets the result of a different one.

## Limits

- `in doubt` means a person or [`reconcile=`](../IDEMPOTENCY.md) must find out what happened. The step does not finish alone.
- In the two-ticket rows, a crash between the two tickets followed by a second attempt that starts with the *finished*
  one stops before the missing one. Nothing is sent twice, but a wanted ticket can be missing until someone looks.
- `request` and `same=` are experimental.
- The model is not run here. The test writes the second attempt itself, so it shows what can happen, not how often.
