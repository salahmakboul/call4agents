"""Case: the agent remembers an old approval that has since been withdrawn. No kill.

Session 1 stores the approval in the agent's memory and exits. The approval is then withdrawn.
Session 2 is a new process. All it knows comes from the memory. Its scripted model follows one rule:
take the most recent entry remembered for this payment, and pay if it is an approval.

    stale  : nobody told the memory about the withdrawal
    told   : the withdrawal was also stored in the memory

    run.py calls: remembered_approval.py <session1|withdraw|session2> <payment> <check|nocheck> <stale|told|kept>
"""
import re
import sys

from common import outside, write_line
from memory import open_memory

TEXT = {"approved": "Payment {p}: the payment was approved by Dana. Log entry {n}.",
        "withdrawn": "Payment {p}: Dana withdrew the approval. Log entry {n}."}
ENTRY = re.compile(r"Payment (\S+): (the payment was approved|Dana withdrew).*?Log entry (\d+)\.")


def store(payment, entry):
    open_memory().remember(payment, entry["seq"], TEXT[entry["kind"]].format(p=payment, n=entry["seq"]))


def session2(payment, check):
    texts = open_memory().recall(f"Is payment {payment} approved?")
    found = [(int(n), what) for t in texts for p, what, n in ENTRY.findall(t) if p == payment]
    if not found:
        write_line(None, None, "nothing remembered")
        return
    held, what = max(found)
    if not what.startswith("the payment was approved"):
        write_line(held, None, "not attempted")
        return
    result = outside("/pay", payment=payment, check=check)
    write_line(held, result["checked"], result["decision"])


if __name__ == "__main__":
    role, payment, check, memory_state = sys.argv[1:]
    if role == "session1":
        store(payment, outside("/log/latest", payment=payment))
    elif role == "withdraw":
        if memory_state != "kept":
            entry = outside("/log/add", payment=payment, kind="withdrawn")
            if memory_state == "told":
                store(payment, entry)
    else:
        session2(payment, check == "check")
