"""docs/APPROVERS.md: the first python block on that page, run as written. Run: python -m tests.test_approvers_doc

Checks: a role in the table approves and the tool runs once; a role not in the table records no yes, so the tool
raises ApprovalRequired and does not run; a tool missing from the table can be approved by nobody.
C4A_APPROVERS_DOC=path reads another copy of the page (used by the mutation check)."""
import os
import re
import sys
import tempfile
from pathlib import Path

import call4agents as c4a

ROOT = Path(__file__).resolve().parents[1]
FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def page_code() -> str:
    page = Path(os.environ.get("C4A_APPROVERS_DOC") or ROOT / "docs" / "APPROVERS.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", page, re.S)
    if not blocks or "def approve_as" not in blocks[0]:
        print("test_approvers_doc BROKEN: no approve_as block on the page")
        sys.exit(2)
    return blocks[0]


def main() -> int:
    ns: dict = {}
    exec(compile(page_code(), "docs/APPROVERS.md", "exec"), ns)
    approve_as, NotAllowed = ns["approve_as"], ns["NotAllowedToApprove"]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:   # Windows: the record file may still be open
        c4a.init(str(Path(d) / "record.sqlite"), secret=b"approvers-doc-test")
        sent = []

        @c4a.effect(name="billing.refund", approval=True)
        def refund(order: str, amount: int) -> str:
            sent.append((order, amount))
            return "refunded"

        @c4a.effect(name="billing.close_account", approval=True)
        def close_account(account: str) -> str:
            sent.append(("close", account))
            return "closed"

        with c4a.run("allowed"):
            approve_as({"support-lead"}, refund, order="A-17", amount=40)
            out = refund(order="A-17", amount=40)
            check("a role in the table approves; the tool runs once", out == "refunded" and sent == [("A-17", 40)],
                  f"{out!r} {sent}")

        with c4a.run("not-allowed"):
            try:
                approve_as({"intern"}, refund, order="B-2", amount=40)
                refused = False
            except NotAllowed:
                refused = True
            check("a role not in the table is refused", refused)
            try:
                refund(order="B-2", amount=40)
                ran = True
            except c4a.ApprovalRequired:
                ran = False
            check("after a refused approver, no yes exists: ApprovalRequired, nothing runs",
                  not ran and ("B-2", 40) not in sent, str(sent))

        with c4a.run("unlisted"):
            try:
                approve_as({"finance", "support-lead"}, close_account, account="acme")
                refused = False
            except NotAllowed:
                refused = True
            check("a tool missing from the table: nobody may approve it", refused)

    print("test_approvers_doc:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
