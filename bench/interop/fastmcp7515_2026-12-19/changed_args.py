"""fastmcp #7515 follow-up (alex09x + xmohamedtariq, 20-21 Dec 2026): the call is rebuilt after a crash with the same
step id but different (or differently written) arguments. What does Call4Agents return?

First call: order("o-1", qty=1) runs once and its receipt is recorded (a "receipt exists" case; the in-doubt case is
covered by the earlier scripts). Then a second call in the SAME run, two ways of keying it:
  step key : @c4a.effect(key=lambda **a: a["step"])  (the caller's step id is the key, like an idempotency key)
  derived  : no key=, the key is computed from the arguments (defaults applied first)
Counts real executions of the body. Usage: python changed_args.py <call4agents checkout>   (e.g. .)
"""
import os, subprocess, sys, tempfile

sys.path.insert(0, sys.argv[1])
import call4agents as c4a

head = subprocess.run(["git", "-C", sys.argv[1], "log", "-1", "--format=%h"], capture_output=True, text=True).stdout.strip()
CASES = [
    ("same payload", dict(qty=1)),
    ("default omitted (qty defaults to 1)", dict()),
    ("qty=1.0 instead of 1", dict(qty=1.0)),
    ('qty="1" (a string) instead of 1', dict(qty="1")),
    ("note dict with keys in another order", dict(qty=1, note={"b": 2, "a": 1})),
    ("qty=2 (a real change)", dict(qty=2)),
]


def trial(keyed, second):
    d = tempfile.mkdtemp(prefix="c4a-chg-")
    c4a.init(os.path.join(d, "l.sqlite"), secret=b"s" * 32)
    runs = []
    deco = c4a.effect(key=lambda **a: a["step"], name="shop.order") if keyed else c4a.effect(name="shop.order")

    @deco
    def order(order_ref, step, qty=1, note=None):
        runs.append(qty)
        return {"receipt": f"r-{len(runs)}", "qty": qty}

    with c4a.run("run-1"):
        first = order("o-1", step="s-7", qty=1, note={"a": 1, "b": 2} if "note" in second else None)
        try:
            got = order("o-1", step="s-7", **second)
            out = f"returned {got['receipt']} (qty {got['qty']})"
        except Exception as exc:
            out = f"{type(exc).__name__}"
    return out, len(runs)


print(f"Call4Agents {c4a.__version__} at {head} | Python {sys.version.split()[0]} | first call: qty=1 -> receipt r-1")
print(f"{'second call (same run, same step id)':42} | {'step key':34} | derived key")
for label, second in CASES:
    a, ra = trial(True, second)
    b, rb = trial(False, second)
    print(f"{label:42} | {a + f', body ran {ra}x':34} | {b}, body ran {rb}x")
