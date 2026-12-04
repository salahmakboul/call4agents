"""The MCP retry recipe (docs/recipes/mcp_retries.md), run for real. Run: python -m tests.test_mcp_retries

A control first: the unguarded tool pays twice when the client resends `tools/call`. Then the same retry with
`c4a.effect` pays once and returns the first result."""
import sys
import tempfile
from pathlib import Path

import call4agents as c4a
from call4agents.examples import mcp_retries

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def main() -> int:
    check("control: unguarded tool pays twice after a client retry", mcp_retries.scenario(guard=False) == 2)
    with tempfile.TemporaryDirectory() as tmp:
        c4a.init(str(Path(tmp) / "ledger.sqlite"))
        check("c4a.effect: the same retry pays once", mcp_retries.scenario(guard=True) == 1)
        check("the retry returns the first refund", mcp_retries.REFUNDS == [("A-100", 40)], str(mcp_retries.REFUNDS))
    print("FAILED: " + ", ".join(FAILED) if FAILED else "all checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
