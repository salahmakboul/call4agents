"""Documented limits, pinned so a change to either is noticed. Run: python -m tests.test_known_limits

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
N5 c4a.stop does stop that retry, and reconcile= may still return the receipt of a payment that happened.

R1-R5, an older copy of the record is put back (docs/GUARANTEES.md G1, "Not covered"; idea: junseongparkk's OWASP entry
"Recovery Replay and Authority Resurrection"):
R1 paid after the copy was made: paid again; R2 reconcile= is not asked, so it does not help;
R3 a provider that checks c4a.idempotency_key() keeps it at one payment;
R4 a yes that was withdrawn after the copy was made counts again;
R5 c4a.stop on the restored record: nothing new runs."""
import shutil
import sqlite3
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


def older_copy_put_back(d):
    def case(n, *, lookup=False, checks_key=False, withdraw=False, stop=False):
        paid, asked = [], []
        folder = Path(d) / f"restore{n}"
        folder.mkdir()

        def find(amount, to):
            asked.append(1)
            return "receipt" if paid else None

        @c4a.effect(name="pay", approval=True, reconcile=find if lookup else None)
        def pay(amount, to):
            key = c4a.idempotency_key()
            if not (checks_key and key in paid):
                paid.append(key)
            return "receipt"

        def opened(name):
            c4a.init(str(folder / name), secret=b"known-limits-test")

        opened("before.sqlite")
        with c4a.run("r-restore"):
            c4a.approve(pay, amount=10, to="alice")
        source, target = (sqlite3.connect(folder / f) for f in ("before.sqlite", "copy.sqlite"))
        source.backup(target)           # the older, genuine copy
        source.close(), target.close()
        with c4a.run("r-restore"):
            c4a.deny(pay, amount=10, to="alice") if withdraw else pay(amount=10, to="alice")
        shutil.move(folder / "copy.sqlite", folder / "restored.sqlite")
        opened("restored.sqlite")
        with c4a.run("r-restore"):
            if stop:
                c4a.stop()
            got = attempt(pay, amount=10, to="alice")
        return got, len(paid), len(asked)

    check("R1 older copy put back: paid again (known limit)", case(1)[1] == 2)
    check("R2 reconcile= is not asked after a restore: paid again (known limit)", case(2, lookup=True)[1:] == (2, 0))
    check("R3 a provider that checks the key: one payment", case(3, checks_key=True)[1] == 1)
    check("R4 a yes withdrawn after the copy counts again (known limit)", case(4, withdraw=True)[1] == 1)
    check("R5 the restored run is stopped first: nothing new runs", case(5, stop=True)[:2] == ("RunStopped", 1))


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:   # Windows: the record file may still be open
        derived_key(d)
        no_after_yes(d)
        framework_holds_the_approval(d)
        older_copy_put_back(d)
    print("test_known_limits:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
