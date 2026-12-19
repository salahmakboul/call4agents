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

## Limits
One machine; the service lookup is trusted (if it answers wrongly, the record believes it); the "no" is what the host
records (`by=` is not signed).
