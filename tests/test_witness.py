"""witness= (experimental): an older copy of the run record is noticed. Run: python -m tests.test_witness
Every start is a new process. The fake bank is a text file that is never put back; payments are its lines.

W1 control, no witness: an older copy put back pays twice (the documented limit)
W2 with a witness: the older copy is refused, one payment
W3 a withdrawn yes does not come back with the older copy
W4 a normal restart is not refused and returns the recorded result
W5 killed after the record's commit and before the witness: not refused, the action is in doubt and does not run
W6 finished runs moved to the archive: not refused
W7 an older copy that was used without the witness, and is longer now: refused
W8 the record is deleted: refused instead of a new empty record
W9 the older copy is put back under a running program: its next action is refused
W10 a witness in the record's folder, or with PostgreSQL, is refused
W11 six processes at once, 60 actions: no false refusal, each runs once, the witness ends at the last row
W12 a documented limit: record and witness put back together are not noticed, it pays twice
W13 the witness only goes up, also when two processes report in the wrong order
W14 a "no" written by a program without the witness is known after the next start with it
W15 a row written by another process in the middle of a start does not make the next start refuse
W16 a row whose commit failed (a full disk) is never reported to the witness: no false refusal later"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import call4agents as c4a
from call4agents.ledger import LedgerError, _RecordConnection, _Witness
from call4agents.ops import archive

ROOT = str(Path(c4a.__file__).resolve().parents[1])
FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def make_pay():
    @c4a.effect(name="w.pay", approval=True)
    def pay(invoice):
        with open("bank.txt", "a", encoding="utf-8") as f:
            f.write(invoice + "\n")
        return "receipt"
    return pay


def child(what, witness):
    if what == "killed":                                      # dies between the record's commit and the witness
        real = _Witness.advance
        _Witness.advance = lambda self, row, mark: os._exit(9) if armed else real(self, row, mark)
    armed = False
    try:
        c4a.init("record/ledger.sqlite", witness=witness or None)
    except c4a.OlderCopy:
        return print("OlderCopy")
    if what.startswith("many"):
        @c4a.effect(name="w.send")
        def send(n):
            with open(f"bank-{what}-{n}.txt", "x", encoding="utf-8"):
                return "sent"
        with c4a.run(what):
            return print(sum(send(n) == "sent" for n in range(10)))
    pay = make_pay()
    with c4a.run("job"):
        if what == "approve":
            c4a.approve(pay, invoice="A")
        elif what == "deny":
            c4a.deny(pay, invoice="A")
        else:
            armed = what == "killed"
            try:
                print(pay(invoice="A"))
            except Exception as exc:                          # the name is the result of this step
                print(type(exc).__name__)


def go(what, witness="outside/w.sqlite", code=0):
    p = subprocess.run([sys.executable, "-m", "tests.test_witness", what, witness], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": ROOT}, timeout=120)
    assert p.returncode == code, p.stderr[-800:]
    return p.stdout.strip()


def put_back(name):
    shutil.rmtree(name)
    shutil.copytree(name + "-copy", name)


def paid():
    return len(Path("bank.txt").read_text(encoding="utf-8").split()) if Path("bank.txt").exists() else 0


def world(fn):
    home = os.getcwd()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        os.chdir(d)
        try:
            return fn()
        finally:
            os.chdir(home)


def start(witness="outside/w.sqlite"):
    go("approve", witness)
    shutil.copytree("record", "record-copy")
    if witness:
        shutil.copytree("outside", "outside-copy")


def w1():
    start("")
    first = go("pay", "")
    put_back("record")
    return first, go("pay", ""), paid()


def w2():
    start()
    first = go("pay")
    put_back("record")
    return first, go("pay"), paid()


def w3():
    start()
    go("deny")
    put_back("record")
    return go("pay"), paid()


def w4():
    start()
    return go("pay"), go("pay"), go("pay"), paid()


def w5():
    start()
    go("killed", code=9)
    return go("pay"), paid()


def w6():
    start()
    go("pay")
    moved = archive("record/ledger.sqlite", "old.sqlite", 0)["runs_moved"]
    return moved, go("pay"), paid()


def w7():
    start()
    go("pay")
    put_back("record")
    for _ in range(3):
        go("deny", "")
    rows = sqlite3.connect("record/ledger.sqlite").execute("SELECT MAX(seq) FROM entries").fetchone()[0]
    seen = sqlite3.connect("outside/w.sqlite").execute("SELECT row FROM witness").fetchone()[0]
    return rows >= seen, go("pay"), paid()


def w8():
    start()
    go("pay")
    shutil.rmtree("record")
    return go("pay"), paid()


def w9():
    # The program keeps the record open; the older content is put back with SQLite's own backup call.
    c4a.init("record/ledger.sqlite", witness="outside/w.sqlite")
    pay = make_pay()
    with c4a.run("job"):
        c4a.approve(pay, invoice="A")
        old = sqlite3.connect("old.sqlite")
        live = sqlite3.connect("record/ledger.sqlite")
        live.backup(old)
        first = pay(invoice="A")
        old.backup(live)
        old.close(), live.close()
        try:
            second = pay(invoice="A")
        except c4a.OlderCopy:
            second = "OlderCopy"
    c4a.current_ledger()._conn().close()
    return first, second, paid()


def w10():
    out = []
    for path, witness in (("record/l.sqlite", "record/w.sqlite"), ("record/l.sqlite", "record/deep/w.sqlite"),
                          ("postgresql://127.0.0.1:1/x", "w.sqlite")):
        try:
            c4a.init(path, witness=witness)
            out.append("accepted")
        except (LedgerError, ValueError) as exc:
            out.append(type(exc).__name__)
    return out


def w11():
    got = [None] * 6

    def one(i):
        got[i] = go(f"many{i}")
    threads = [threading.Thread(target=one, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    rows = sqlite3.connect("record/ledger.sqlite").execute(
        "SELECT MAX(seq) FROM entries WHERE kind <> 'tool_done'").fetchone()[0]
    seen = sqlite3.connect("outside/w.sqlite").execute("SELECT row FROM witness").fetchone()[0]
    return got, len(list(Path(".").glob("bank-many*"))), rows == seen


def w12():
    start()
    go("pay")
    put_back("record")
    put_back("outside")
    return go("pay"), paid()


def w13():
    w = _Witness("outside/w.sqlite", Path("record/l.sqlite"))
    w.advance(5, "five")
    w.advance(3, "three")
    return w.read()


def w14():
    start()
    go("deny", "")
    c4a.init("record/ledger.sqlite", witness="outside/w.sqlite")._conn().close()
    put_back("record")
    return go("pay"), paid()


def w15():
    go("many0", "")                                          # rows exist, the witness is used for the first time
    wrote = []

    def execute(self, sql, *args):                            # another process writes just before the last row is read
        if "ORDER BY seq DESC LIMIT 1" in sql and not wrote:
            wrote.append(go("many1", ""))
        return sqlite3.Connection.execute(self, sql, *args)
    _RecordConnection.execute = execute
    try:
        c4a.init("record/ledger.sqlite", witness="outside/w.sqlite")._conn().close()
    finally:
        del _RecordConnection.execute
    return wrote, go("many2")


def w16():
    led = c4a.init("record/ledger.sqlite", witness="outside/w.sqlite")
    led.append("r", "note", "first")
    conn, before = led._conn(), led._witness.read()
    conn.execute("PRAGMA foreign_keys=ON")                    # a real failure of the COMMIT itself
    conn.execute("CREATE TEMP TABLE parent (id INTEGER PRIMARY KEY)")
    conn.execute("CREATE TEMP TABLE kid (id INTEGER REFERENCES parent DEFERRABLE INITIALLY DEFERRED)")
    try:
        with conn:
            led._insert(conn, "r", "note", "lost")
            conn.execute("INSERT INTO kid VALUES (1)")
        failed = False
    except sqlite3.IntegrityError:
        failed = True
    with conn:                                                # the next transaction only reads
        rows = conn.execute("SELECT count(*) FROM entries WHERE key = 'lost'").fetchone()[0]
    same = led._witness.read() == before
    conn.close()
    try:
        c4a.init("record/ledger.sqlite", witness="outside/w.sqlite")._conn().close()
        return failed, rows, same, "starts"
    except c4a.OlderCopy:
        return failed, rows, same, "OlderCopy"


def main():
    for name, fn, want in (
            ("W1 control: without a witness an older copy put back pays twice", w1, ("receipt", "receipt", 2)),
            ("W2 with a witness the older copy is refused: one payment", w2, ("receipt", "OlderCopy", 1)),
            ("W3 a withdrawn yes does not come back with the older copy", w3, ("OlderCopy", 0)),
            ("W4 a normal restart returns the recorded result, no refusal", w4, ("receipt",) * 3 + (1,)),
            ("W5 killed between the record and the witness: in doubt, not refused, not run", w5, ("EffectInDoubt", 0)),
            ("W6 runs moved to the archive are not taken for an older copy", w6, (1, "ApprovalRequired", 1)),
            ("W7 an older copy that was used and is longer now is refused", w7, (True, "OlderCopy", 1)),
            ("W8 a deleted record is refused, not replaced by an empty one", w8, ("OlderCopy", 1)),
            ("W9 put back under a running program: the next action is refused", w9, ("receipt", "OlderCopy", 1)),
            ("W10 a witness in the record's folder or with PostgreSQL is refused", w10,
             ["LedgerError", "LedgerError", "ValueError"]),
            ("W11 six processes, 60 actions: no false refusal, each once", w11, (["10"] * 6, 60, True)),
            ("W12 limit: record and witness put back together are not noticed", w12, ("receipt", 2)),
            ("W13 the witness only goes up", w13, (5, "five")),
            ("W14 a no written without the witness is known after the next start", w14, ("OlderCopy", 0)),
            ("W15 a row written in the middle of a start does not make the next start refuse", w15, (["10"], "10")),
            ("W16 a row whose commit failed is not reported to the witness", w16, (True, 0, True, "starts"))):
        got = world(fn)
        check(name, got == want, got)
    print("test_witness: " + ("all passed" if not FAILED else f"{len(FAILED)} FAILED"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(child(*sys.argv[1:]) if len(sys.argv) == 3 else main())
