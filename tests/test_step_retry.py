"""The recipe docs/recipes/step_retry.md, run for real. Run: python -m tests.test_step_retry

A workflow runner repeats a whole step after a failure. The step writes a ticket, and the reply is lost or the process
dies right after the write. The runner stops the step when a tool raises EffectInDoubt."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import call4agents as c4a

FAILED = []
A, B = {"host": "db1", "title": "Disk full"}, {"host": "db2", "title": "Backup failed"}
STEPS = {                                                    # what the step does in attempt 1 and in attempt 2
    "tool step": ([A], [A]),
    "agent rewords": ([A], [dict(A, title="The disk is full")]),
    "agent reorders": ([A, B], [B, A]),
}


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def step(d, name, mode, fault, first_attempt=1):
    """Run the step with one retry. Tickets go to a file, so they survive the process."""
    log, writes = Path(d) / "tickets.txt", 0

    def create_ticket(host, title):
        nonlocal writes
        with open(log, "a", encoding="utf-8") as f:
            f.write(host + "\n")
        writes += 1
        if attempt == 1 and fault == "killed":
            os._exit(17)
        if attempt == 1 and fault == "reply lost" and writes == len(STEPS[name][0]):
            raise TimeoutError("reply lost")

    same = {"request": True, "same": ("host",)}              # the wording of the title may change, the host may not
    options = {"request, same=host": same, "request, same=host, key=host": dict(same, key=lambda **a: a["host"])}
    tool = create_ticket if mode == "no guard" else c4a.effect(create_ticket, name="create_ticket", **options.get(mode, {}))
    c4a.init(str(Path(d) / "ledger.sqlite"))
    with c4a.run("execution-1"), c4a.request("execution-1/step-1"):
        for attempt in range(first_attempt, 3):
            try:
                for args in STEPS[name][attempt - 1]:
                    tool(**args)
                return "ok"
            except c4a.EffectInDoubt:
                return "in doubt"                            # a write may have happened: do not repeat the step
            except TimeoutError:
                pass
    return "failed"


def cell(name, mode, fault):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        if fault == "killed":
            r = subprocess.run([sys.executable, "-m", "tests.test_step_retry", d, name, mode], timeout=60)
            assert r.returncode == 17, r
        out = step(d, name, mode, fault, 2 if fault == "killed" else 1)
        return sorted((Path(d) / "tickets.txt").read_text(encoding="utf-8").split()), out


def main() -> int:
    for title, name, mode, want in (
        ("SR1 tool step, no guard: the ticket is created twice", "tool step", "no guard", (["db1", "db1"], "ok")),
        ("SR2 tool step, default key: once, then the step stops", "tool step", "default", (["db1"], "in doubt")),
        ("SR3 agent step, new wording, default key: twice (limit)", "agent rewords", "default", (["db1", "db1"], "ok")),
        ("SR4 agent step, new wording, request + same=host: once", "agent rewords", "request, same=host", (["db1"], "in doubt")),
        ("SR5 agent step, two tickets, other order, default key: each once", "agent reorders", "default",
         (["db1", "db2"], "in doubt")),
        ("SR6 the same with request, same= and key=host: each once", "agent reorders", "request, same=host, key=host",
         (["db1", "db2"], "in doubt")),
    ):
        got = {f: cell(name, mode, f) for f in ("reply lost", "killed")}
        check(title, all(g == want for g in got.values()), got)
    print(f"{len(FAILED)} failed" if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    if len(sys.argv) == 4:
        step(sys.argv[1], sys.argv[2], sys.argv[3], "killed")
        sys.exit("the process was not killed")
    sys.exit(main())
