"""The queued-jobs recipe (docs/recipes/queued_runs.md), run for real. Run: python -m tests.test_queued_runs

A control first: the unguarded tool starts a second paid job when the agent repeats the call after a lost reply.
Start and wait in one effect starts one job but leaves the call in doubt. Start recorded on its own starts one job
and the repeat gets the answer."""
import sys
import tempfile
from pathlib import Path

import call4agents as c4a
from call4agents.examples import queued_runs

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def main() -> int:
    r = queued_runs.scenario("unguarded")
    check("control: unguarded, the repeat starts a second paid job", r["jobs started"] == 2, str(r))
    tmp = tempfile.mkdtemp(prefix="c4a-queued-runs-")
    c4a.init(str(Path(tmp) / "ledger.sqlite"))
    r = queued_runs.scenario("one effect")
    check("one effect: one job, and the repeat is held in doubt",
          r == {"jobs started": 1, "answer": "in doubt: a person must check"}, str(r))
    r = queued_runs.scenario("split")
    check("start recorded on its own: one job, and the repeat gets its answer",
          r == {"jobs started": 1, "answer": "job_1"}, str(r))
    print("FAILED: " + ", ".join(FAILED) if FAILED else "all checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
