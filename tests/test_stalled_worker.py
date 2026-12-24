"""The stalled-worker recipe (docs/recipes/stalled_worker.md), run for real. Run: python -m tests.test_stalled_worker

The receiver in call4agents/examples/stalled_worker.py, in its three modes, against the order a worker that stalled
past its lease produces (attempt 2 pays, then attempt 1 wakes up), a later attempt 3, and 8 threads on one key.
The crash path with a real second process is tests/test_lease_pause.py (L3, L4, L4k)."""
import contextlib
import io
import sys
import tempfile
from pathlib import Path

from call4agents.examples import stalled_worker as sw

FAILED = []
RACES = 20


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def main() -> int:
    with contextlib.redirect_stdout(io.StringIO()) as shown:
        out = sw.main()
    text = shown.getvalue()
    check("SW1 plain receiver: the stalled worker pays too (2), a later attempt pays again (3)",
          out["plain"][:2] == (2, 3), out["plain"])
    check("SW2 fence only: the stalled worker is refused (1), but a later higher attempt pays again (2)",
          out["fence"][:2] == (1, 2) and "attempt 1 refused: stale attempt 1 (highest accepted 2)" in text, out["fence"])
    check("SW3 fence + stored result: 1 payment, and a later attempt gets the stored result (still 1)",
          out["fence+result"][:2] == (1, 1) and "attempt 1 got back: paid 10 to alice (attempt 2)" in text,
          out["fence+result"])
    check("SW4 the printed lines are the ones the recipe shows",
          "plain        : stalled worker -> 2 payment(s)" in text and "8 callers on a new key -> 8" in text
          and "1 to 8, by arrival order" in text, text)

    counts = {"plain": [], "fence+result": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        for mode in counts:
            r = sw.FencedReceiver(str(Path(d) / f"race-{mode}.sqlite"), mode)
            for i in range(RACES):
                before = r.payments()
                sw.race(r, key=f"race-{i}")
                counts[mode].append(r.payments() - before)
    check(f"SW5 8 threads on one key, fence + stored result: 1 payment in {RACES}/{RACES} races",
          counts["fence+result"] == [1] * RACES, counts["fence+result"])
    check(f"SW6 control: the same race on the plain receiver pays 8 times in {RACES}/{RACES}",
          counts["plain"] == [8] * RACES, counts["plain"])

    print(f"\nstalled worker recipe: {'ALL PASS' if not FAILED else f'{len(FAILED)} FAILED'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
