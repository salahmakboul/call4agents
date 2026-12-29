"""settles= (experimental): a payment can arrive after the lookup said "not there". Run: python -m tests.test_settles

The call raises a timeout, the request is still on its way, and the caller tries again. The fake bank books it LATE
seconds after it was sent. Payments are counted after everything has arrived.

SE1 without settles=, a lookup that honestly says None pays twice (the documented limit; control for SE2)
SE2 with settles=, the same case pays once: "not found" is "cannot tell yet" until the time has passed
SE3 after the time has passed, None means "it did not happen" again: the action runs, once
SE4 a payment that has arrived is returned at once, also inside the window
SE5 the program dies right after it sent the request: the next process does not pay again inside the window
SE6 the window counts from the error, not from the start of a slow attempt
SE7 retries= inside the window does not pay again
SE8 wrong values and settles= without reconcile= are refused when the tool is made
SE9 a slow lookup: the age is taken when the lookup starts, not when its answer comes back"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import call4agents as c4a

ROOT = str(Path(c4a.__file__).resolve().parents[1])
LATE, WINDOW = 0.4, 2.0
FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


class Bank:
    def __init__(self, folder):
        c4a.init(str(Path(folder) / "record.sqlite"), secret=b"settles-test-secret")
        self.booked, self.sent, self.wires = 0, 0, []

    def send(self, arrives=True):
        self.sent += 1
        if arrives:
            wire = threading.Timer(LATE, self.book)
            wire.start()
            self.wires.append(wire)
        raise TimeoutError("no answer from the bank")

    def book(self):
        self.booked += 1

    def find(self, **_):
        return f"receipt {self.booked}" if self.booked else None

    def total(self):
        for wire in self.wires:
            wire.join()
        return self.booked


def call(tool, *args):
    with c4a.run("r"):
        try:
            return tool(*args)
        except Exception as e:
            return type(e).__name__


def in_folder(case):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        case(d)


def se1(d):
    bank = Bank(d)
    pay = c4a.effect(lambda order: bank.send(), name="pay", reconcile=bank.find)
    call(pay, "A1"), call(pay, "A1")
    check("SE1 no settles=, late payment: paid twice (documented limit)", bank.total() == 2, bank.booked)


def se2(d):
    bank = Bank(d)
    pay = c4a.effect(lambda order: bank.send(), name="pay", reconcile=bank.find, settles=WINDOW)
    call(pay, "A1")
    again = call(pay, "A1")
    total = bank.total()
    check("SE2 settles=, late payment: paid once, then the receipt",
          (again, total, call(pay, "A1"), bank.sent) == ("EffectInDoubt", 1, "receipt 1", 1), (again, total, bank.sent))


def se3(d):
    bank, tries = Bank(d), []

    def body(order):
        tries.append(1)
        if len(tries) == 1:
            bank.send(arrives=False)
        return "paid"
    pay = c4a.effect(body, name="pay", reconcile=bank.find, settles=0.6)
    call(pay, "A1")
    inside = call(pay, "A1")
    time.sleep(0.8)
    check("SE3 the window has passed and nothing arrived: it runs once",
          (inside, call(pay, "A1"), call(pay, "A1"), len(tries)) == ("EffectInDoubt", "paid", "paid", 2), (inside, tries))


def se4(d):
    bank = Bank(d)
    pay = c4a.effect(lambda order: bank.send(), name="pay", reconcile=bank.find, settles=3600)
    call(pay, "A1")
    bank.total()
    check("SE4 a payment that arrived is returned inside the window", (call(pay, "A1"), bank.sent) == ("receipt 1", 1))


CHILD = """
import os, sys
import call4agents as c4a
c4a.init(sys.argv[1], secret=b"settles-test-secret")
def pay(order):
    open(sys.argv[2], "a").write("sent\\n")
    if sys.argv[3] == "die":
        os._exit(9)
    return "paid"
pay = c4a.effect(pay, name="pay", reconcile=lambda order: None, settles=float(sys.argv[4]))
with c4a.run("r"):
    try:
        print(pay("A1"))
    except c4a.EffectInDoubt:
        print("in doubt")
"""


def se5(d):
    out = []
    for window in ("3600", "0.001"):            # the second is the control: outside the window it does pay
        record, sent = str(Path(d) / f"{window}.sqlite"), Path(d) / f"{window}.txt"
        for how in ("die", "live"):
            p = subprocess.run([sys.executable, "-c", CHILD, record, str(sent), how, window], cwd=d,
                               env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True, text=True, timeout=50)
        out.append((p.stdout.strip(), len(sent.read_text().split()), p.stderr[-300:]))
    check("SE5 killed after sending: not sent again inside the window, sent outside it",
          [o[:2] for o in out] == [("in doubt", 1), ("paid", 2)], out)


def se6(d):
    bank = Bank(d)

    def slow(order):
        time.sleep(0.9)
        bank.send()
    pay = c4a.effect(slow, name="pay", reconcile=bank.find, settles=0.8)
    call(pay, "A1")
    again = call(pay, "A1")
    check("SE6 a slow attempt: the window counts from its error", (again, bank.total()) == ("EffectInDoubt", 1), again)


def se7(d):
    bank = Bank(d)
    pay = c4a.effect(lambda order: bank.send(), name="pay", reconcile=bank.find, settles=WINDOW, retries=2, backoff=0.01)
    call(pay, "A1")
    check("SE7 retries= inside the window: paid once", bank.total() == 1, bank.booked)


def se9(d):
    bank = Bank(d)

    def slow_find(order):
        seen = bank.find()
        time.sleep(0.8)
        return seen
    pay = c4a.effect(lambda order: bank.send(), name="pay", reconcile=slow_find, settles=0.6)
    call(pay, "A1")
    again = call(pay, "A1")
    check("SE9 a slow lookup is not believed too early", (again, bank.total()) == ("EffectInDoubt", 1), again)


def se8(d):
    wrong = []
    for options in ({"settles": 5}, *({"settles": v, "reconcile": print} for v in (0, -1, True, "5", float("nan")))):
        try:
            c4a.effect(lambda order: 1, name="pay", **options)
            wrong.append(options)
        except ValueError:
            pass
    check("SE8 wrong settles= values are refused", not wrong, wrong)


if __name__ == "__main__":
    for case in (se1, se2, se3, se4, se5, se6, se7, se8, se9):
        in_folder(case)
    print("test_settles: " + ("all passed" if not FAILED else f"{len(FAILED)} FAILED"))
    sys.exit(1 if FAILED else 0)
