"""A worker that STALLS past its lease (alive, not killed), and what a second caller does then. Offline, 0 calls.

Raised in a review on AI Lounge (7 Dec 2026): a lease without fencing lets a paused owner run after another caller
took over. docs/GUARANTEES.md (G1, "What it does not cover") already lists this; this file pins it with a test.

The owner is a REAL second process on this host. It writes its intent, then stalls inside the action (it waits for
a file, standing in for a GC pause, a slow disk or a stopped VM) BEFORE it pays. The "bank" is a file: one line per
payment. A second caller (this process) then reaches the same call.

- L1 without reconcile=: the call stops as EffectInDoubt, also long after the lease. The stalled owner pays once.
- L2 with reconcile=, inside the lease: EffectInDoubt (the owner may still be running). The owner pays once.
- L3 with reconcile=, after the lease: the documented limit. The bank has no payment yet, so reconcile says "not
  done", the second caller pays, and the stalled owner then pays too: 2 payments. A fence in our own record could
  only refuse the owner's RESULT, not the payment it sends; the receiver has to check a key (idempotent_for=).
- L4 the same as L3, but the bank is a receiver that checks a fencing epoch (c4a.attempt()): it keeps the
  highest attempt it accepted for the idempotency key and refuses anything not higher. The second caller pays
  with attempt 2; the stalled owner wakes with attempt 1 and is refused by the bank: 1 payment. Also checked on
  the receiver alone: epoch N applied once, N replayed refused, N+1 accepted. L4k: a receiver that dedupes on the
  idempotency key alone (c4a.idempotency_key()) also gives 1 payment. Asked for in the AI Lounge review (8 Dec).
  The fake receiver is called by one process at a time here; a real one must check and apply in one transaction.
Run: python -m tests.test_lease_pause"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILED = []
LEASE = 5.0          # seconds: above the default wait= (2 s) a second caller spends looking for a result first


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def payments(bank: Path) -> int:
    return len(bank.read_text().splitlines()) if bank.exists() else 0


class Refused(Exception):
    """The receiver refused the call (stale epoch, or a key it has already applied)."""


def receive(bank: Path, line: str, key: str, epoch: int, mode: str) -> None:
    """A fake receiver. mode "plain": always applies. "epoch": applies only if epoch is higher than the highest it
    accepted for this key (a fencing epoch). "key": applies only the first time it sees the key."""
    fence = bank.with_name(bank.name + ".fence")
    seen = dict(x.split(" ", 1) for x in fence.read_text().splitlines()) if fence.exists() else {}
    if mode == "epoch" and key in seen and epoch <= int(seen[key]):
        raise Refused(f"stale epoch {epoch} (highest accepted {seen[key]})")
    if mode == "key" and key in seen:
        raise Refused("key already applied")
    with bank.open("a") as f:
        f.write(line + "\n")
    seen[key] = str(epoch)
    fence.write_text("".join(f"{k} {v}\n" for k, v in seen.items()))


def tool(bank: Path, use_reconcile: bool, mode: str = "plain"):
    import call4agents as c4a

    def pay(to: str, amount: int, gate: str = "") -> str:
        if gate:                                  # the owner stalls here, alive, after its intent was written
            while not Path(gate).exists():
                time.sleep(0.02)
        receive(bank, f"{to} {amount}", c4a.idempotency_key(), c4a.attempt(), mode)
        return f"paid {amount} to {to}"

    def reconcile(to: str, amount: int, gate: str = ""):
        return f"paid {amount} to {to}" if payments(bank) else None   # truthful: the bank has no payment yet

    return c4a.effect(name="pay", lease=LEASE, exclude=("gate",),
                      reconcile=reconcile if use_reconcile else None)(pay)


def owner(record: str, bank: str, gate: str, use_reconcile: str, mode: str = "plain") -> int:
    """The stalled owner (run as a subprocess)."""
    import call4agents as c4a
    c4a.init(record)
    pay = tool(Path(bank), use_reconcile == "1", mode)
    try:
        with c4a.run("lease-pause"):
            pay("alice", 10, gate=gate)
    except Refused as exc:
        print(f"REFUSED BY RECEIVER: {exc}", file=sys.stderr)
        return 0
    return 0


def scenario(folder: Path, use_reconcile: bool, wait: float, mode: str = "plain"):
    """Start the owner, let it stall, wait `wait` s, then call the same action here. Returns (outcome, payments)."""
    import call4agents as c4a
    record, bank, gate = folder / "ledger.sqlite", folder / "bank.txt", folder / "go"
    proc = subprocess.Popen([sys.executable, "-m", "tests.test_lease_pause", "--owner", str(record), str(bank),
                             str(gate), "1" if use_reconcile else "0", mode], cwd=ROOT, stderr=subprocess.PIPE, text=True)
    try:
        c4a.init(str(record))
        from call4agents.ledger import Ledger
        reader, deadline = Ledger(str(record)), time.time() + 30
        while time.time() < deadline:            # wait until the owner's intent is in the record
            if any(e.get("kind") == "tool_intent" for e in reader.entries()):
                break
            time.sleep(0.05)
        time.sleep(wait)
        pay = tool(bank, use_reconcile, mode)
        try:
            with c4a.run("lease-pause"):
                pay("alice", 10)
            outcome = "ran"
        except c4a.EffectInDoubt:
            outcome = "in doubt"
    finally:
        gate.write_text("go")                    # the owner wakes up and goes on
        _, err = proc.communicate(timeout=60)
    return outcome, payments(bank), "returned AFTER it was given up" in err, "REFUSED BY RECEIVER" in err, err


def main() -> int:
    if sys.argv[1:2] == ["--owner"]:
        return owner(*sys.argv[2:7])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        out = scenario(Path(d) / "l1", False, LEASE + 1) if (Path(d) / "l1").mkdir() is None else None
        check("L1 no reconcile=: after the lease the call stops in doubt; the stalled owner pays once",
              out[:2] == ("in doubt", 1), out)
        out = scenario(Path(d) / "l2", True, 0.0) if (Path(d) / "l2").mkdir() is None else None
        check("L2 reconcile=, inside the lease: in doubt, the owner pays once", out[:2] == ("in doubt", 1), out)
        out = scenario(Path(d) / "l3", True, LEASE + 1) if (Path(d) / "l3").mkdir() is None else None
        check("L3 reconcile=, after the lease: the documented limit, 2 payments (G1 'What it does not cover')",
              out[:2] == ("ran", 2), out)
        check("L3 the stalled owner warns that it finished after it was given up (call4agents doubt)", out[2], out)
        out = scenario(Path(d) / "l4", True, LEASE + 1, "epoch") if (Path(d) / "l4").mkdir() is None else None
        check("L4 same as L3 with a receiver that checks the fencing epoch c4a.attempt(): 1 payment",
              out[:2] == ("ran", 1), out)
        check("L4 the stalled owner (attempt 1) is refused by the receiver after attempt 2 paid, not by timing",
              out[3] and "stale epoch 1 (highest accepted 2)" in out[4], out)
        out = scenario(Path(d) / "l4k", True, LEASE + 1, "key") if (Path(d) / "l4k").mkdir() is None else None
        check("L4k same as L3 with a receiver that dedupes on c4a.idempotency_key(): 1 payment",
              out[:2] == ("ran", 1) and out[3], out)
        bank = Path(d) / "unit" / "bank.txt"
        bank.parent.mkdir()
        refused = []
        for epoch in (5, 5, 6, 4):
            try:
                receive(bank, f"e{epoch}", "k", epoch, "epoch")
                refused.append(False)
            except Refused:
                refused.append(True)
        check("L4 receiver alone: epoch N applied once, N replayed refused, N+1 accepted, older refused",
              refused == [False, True, False, True] and payments(bank) == 2, refused)
        import asyncio
        import call4agents as c4a
        c4a.init(str(Path(d) / "unit" / "async.sqlite"))

        @c4a.effect(name="async_attempt")
        async def seen() -> int:
            return c4a.attempt()
        with c4a.run("async-attempt"):
            got = asyncio.run(seen())
        check("L4a an async effect sees its attempt number too (1 on the first attempt)", got == 1, got)

        # L4b (suggested by Christian Lamas, AI Lounge review of PR #20): the async retry path must give attempt 2,
        # the same as the sync path, so an async receiver can fence on it too.
        class Busy(Exception):
            pass
        seen_b = []

        @c4a.effect(name="async_attempt_retry", retry_on=(Busy,), retries=1, backoff=0.0)
        async def flaky() -> int:
            seen_b.append(c4a.attempt())
            if len(seen_b) == 1:
                raise Busy("try 1: nothing happened")
            return c4a.attempt()
        with c4a.run("async-attempt-retry"):
            got_b = asyncio.run(flaky())
        check("L4b an async retry sees attempt 2 (try 1 saw 1, then a retry_on error)",
              seen_b == [1, 2] and got_b == 2, (seen_b, got_b))
    print("FAILED: " + ", ".join(FAILED) if FAILED else "all lease checks pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
