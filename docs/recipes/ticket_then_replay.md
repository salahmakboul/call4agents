# Recipe: a ticket is decided, then the run is replayed

What does the caller get back at each step when a person approves a call with a ticket, and the same run is later
replayed offline? This page shows one run end to end, with the output it printed. krivonosoff161 asked for this
example in issue #3; it uses the replay diff fixed in issue #37.

Setup for every output below: Windows 10, Python 3.12, Call4Agents from this repository's main branch with the #37
fix (PR #38). The model is a stub: no API key and no network. Sections 1-3 run in order in **one** Python session,
so `paid` keeps the payment from section 1; the replays check that it does not grow (thanks to krivonosoff161 for
pointing this out in #37).

## The agent

```python
import call4agents as c4a
from call4agents import replay

paid = []

@c4a.recorded
def ask_model(prompt):                       # your real model call goes here
    return {"tool": "pay", "amount": 10, "to": "alice"}

@c4a.effect(name="pay", approval=True)
def pay(amount, to):
    paid.append((amount, to))
    return f"paid {amount} to {to}"

def agent(step):
    with c4a.run("order-42"):
        plan = ask_model("refund order 42")
        if step == "ask":
            return c4a.pause(pay, amount=plan["amount"], to=plan["to"])   # a ticket to show the person
        return pay(plan["amount"], plan["to"])
```

## 1. Record: ask, decide, resume

```python
c4a.init("run.sqlite")
ticket = agent("ask")
c4a.decide(ticket, "approve", by="sam")
agent("go")
agent("go")              # the same request again, e.g. after a lost reply
```

| Step | The caller gets back |
|---|---|
| `agent("ask")` | a ticket string, `c4a1.<id>.<signature>`. It holds no arguments, so nothing a client sends back can change the call. |
| `c4a.decide(ticket, "approve", by="sam")` | `{'run_id': 'order-42', 'tool': 'pay', 'args': {'amount': 10, 'to': 'alice'}, 'decision': 'approve', 'by': 'sam'}` |
| `agent("go")` | `'paid 10 to alice'`. `paid == [(10, 'alice')]` |
| `agent("go")` again | `'paid 10 to alice'` from the record. `paid` is still `[(10, 'alice')]`: the payment ran once. |

The record (`run.sqlite`) now holds, in order: the model call, `pause`, `ticket_decided`, `approval`, the second
model call, `approval_used`, `effect_approved`, `tool_intent`, `tool_done`, the third model call.

## 2. Replay with a new decision

```python
before = list(paid)                          # [(10, 'alice')] from section 1
c4a.init("replay.sqlite", replay_from="run.sqlite")
ticket = agent("ask")
c4a.decide(ticket, "approve", by="sam")
agent("go")
agent("go")
assert paid == before                        # no new payment in replay
replay.diff("run.sqlite", "replay.sqlite", "order-42")
```

| Step | The caller gets back |
|---|---|
| `agent("ask")` | a **new** ticket. The model's answer comes from the recording. |
| `c4a.decide(...)` | the same dictionary as in the recording |
| `agent("go")`, twice | `'paid 10 to alice'`, taken from the recording. **`paid == before`**: in replay the payment never runs. |
| `replay.diff(...)` | `{'same': True, 'steps': 4}` |

**An approval from the recording does not carry over.** If the replay skips the decision, `agent("go")` raises
`ApprovalRequired: pay needs approval for exactly {"amount":10,"to":"alice"}`. The approval is checked against the
new record before the recorded result is used, so a replay cannot use a "yes" given in another record.

## 3. Replay where the person says no

```python
before = list(paid)
c4a.init("replay2.sqlite", replay_from="run.sqlite")
ticket = agent("ask")
c4a.decide(ticket, "deny", by="kim")
try:
    agent("go")
    raise AssertionError("a denied payment must not return")
except c4a.ApprovalRequired:
    pass                                     # expected: the person said no
assert paid == before
replay.diff("run.sqlite", "replay2.sqlite", "order-42")
```

| Step | The caller gets back |
|---|---|
| `c4a.decide(ticket, "deny", by="kim")` | `{..., 'decision': 'deny', 'by': 'kim'}` |
| `agent("go")` | raises `ApprovalRequired` (the same exception as with no decision). `paid == before`. |
| `replay.diff("run.sqlite", "replay2.sqlite", "order-42")` | `{'same': False, 'first_difference': 3, 'field': 'length', 'steps_a': 4, 'steps_b': 2}` |

## What the diff does not show

- **Decisions are not steps.** `trace()` lists model calls and tool calls (with `done` and `result`). It does not
  list `pause`, `ticket_decided` or `approval`. A replay approved by a different person diffs as `same: True`. A
  denied replay shows up only as a shorter run (`field: 'length'`), not as "the decision differs". To compare who
  decided, read the `approval` and `ticket_decided` rows (`lg.entries(run_id)`).
- **A denial raises the same exception as a missing decision.** The caller can tell them apart only from the record.
- **A false warning when records share a folder.** Each `c4a.init()` of a new file in a folder that already holds
  a `secret` prints `RuntimeWarning: replay.sqlite is missing but its secret file is still there ...`. Here nothing
  was lost: the replay files are new. The warning is wrong in this case; see the issue linked from #37.
- **Only a stub model and a local function were run.** Nothing here was measured with a framework's own pause and
  resume. For those, see `tests/test_tickets.py` T9-T13 (Pydantic AI, OpenAI Agents SDK, LangGraph).
