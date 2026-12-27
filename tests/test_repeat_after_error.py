"""The recipe docs/recipes/repeat_after_error.md, run for real. Run: python -m tests.test_repeat_after_error

A refund tool pays, loses the reply and raises. The model reads the error and calls it again."""
import sys
import tempfile
from pathlib import Path

import call4agents as c4a

FAILED = []
FIRST = {"order_id": "order_42", "amount": 25, "reason": "damaged"}
SECOND = {
    "same input": FIRST,
    "reason reworded": dict(FIRST, reason="item arrived damaged"),
    "another order": dict(FIRST, order_id="order_43"),
}


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def repeat(mode, second):
    """The number of refunds sent, and what the second call raised."""
    sent, raised = [], []

    def refund(order_id, amount, reason):
        sent.append(order_id)
        raise TimeoutError("payments API timed out")

    options = {"key": lambda **a: a["order_id"]} if mode == "key=order_id" else {}
    tool = refund if mode == "no guard" else c4a.effect(refund, name="refund", **options)
    with c4a.run(f"{mode}-{second}"):
        for args in (FIRST, SECOND[second]):
            try:
                tool(**args)
            except Exception as e:
                raised.append(type(e).__name__)
    return len(sent), raised[-1]


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        c4a.init(str(Path(d) / "ledger.sqlite"))
        for name, want in {
            "RE1 no guard": {"same input": (2, "TimeoutError"), "reason reworded": (2, "TimeoutError"),
                             "another order": (2, "TimeoutError")},
            "RE2 default key": {"same input": (1, "EffectInDoubt"), "reason reworded": (2, "TimeoutError"),
                                "another order": (2, "TimeoutError")},
            "RE3 key=order_id": {"same input": (1, "EffectInDoubt"), "reason reworded": (1, "KeyConflict"),
                                 "another order": (2, "TimeoutError")},
        }.items():
            got = {s: repeat(name.split(" ", 1)[1], s) for s in SECOND}
            check(f"{name}: {', '.join(f'{s} {n[0]}' for s, n in want.items())} refund(s)", got == want, got)
    print(f"{len(FAILED)} failed" if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
