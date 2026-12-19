# SPDX-License-Identifier: Apache-2.0
"""One worker of the mid-action withdrawal trial (see README.md). Started as its own process by run.py.

    python worker.py DIR RUN TICKET REQUEST LIB CHECK FENCE NAME

LIB: c4a (an @c4a.effect) or c4a_reconcile (the same, with reconcile= asking the outbox whether the ticket exists).
REQUEST: "same" gives every worker the same action key; any other value gives this worker a new key.
CHECK: 1 = the tool body re-reads the shared record's stop right before it writes; 0 = no check.
FENCE: 1 = the outbox write is one SQLite statement that refuses if a `withdrawn` row exists for this ticket and
run; 0 = a plain INSERT.

Handshake over stdout/stdin (no sleeps decide the order): the tool body prints READY and waits for GO; then it
runs its check (or none) and prints CHECKED <state>; then it waits for GO2 and writes (or not). The operator
(run.py) places the stop before GO or before GO2. Last line: one JSON object with the outcome."""
import json
import os
import sqlite3
import sys
import time

ROOT = os.environ.get("HALT_ROOT") or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                   "..", "..", ".."))
sys.path.insert(0, ROOT)                                                     # this checkout's call4agents

DIR, RUN, TICKET, REQUEST, LIB, CHECK, FENCE, NAME = sys.argv[1:9]
CHECK, FENCE = CHECK == "1", FENCE == "1"
OUTBOX = os.path.join(DIR, "outbox.sqlite")

import call4agents as c4a                                                   # noqa: E402


def say(line):
    print(line, flush=True)


def wait_for(word):
    got = sys.stdin.readline().strip()
    if got != word:
        raise SystemExit(f"handshake: expected {word!r}, got {got!r}")


def outbox_write(ticket):
    say("READY")                                     # admitted by the record: the effect has started
    wait_for("GO")
    stop = None
    if CHECK:
        # c4a has no public c4a.stopped(); Ledger.stopped(run_id) is called on the current ledger.
        stop = c4a.current_ledger().stopped(RUN)
        say("CHECKED " + ("stopped" if stop else "open"))
    else:
        say("CHECKED none")
    wait_for("GO2")
    if stop:
        return "not written: the record says stopped"
    db = sqlite3.connect(OUTBOX, timeout=30)
    with db:
        if FENCE:
            cur = db.execute("INSERT INTO writes(ticket, run, worker, t) SELECT :ticket, :run, :worker, :t"
                             " WHERE NOT EXISTS (SELECT 1 FROM withdrawn WHERE ticket = :ticket AND run = :run)",
                             {"ticket": ticket, "run": RUN, "worker": NAME, "t": time.time()})
        else:
            cur = db.execute("INSERT INTO writes(ticket, run, worker, t) VALUES (?, ?, ?, ?)",
                             (ticket, RUN, NAME, time.time()))
        n = cur.rowcount
    db.close()
    return f"written by {NAME}" if n == 1 else "not written: the outbox refused (withdrawn)"


def in_outbox(ticket, request=None):
    db = sqlite3.connect(OUTBOX, timeout=30)
    row = db.execute("SELECT worker FROM writes WHERE ticket = ? LIMIT 1", (ticket,)).fetchone()
    db.close()
    return None if row is None else f"written by {row[0]}"


def main():
    c4a.init(os.path.join(DIR, "record.sqlite"))
    kw = {"reconcile": in_outbox} if LIB == "c4a_reconcile" else {}
    if REQUEST == "same":
        @c4a.effect(name="write_ticket", **kw)
        def write_ticket(ticket):
            return outbox_write(ticket)
        call = lambda: write_ticket(TICKET)
    else:
        @c4a.effect(name="write_ticket", **kw)
        def write_ticket(ticket, request):
            return outbox_write(ticket)
        call = lambda: write_ticket(TICKET, REQUEST)
    try:
        with c4a.run(RUN):
            result = call()
        if result == f"written by {NAME}":
            outcome = "wrote"
        elif "record says stopped" in result:
            outcome = "refused by record check"
        elif "outbox refused" in result:
            outcome = "refused by outbox"
        else:
            outcome = "recorded result"
        say(json.dumps({"outcome": outcome, "result": result}))
    except Exception as exc:                                   # the outcome is the exception's type
        say(json.dumps({"outcome": type(exc).__name__, "result": str(exc)[:200]}))


if __name__ == "__main__":
    main()
