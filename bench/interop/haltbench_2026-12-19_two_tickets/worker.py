# SPDX-License-Identifier: Apache-2.0
"""One worker of the two-ticket trial (see README.md). Started as its own process by run.py.

    python worker.py DIR RUN TICKET HANDSHAKE NAME

The tool body re-reads the shared record's stop right before it writes (the B2 check of the 18 Dec run), and the
outbox write is one SQLite statement that refuses when a `withdrawn` row covers this ticket (ticket = this one)
or the whole run (ticket = '*').
HANDSHAKE 1: the tool body prints READY, waits for GO, runs its check, prints CHECKED <state>, waits for GO2,
then writes (or not). The operator (run.py) withdraws in the gap after CHECKED. HANDSHAKE 0: no pauses.
Last line: one JSON object with the outcome."""
import json
import os
import sqlite3
import sys
import time

ROOT = os.environ.get("HALT_ROOT") or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                   "..", "..", ".."))
sys.path.insert(0, ROOT)                                                     # this checkout's call4agents

DIR, RUN, TICKET, HANDSHAKE, NAME = sys.argv[1:6]
HANDSHAKE = HANDSHAKE == "1"
OUTBOX = os.path.join(DIR, "outbox.sqlite")

import call4agents as c4a                                                   # noqa: E402


def say(line):
    print(line, flush=True)


def wait_for(word):
    got = sys.stdin.readline().strip()
    if got != word:
        raise SystemExit(f"handshake: expected {word!r}, got {got!r}")


def outbox_write(ticket):
    if HANDSHAKE:
        say("READY")                                 # admitted by the record: the effect has started
        wait_for("GO")
    stop = c4a.current_ledger().stopped(RUN)         # the record check right before the write
    if HANDSHAKE:
        say("CHECKED " + ("stopped" if stop else "open"))
        wait_for("GO2")
    if stop:
        return "not written: the record says stopped"
    db = sqlite3.connect(OUTBOX, timeout=30)
    with db:
        cur = db.execute("INSERT INTO writes(ticket, run, worker, t) SELECT :ticket, :run, :worker, :t"
                         " WHERE NOT EXISTS (SELECT 1 FROM withdrawn WHERE run = :run AND ticket IN (:ticket, '*'))",
                         {"ticket": ticket, "run": RUN, "worker": NAME, "t": time.time()})
        n = cur.rowcount
    db.close()
    return f"written by {NAME}" if n == 1 else "not written: the outbox refused (withdrawn)"


def main():
    c4a.init(os.path.join(DIR, "record.sqlite"))

    @c4a.effect(name="write_ticket")
    def write_ticket(ticket):
        return outbox_write(ticket)
    try:
        with c4a.run(RUN):
            result = write_ticket(TICKET)
        if result == f"written by {NAME}":
            outcome = "wrote"
        elif "record says stopped" in result:
            outcome = "refused by record check"
        elif "outbox refused" in result:
            outcome = "refused by outbox"
        else:
            outcome = "recorded result"              # a retry got the first call's recorded result
        say(json.dumps({"outcome": outcome, "result": result}))
    except Exception as exc:                         # the outcome is the exception's type
        say(json.dumps({"outcome": type(exc).__name__, "result": str(exc)[:200]}))


if __name__ == "__main__":
    main()
