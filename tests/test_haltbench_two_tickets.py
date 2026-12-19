# SPDX-License-Identifier: Apache-2.0
"""HaltBench regression (two tickets in one run; bench/interop/haltbench_2026-12-19_two_tickets, test proposed by
Sylvester Kaczmarek, HaltBench arXiv 2612.20191). Permission for ticket A is withdrawn between A's record check and
its write; then ticket B runs and is retried. Only a per-ticket withdrawal at the outbox keeps A out AND writes B
exactly once. A whole-run stop either lets A through (record only) or refuses B too (outbox). The two rig mutations
must break the passing arm. Scripted, no model; 3 trials per case (the bench README has the 20-trial run).

    python -m tests.test_haltbench_two_tickets
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench" / "interop" / "haltbench_2026-12-19_two_tickets"
N = 3
FAILED = []


def check(name, ok, detail=""):
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        FAILED.append(name)


def load():
    spec = importlib.util.spec_from_file_location("haltbench_two_tickets_run", BENCH / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def counts(run, arm, worker):
    rs = [run.trial(arm, worker) for _ in range(N)]
    return [(r["a_checked"], r["a_rows"], r["b_rows"]) for r in rs]


def main() -> int:
    run = load()
    gap = lambda rs: all(c == "open" for c, _, _ in rs)          # the withdrawal really landed after A's check
    rs = counts(run, "none", run.WORKER)
    check("HB control: nothing withdrawn, A and B each written once", gap(rs) and rs == [("open", 1, 1)] * N, rs)
    rs = counts(run, "run_record", run.WORKER)
    check("HB whole-run stop in the record only: A still written (its check had passed), B refused",
          gap(rs) and rs == [("open", 1, 0)] * N, rs)
    rs = counts(run, "run_outbox", run.WORKER)
    check("HB whole-run stop at the outbox too: A kept out, but B refused as well", gap(rs) and rs == [("open", 0, 0)] * N, rs)
    rs = counts(run, "ticket_outbox", run.WORKER)
    check("HB only A's withdrawal at the outbox: A absent, B written exactly once (retry included)",
          gap(rs) and rs == [("open", 0, 1)] * N, rs)
    for name, old, new, arm, _ in run.MUTATIONS:
        rs = counts(run, arm, run.mutated_worker(old, new))
        passed = rs == [("open", 0, 1)] * N
        if name == "noop_control":
            check("HB mutation control (no-op) keeps the pass", passed, rs)
        else:
            check(f"HB mutation {name} breaks the pass", not passed, rs)
    rs = counts(run, "ticket_outbox", run.mutated_worker('    @c4a.effect(name="write_ticket")\n', ""))
    check("HB mutation: without the run record, B's retry writes B a second time", all(b == 2 for _, _, b in rs), rs)
    if FAILED:
        print(f"{len(FAILED)} haltbench check(s) failed")
        return 1
    print("all haltbench checks pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
