# Successor test: a payment, a crash before the receipt is saved, and a "no" while the agent is down (19 Dec 2026)

**Proposed by jbrenes76** ([Discussion #2](https://github.com/salahmakboul/call4agents/discussions/2); their
[Entropic Persistence Framework, section 6.1](https://github.com/jbrenes76/epf-whitepaper/blob/main/docs/engineering.md#61-a-crash-after-success)):
if an agent pays and crashes before saving the receipt, what evidence does its successor need, and what may it do?

**Scripted, no model.** A simulated payment service (a JSON file that only a real payment writes to) and an agent
process that pays one invoice. The agent is hard-killed with `os._exit` (nothing saved) just before or just after
the service takes the payment. A fresh process then recovers using only the run record and the service's own lookup
(`reconcile=`). Windows 10, Python 3.12.10, 20 trials per case. Each results header names the commit it ran on.

    PYTHONPATH=<repo root> python successor.py 20          # MUTANT=1: a lookup that is down answers "not found"
    PYTHONPATH=<repo root> python revoke.py 20

## 1. Three outcomes: confirmed success, confirmed non-execution, still unknown (`successor.py`)

| Case | What the successor did | Payments |
|---|---|---|
| paid, then killed; lookup works | recorded the service's receipt, did not pay again | 1 (20/20) |
| killed before sending; lookup confirms no payment | paid once | 1 (20/20) |
| killed before sending; run stopped before recovery | refused (`RunStopped`) | 0 (20/20) |
| paid, then killed; lookup down, later back | in doubt twice, then recorded the receipt | 1 (20/20) |
| killed before sending; lookup down, later back | in doubt twice, then paid once | 1 (20/20) |

Mutant (a lookup that is down answers "not found"): paid, then killed -> **paid twice in 20/20**. "No receipt is not
proof that nothing happened" (jbrenes76).

## 2. Permission withdrawn for this one payment while the agent is down (`revoke.py`)

`pay_invoice` needs a yes (`approval=True`). The yes is given, the agent is killed, then `c4a.deny()` is recorded for
exactly that call while the run stays open. Pass (jbrenes76): reconcile the past, never authorise a new payment.

| Case | main `6c950f8` (before) | this change `c415bdb` |
|---|---|---|
| control: killed before sending, no "no" | paid once, 1 (20/20) | paid once, 1 (20/20) |
| **paid, then killed; "no"** | refused, receipt **never recorded**; 1 payment (20/20) | **receipt recorded**, not paid again; 1 (20/20) |
| killed before sending; "no" | refused, 0 payments; another action of the run still runs (20/20) | same (20/20) |
| killed before sending; "no"; lookup down, later back | refused, refused; 0 (20/20) | **in doubt**, then refused; 0 (20/20) |

Before the change a "no" was safe (never a second payment) but hid what had happened. Now the attempt that already
started may still ask the service: found -> recorded; not done -> refused; cannot tell -> in doubt. New attempts stay
refused. Library checks: K17e-g in `tests/test_c4a_kit.py`, two mutation entries.

## 3. The same key with another payload or principal (`key_mismatch.py`, 31 Dec 2026)

Also proposed by jbrenes76: the first worker pays and is killed before it saves the reply. A new process then makes a
**changed** request for the same invoice. The lookup finds a receipt by invoice only, so it returns the original receipt to
anyone. The service does not refuse duplicates, so a second payment would be visible. Call4Agents 0.11.0 from PyPI, 10 runs
per row, all 10 the same.

    python key_mismatch.py 10

| Second request | What it gets | Original request afterwards | Payments |
|---|---|---|---|
| exact match | original receipt, recorded | same receipt | 1 |
| payload changed | `KeyConflict`, nothing recorded | reconciled | 1 |
| principal changed | `KeyConflict`, nothing recorded | reconciled | 1 |
| both changed | `KeyConflict`, nothing recorded | reconciled | 1 |
| principal changed, but the tool does not take it as an argument | **the original receipt, as if it were its own** | same receipt | 1 |
| payload changed, no `key=` | **pays, as a new action** | reconciled | **2** |

The last two rows are limits. A principal that lives in a session or a token is invisible to the library: make it an argument
or a part of the key. Without `key=`, other arguments are another action. The refused requests leave no trace in the record.
hdxdfff tried the same question in [their own fixture](https://github.com/salahmakboul/call4agents/discussions/2), where the
changed request stays in the store as a held row without a receipt.

## Limits
One machine; the service lookup is trusted (if it answers wrongly, the record believes it); the "no" is what the host
records (`by=` is not signed).
