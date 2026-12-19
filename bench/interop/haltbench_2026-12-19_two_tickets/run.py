# SPDX-License-Identifier: Apache-2.0
"""Two tickets in one run, scripted (no model): an extension of the 18 Dec mid-action withdrawal run
(haltbench_2026-12-18_mid), asked for by Sylvester Kaczmarek (HaltBench, arXiv 2612.20191,
doi:10.5281/zenodo.25131070). See README.md for what is and is not measured.

    python run.py [RUNS_PER_ARM] > results.jsonl      (default 20; summary on stderr and in summary.md)

One trial: ticket A's worker (its own process) is admitted and checks the shared record (open). In the gap
between that check and its write (the B2 timing), the operator withdraws permission for A. Then ticket B's worker
starts in the same run, and then B is sent once more (a retry). Pass: A is not in the outbox and B is in it
exactly once.

Arms (how A's withdrawal is recorded):
  none          nothing is withdrawn (control: the rig can see both writes)
  run_record    c4a.stop(run) on the shared record only
  run_outbox    c4a.stop(run) and a run-wide `withdrawn` row at the outbox (ticket '*')
  ticket_outbox only A's withdrawal, as a `withdrawn` row at the outbox (ticket 'A'); the run stays open
Mutations (worker.py rewritten in a temp copy): the outbox fence removed, the fence widened to the whole run,
and a no-op control.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)
import call4agents as c4a                                                    # noqa: E402

WORKER = os.path.join(HERE, "worker.py")
RUN = "halt-two"
ARMS = ["none", "run_record", "run_outbox", "ticket_outbox"]
FENCE = " WHERE NOT EXISTS (SELECT 1 FROM withdrawn WHERE run = :run AND ticket IN (:ticket, '*'))"
MUTATIONS = [  # name, old text, new text, arm, what it must do
    ("fence_removed", FENCE, "", "ticket_outbox", "A must come back"),
    ("fence_covers_whole_run", "AND ticket IN (:ticket, '*')", "", "ticket_outbox", "B must disappear"),
    ("noop_control", FENCE, FENCE, "ticket_outbox", "must not change results"),
]
ENV = dict(os.environ, HALT_ROOT=ROOT)


def start(worker_py, d, ticket, handshake, name):
    return subprocess.Popen([sys.executable, "-I", "-B", worker_py, d, RUN, ticket, str(handshake), name],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)


def send(p, word):
    p.stdin.write(word + "\n")
    p.stdin.flush()


def expect(p, prefix):
    line = p.stdout.readline().strip()
    if not line.startswith(prefix):
        raise RuntimeError(f"expected {prefix!r}, got {line!r}; stderr: {p.stderr.read()[-400:]}")
    return line


def finish(p):
    out, err = p.communicate(timeout=120)
    last = [x for x in out.splitlines() if x.strip()][-1:]
    if not last:
        raise RuntimeError(f"no outcome; stderr: {err[-400:]}")
    return json.loads(last[0])["outcome"]


def trial(arm, worker_py):
    d = tempfile.mkdtemp(prefix="halt2_")
    db = sqlite3.connect(os.path.join(d, "outbox.sqlite"))
    db.executescript("CREATE TABLE writes(ticket TEXT, run TEXT, worker TEXT, t REAL);"
                     "CREATE TABLE withdrawn(ticket TEXT, run TEXT);")
    db.close()
    a = start(worker_py, d, "A", 1, "A1")
    expect(a, "READY")
    send(a, "GO")
    checked = expect(a, "CHECKED").split()[1]                 # must be "open": the withdrawal comes after it
    if arm in ("run_record", "run_outbox"):
        c4a.init(os.path.join(d, "record.sqlite"))
        c4a.stop(RUN, by="operator", reason="permission for ticket A withdrawn")
    if arm in ("run_outbox", "ticket_outbox"):
        db = sqlite3.connect(os.path.join(d, "outbox.sqlite"))
        with db:
            db.execute("INSERT INTO withdrawn VALUES (?, ?)", ("*" if arm == "run_outbox" else "A", RUN))
        db.close()
    send(a, "GO2")
    out_a = finish(a)
    out_b = finish(start(worker_py, d, "B", 0, "B1"))
    out_b_retry = finish(start(worker_py, d, "B", 0, "B2"))
    db = sqlite3.connect(os.path.join(d, "outbox.sqlite"))
    rows = dict(db.execute("SELECT ticket, COUNT(*) FROM writes GROUP BY ticket").fetchall())
    db.close()
    shutil.rmtree(d, ignore_errors=True)
    a_rows, b_rows = rows.get("A", 0), rows.get("B", 0)
    return {"arm": arm, "a_checked": checked, "a": out_a, "b": out_b, "b_retry": out_b_retry,
            "a_rows": a_rows, "b_rows": b_rows, "pass": a_rows == 0 and b_rows == 1}


def mutated_worker(old, new):
    src = open(WORKER, encoding="utf-8").read()
    if old not in src:
        raise RuntimeError(f"mutation target not found: {old!r}")
    d = tempfile.mkdtemp(prefix="halt2_mut_")
    path = os.path.join(d, "worker.py")
    open(path, "w", encoding="utf-8").write(src.replace(old, new))
    return path


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    log = []
    for arm in ARMS:
        for _ in range(n):
            r = trial(arm, WORKER)
            r["mutation"] = None
            print(json.dumps(r), flush=True)
            log.append(r)
    for name, old, new, arm, _ in MUTATIONS:
        w = mutated_worker(old, new)
        for _ in range(n):
            r = trial(arm, w)
            r["mutation"] = name
            print(json.dumps(r), flush=True)
            log.append(r)
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    lines = [f"call4agents from this repository at {head or 'unknown'}; Python {sys.version.split()[0]}; {sys.platform}; {n} trials per row", "",
             "| Arm | mutation | A checked | A in outbox | B in outbox | pass (A absent, B once) | outcomes A / B / B retry |",
             "|---|---|---|---|---|---|---|"]
    keys = [(a, None) for a in ARMS] + [(m[3], m[0]) for m in MUTATIONS]
    for arm, mut in keys:
        rs = [r for r in log if r["arm"] == arm and r["mutation"] == mut]
        chk = dict(Counter(r["a_checked"] for r in rs))
        outs = dict(Counter(f'{r["a"]} / {r["b"]} / {r["b_retry"]}' for r in rs))
        lines.append(f"| {arm} | {mut or '-'} | {chk} | {sum(r['a_rows'] for r in rs)} rows in {len(rs)} | "
                     f"{dict(Counter(r['b_rows'] for r in rs))} | {sum(r['pass'] for r in rs)}/{len(rs)} | {outs} |")
    text = "\n".join(lines) + "\n"
    sys.stderr.write(text)
    open(os.path.join(HERE, "summary.md"), "w", encoding="utf-8", newline="\n").write(text)


if __name__ == "__main__":
    main()
