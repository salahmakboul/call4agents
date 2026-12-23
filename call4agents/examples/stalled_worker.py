"""A receiver that refuses a worker which stalled past its lease. Standard library only (sqlite3). No network.

Run: python -m call4agents.examples.stalled_worker   (see docs/recipes/stalled_worker.md)

A worker can pause (GC, a blocked loop, a stopped VM) after it wrote its intent and before it sends the payment.
Once its lease has expired, another caller may take the action over and pay. When the first worker wakes up, only
the receiver can still stop its payment. This receiver keeps, per idempotency key, the highest attempt number it
accepted (a fencing epoch, from c4a.attempt()) and the result it gave. It does both checks and the payment in one
SQLite transaction (BEGIN IMMEDIATE), so two callers cannot both pass the check.

The crash path itself (a real second process, a 5 s lease) is tests/test_lease_pause.py L3, L4 and L4k. Lessons from
the AI Lounge review (7-8 Dec 2026, Mas Boy and Christian Lamas) and from tomosuai-admin on a2aproject/A2A#2693."""
import sqlite3
import tempfile
import threading
from pathlib import Path


class Stale(Exception):
    """The receiver refused an attempt whose number is not higher than one it already accepted."""


class FencedReceiver:
    """A payment receiver keyed by c4a.idempotency_key() and fenced by c4a.attempt()."""

    def __init__(self, path: str, mode: str = "fence+result"):
        if mode not in ("plain", "fence", "fence+result"):
            raise ValueError(mode)
        self.path, self.mode = path, mode
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS fence (key TEXT PRIMARY KEY, epoch INTEGER NOT NULL, result TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS payments (id INTEGER PRIMARY KEY, key TEXT, epoch INTEGER, "
                       "payee TEXT, amount INTEGER)")

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)   # we issue BEGIN ourselves
        return db

    def pay(self, key: str, epoch: int, payee: str, amount: int) -> str:
        db = self._db()
        try:
            db.execute("BEGIN IMMEDIATE")              # one writer at a time: check and pay cannot be split
            row = None if self.mode == "plain" else db.execute(
                "SELECT epoch, result FROM fence WHERE key = ?", (key,)).fetchone()
            if row and self.mode == "fence+result" and row[1] is not None:
                db.execute("COMMIT")
                return row[1]                           # already paid for this key: the same result, no new charge
            if row and epoch <= row[0]:
                db.execute("ROLLBACK")
                raise Stale(f"stale attempt {epoch} (highest accepted {row[0]})")
            db.execute("INSERT INTO payments (key, epoch, payee, amount) VALUES (?, ?, ?, ?)", (key, epoch, payee, amount))
            result = f"paid {amount} to {payee} (attempt {epoch})"
            db.execute("INSERT INTO fence (key, epoch, result) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
                       "epoch = excluded.epoch, result = excluded.result", (key, epoch, result))
            db.execute("COMMIT")
            return result
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def payments(self) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM payments").fetchone()[0]


def stalled_order(receiver: FencedReceiver, key: str = "run-1:pay:alice:10") -> str:
    """The order a stalled worker produces: attempt 2 (the caller that took over) pays first, then attempt 1 (the
    worker that stalled past its lease) wakes up and sends its payment."""
    receiver.pay(key, 2, "alice", 10)
    before = receiver.payments()
    try:
        got = receiver.pay(key, 1, "alice", 10)
    except Stale as exc:
        return f"attempt 1 refused: {exc}"
    return "attempt 1 paid too" if receiver.payments() > before else f"attempt 1 got back: {got}"


def race(receiver: FencedReceiver, callers: int = 8, key: str = "run-2:pay:bob:5") -> None:
    """`callers` threads send the same key at once, each with its own attempt number."""
    start = threading.Barrier(callers)

    def one(epoch: int) -> None:
        start.wait()
        try:
            receiver.pay(key, epoch, "bob", 5)
        except Stale:
            pass

    threads = [threading.Thread(target=one, args=(n,)) for n in range(1, callers + 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def main() -> dict:
    out = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        for mode in ("plain", "fence", "fence+result"):
            r = FencedReceiver(str(Path(d) / f"{mode}.sqlite"), mode)
            note = stalled_order(r)
            stalled = r.payments()
            try:
                r.pay("run-1:pay:alice:10", 3, "alice", 10)     # a later, higher attempt for the same key
            except Stale:
                pass
            later = r.payments()
            race(r)
            raced = r.payments() - later
            out[mode] = (stalled, later, raced)
            shown = "1 to 8, by arrival order" if mode == "fence" else raced   # each higher epoch that comes later pays
            print(f"{mode:13}: stalled worker -> {stalled} payment(s) ({note}); "
                  f"then attempt 3 -> {later}; 8 callers on a new key -> {shown}")
    return out


if __name__ == "__main__":
    main()
