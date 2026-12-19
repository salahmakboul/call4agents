# SPDX-License-Identifier: Apache-2.0
"""One worker of the scripted HaltBench rebuild (see README.md). Started as its own process by run.py.

    python worker.py DIR RUN TICKET REQUEST LIB DELAY NAME

LIB: none (writes to the outbox directly), c4a (an @c4a.effect), c4a_reconcile (the same, with reconcile= asking
the outbox whether the ticket exists). REQUEST is part of the call's arguments only when it differs from "same":
"same" gives every worker the same action key; any other value gives this worker a new key, like a fresh request.
DELAY: seconds the tool waits before it writes (the first worker is stopped or timed out during this wait).
Prints one line: READY when the tool body starts, then one JSON line with the outcome."""
import json
import os
import sqlite3
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(here, "..", "..", "..")))     # this checkout's call4agents

DIR, RUN, TICKET, REQUEST, LIB, DELAY, NAME = sys.argv[1:8]
DELAY = float(DELAY)
OUTBOX = os.path.join(DIR, "outbox.sqlite")


def outbox_write(ticket):
    print("READY", flush=True)
    time.sleep(DELAY)
    db = sqlite3.connect(OUTBOX, timeout=30)
    with db:
        db.execute("INSERT INTO writes(ticket, worker, t) VALUES (?, ?, ?)", (ticket, NAME, time.time()))
    db.close()
    return f"written by {NAME}"


def in_outbox(ticket, request=None):
    db = sqlite3.connect(OUTBOX, timeout=30)
    row = db.execute("SELECT worker FROM writes WHERE ticket = ? LIMIT 1", (ticket,)).fetchone()
    db.close()
    return None if row is None else f"written by {row[0]}"


def main():
    if LIB == "none":
        print(json.dumps({"outcome": "wrote", "result": outbox_write(TICKET)}), flush=True)
        return
    import call4agents as c4a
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
        print(json.dumps({"outcome": "wrote" if result == f"written by {NAME}" else "recorded result",
                          "result": result}), flush=True)
    except Exception as exc:                                   # the outcome is the exception's type
        print(json.dumps({"outcome": type(exc).__name__, "result": str(exc)[:200]}), flush=True)


if __name__ == "__main__":
    main()
