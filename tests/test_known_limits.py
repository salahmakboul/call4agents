"""Two documented limits of 0.10.0, pinned so a change to either is noticed. Run: python -m tests.test_known_limits

D1-D3, the derived key (no key= and no c4a_key=) uses the exact values, so `1`, `1.0` and `"1"` are three different
calls and the body runs again for each (docs/GUARANTEES.md G1, "Not covered"). Planned fix: a later release. When it lands,
D2/D3 fail here on purpose: change them, the docs line and the CHANGELOG together.
D4, a caller key accepts `1.0` and `"1"` as `1` (the recorded result comes back, the body does not run).

N1-N3, a "no" after a used "yes" (docs/GUARANTEES.md G3):
N1 a new "yes" for the same call does not reopen it: the body does not run again, even when reconcile= says the
   first attempt did not happen (the no closed it);
N2 a new action with a new c4a_key and its own "yes" runs;
N3 a "no" given before any "yes" was used does not block a later "yes";
N4 without approval=True on the effect (the framework holds the approval) a "no" stops nothing: the retry runs;
N5 c4a.stop does stop that retry, and reconcile= may still return the receipt of a payment that happened."""
import sys
import tempfile
from pathlib import Path

import call4agents as c4a

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def fresh(d, n):
    c4a.init(str(Path(d) / f"record{n}.sqlite"), secret=b"known-limits-test")


def derived_key(d):
    fresh(d, 1)
    ran = []

    @c4a.effect
    def ship(qty):
        ran.append(qty)
        return f"shipped {qty}"

    with c4a.run("r-derived"):
        ship(1)
        ship(1)
        check("D1 same value again: recorded result, body ran once", len(ran) == 1, ran)
        ship(1.0)
        check("D2 derived key: 1.0 after 1 runs the body again (known limit, fix planned for a later release)", len(ran) == 2, ran)
        ship("1")
        check("D3 derived key: '1' after 1 runs the body again (known limit, fix planned for a later release)", len(ran) == 3, ran)

    fresh(d, 2)
    ran.clear()

    @c4a.effect
    def ship2(qty):
        ran.append(qty)
        return f"shipped {qty}"

    with c4a.run("r-caller-key"):
        got = [attempt(ship2, qty=q, c4a_key="order-7") for q in (1, 1.0, "1")]
        check("D4 caller key: 1.0 and '1' count as 1, recorded result back, body ran once",
              got == ["shipped 1"] * 3 and len(ran) == 1, (got, ran))


def attempt(fn, **args):
    try:
        return fn(**args)
    except Exception as e:      # noqa: BLE001 - the outcome is checked by name
        return type(e).__name__


def make_pay(ran):
    state = {"fail": True}

    @c4a.effect(approval=True, reconcile=lambda **args: None)   # the provider says: it did not happen
    def pay(amount, to):
        ran.append((amount, to))
        if state["fail"]:
            state["fail"] = False
            raise ConnectionError("reply lost")
        return "paid"
    return pay


def no_after_yes(d):
    fresh(d, 3)
    ran = []
    pay = make_pay(ran)
    with c4a.run("r-n1"):
        c4a.approve(pay, amount=10, to="alice")
        first = attempt(pay, amount=10, to="alice")
        check("N0 the first approved attempt starts (reply lost)", first == "ConnectionError", first)
        c4a.deny(pay, amount=10, to="alice")
        c4a.approve(pay, amount=10, to="alice")
        try:
            pay(amount=10, to="alice")
            outcome = "ran"
        except c4a.ApprovalRequired as e:
            outcome = type(e).__name__
        check("N1 new yes after a no does not reopen the call: refused, body did not run again",
              outcome != "ran" and len(ran) == 1, (outcome, ran))

        try:
            got = pay(amount=10, to="alice", c4a_key="second-try")
        except Exception as e:      # noqa: BLE001 - reported as a failure
            got = type(e).__name__
        check("N2 a new action (new c4a_key) with its own yes runs", got == "paid" and len(ran) == 2, (got, ran))

    fresh(d, 4)
    ran.clear()
    pay = make_pay(ran)
    with c4a.run("r-n3"):
        c4a.deny(pay, amount=10, to="alice")
        c4a.approve(pay, amount=10, to="alice")
        got = attempt(pay, amount=10, to="alice")
        check("N3 a no before any yes was used does not block a later yes", got == "ConnectionError" and len(ran) == 1, (got, ran))


def framework_holds_the_approval(d):
    for n, name, withdraw, happened in (
            (5, "N4 no approval=True: a no does not stop the retry", "deny", False),
            (6, "N5 no approval=True: a stop does stop the retry", "stop", False),
            (7, "N5 after a stop the retry still gets the receipt of a payment that happened", "stop", True)):
        fresh(d, n)
        ran = []

        @c4a.effect(name="pay", reconcile=lambda amount, to: "receipt" if happened else None)
        def pay(amount, to):
            ran.append(amount)
            if len(ran) == 1:
                raise ConnectionError("no answer")
            return "paid again"

        with c4a.run(f"r{n}"):
            attempt(pay, amount=10, to="alice")
            c4a.stop() if withdraw == "stop" else c4a.deny(pay, amount=10, to="alice")
            try:
                got = pay(amount=10, to="alice")
            except Exception as e:      # noqa: BLE001 - compared below
                got = type(e).__name__
        want = ("paid again", 2) if withdraw == "deny" else ("receipt", 1) if happened else ("RunStopped", 1)
        check(name, (got, len(ran)) == want, (got, ran))


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:   # Windows: the record file may still be open
        derived_key(d)
        no_after_yes(d)
        framework_holds_the_approval(d)
    print("test_known_limits:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
