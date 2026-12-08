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


def tool(bank: Path, use_reconcile: bool):
    import call4agents as c4a

    def pay(to: str, amount: int, gate: str = "") -> str:
        if gate:                                  # the owner stalls here, alive, after its intent was written
            while not Path(gate).exists():
                time.sleep(0.02)
        with bank.open("a") as f:
            f.write(f"{to} {amount}\n")
        return f"paid {amount} to {to}"

    def reconcile(to: str, amount: int, gate: str = ""):
        return f"paid {amount} to {to}" if payments(bank) else None   # truthful: the bank has no payment yet

    return c4a.effect(name="pay", lease=LEASE, exclude=("gate",),
                      reconcile=reconcile if use_reconcile else None)(pay)


def owner(record: str, bank: str, gate: str, use_reconcile: str) -> int:
    """The stalled owner (run as a subprocess)."""
    import call4agents as c4a
    c4a.init(record)
    pay = tool(Path(bank), use_reconcile == "1")
    with c4a.run("lease-pause"):
        pay("alice", 10, gate=gate)
    return 0


def scenario(folder: Path, use_reconcile: bool, wait: float):
    """Start the owner, let it stall, wait `wait` s, then call the same action here. Returns (outcome, payments)."""
    import call4agents as c4a
    record, bank, gate = folder / "ledger.sqlite", folder / "bank.txt", folder / "go"
    proc = subprocess.Popen([sys.executable, "-m", "tests.test_lease_pause", "--owner", str(record), str(bank),
                             str(gate), "1" if use_reconcile else "0"], cwd=ROOT, stderr=subprocess.PIPE, text=True)
    try:
        c4a.init(str(record))
        from call4agents.ledger import Ledger
        reader, deadline = Ledger(str(record)), time.time() + 30
        while time.time() < deadline:            # wait until the owner's intent is in the record
            if any(e.get("kind") == "tool_intent" for e in reader.entries()):
                break
            time.sleep(0.05)
        time.sleep(wait)
        pay = tool(bank, use_reconcile)
        try:
            with c4a.run("lease-pause"):
                pay("alice", 10)
            outcome = "ran"
        except c4a.EffectInDoubt:
            outcome = "in doubt"
    finally:
        gate.write_text("go")                    # the owner wakes up and goes on
        _, err = proc.communicate(timeout=60)
    return outcome, payments(bank), "returned AFTER it was given up" in err


def main() -> int:
    if sys.argv[1:2] == ["--owner"]:
        return owner(*sys.argv[2:6])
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
    print("FAILED: " + ", ".join(FAILED) if FAILED else "all lease checks pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
