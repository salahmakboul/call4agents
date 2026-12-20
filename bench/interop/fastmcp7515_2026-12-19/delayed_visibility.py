"""fastmcp #7515 follow-up T5 (xmohamedtariq + danielpanda19960118, 20 Dec 2026): delayed downstream visibility.

A worker claims an order and crashes (os._exit). Recovery starts only after the worker process has exited, so every
write it made happened before that moment (t_dead). The recovery looks the order up on a READ REPLICA that shows a row
only LAG seconds after it was written (a fake: one SQLite table, rows filtered by written_at <= now - LAG).

Cases:
  W : the worker wrote the order, then crashed (the write is real but not yet visible on the replica).
  N : the worker crashed before writing (the order really does not exist).
Recovery policies (stdlib only, no Call4Agents):
  naive     : replica says "not found" -> write the order.
  watermark : "not found" counts as absence only when the replica has applied everything up to t_dead
              (replica watermark = now - LAG >= t_dead); before that the order stays in doubt and is looked up again
              every POLL s until DEADLINE s after t_dead; past the deadline it is escalated, never rewritten.
              Assumes the replica reports how far it has applied (as Postgres pg_last_xact_replay_timestamp does).
  primary   : the lookup reads the primary (read-your-writes), so "not found" is authoritative at once.
Per trial: orders written downstream, outcome, seconds from t_dead to resolution.
Usage: python delayed_visibility.py [trials]
"""
import os, platform, sqlite3, statistics, subprocess, sys, tempfile, time

LAG, POLL = 1.0, 0.1

WORKER = r"""
import os, sqlite3, sys, time
db, case = sys.argv[1], sys.argv[2]
if case == "W":
    c = sqlite3.connect(db); c.execute("INSERT INTO orders VALUES ('order-1', ?)", (time.time(),)); c.commit(); c.close()
os._exit(1)
"""


def lookup(db, replica):
    c = sqlite3.connect(db)
    q = "SELECT COUNT(*) FROM orders WHERE order_ref='order-1'" + (" AND written_at <= ?" if replica else "")
    n = c.execute(q, (time.time() - LAG,) if replica else ()).fetchone()[0]
    c.close()
    return n > 0


def write(db):
    c = sqlite3.connect(db); c.execute("INSERT INTO orders VALUES ('order-1', ?)", (time.time(),)); c.commit(); c.close()


def trial(case, policy, deadline):
    work = tempfile.mkdtemp(prefix="t5-")
    db = os.path.join(work, "orders.db")
    c = sqlite3.connect(db); c.execute("CREATE TABLE orders (order_ref TEXT, written_at REAL)"); c.commit(); c.close()
    subprocess.run([sys.executable, "-c", WORKER, db, case])          # returns after the worker process is gone
    t_dead = time.time()
    while True:
        if lookup(db, replica=(policy != "primary")):
            outcome = "found"
            break
        if policy in ("naive", "primary") or time.time() - LAG >= t_dead:
            write(db); outcome = "rewritten"
            break
        if time.time() - t_dead > deadline:
            outcome = "escalated"
            break
        time.sleep(POLL)
    took = time.time() - t_dead
    c = sqlite3.connect(db); n = c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]; c.close()
    return n, outcome, took


def main():
    trials = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    print(f"fastmcp7515 T5 delayed visibility | LAG {LAG}s POLL {POLL}s | {trials} trials per cell | "
          f"Python {platform.python_version()} {platform.system()} | {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}")
    cells = [("naive", 3.0), ("watermark", 3.0), ("primary", 3.0), ("watermark", 0.5)]
    print(f"{'case':4} {'policy':10} {'deadline':>8} | orders (count of trials) | outcomes | s to resolve p50 / max")
    for case in ("W", "N"):
        for policy, deadline in cells:
            res = [trial(case, policy, deadline) for _ in range(trials)]
            orders = {}
            outs = {}
            for n, o, _ in res:
                orders[n] = orders.get(n, 0) + 1
                outs[o] = outs.get(o, 0) + 1
            took = [t for _, _, t in res]
            print(f"{case:4} {policy:10} {deadline:>7.1f}s | "
                  + ", ".join(f"{k} order(s): {v}" for k, v in sorted(orders.items())) + " | "
                  + ", ".join(f"{k} {v}" for k, v in sorted(outs.items()))
                  + f" | {statistics.median(took):.2f} / {max(took):.2f}")


if __name__ == "__main__":
    main()
