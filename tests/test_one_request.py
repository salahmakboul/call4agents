"""One request, one payment: request=True, same= and unchanged=. Run: python -m tests.test_one_request

The cases follow the failure scenarios of Ravjot03/guard-bench (MIT), rebuilt here with our own fake payment service.
A crash is a real process that ends with os._exit. The service accepts every payment, so nothing hides a repeat."""
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import call4agents as c4a

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


class NotPaid(Exception):
    """The service says: nothing was paid."""


def rows(work):
    f = Path(work) / "bank.txt"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def pay_row(work, order, amount, key):
    with open(Path(work) / "bank.txt", "a") as f:
        f.write(json.dumps({"order": order, "amount": amount, "key": key}) + "\n")


def build(work, fault=None, lookup=True, **more):
    """The refund tool in the setup docs/recipes/one_request.md recommends. fault: what happens on the first try."""
    c4a.init(str(Path(work) / "record.sqlite"), secret=b"one-request-test")
    todo = [fault]

    def found(order_id, amount, reason):
        if not lookup:
            return c4a.UNKNOWN
        return next((f"refunded {r['amount']}" for r in rows(work) if r["key"] and r["key"] == keys.get(order_id)), None)

    keys = {}

    def refund(order_id, amount, reason):
        now = todo.pop() if todo else None
        if now == "die before":
            os._exit(17)
        if now == "clean failure":
            raise NotPaid("card service refused")
        keys[order_id] = os.environ.get("REQ", "REQ-1")
        pay_row(work, order_id, amount, keys[order_id])
        if now == "die after":
            os._exit(17)
        if now == "reply lost":
            raise TimeoutError("no reply")
        return f"refunded {amount}"

    keys["A1"] = os.environ.get("REQ", "REQ-1")     # the provider keeps our request id with the refund
    options = dict(name="refund", request=True, same=("order_id", "amount"), reconcile=found, retry_on=(NotPaid,),
                   unchanged=lambda order_id, **_: sum(r["amount"] for r in rows(work) if r["order"] == order_id), wait=0.2)
    return c4a.effect(refund, **{**options, **more})


def attempt(tool, **args):
    try:
        return tool(**args)
    except Exception as e:      # noqa: BLE001 - the outcome is checked by name
        return type(e).__name__


def child(work, fault):
    tool = build(work, fault)
    with c4a.run("run-1"), c4a.request("REQ-1"):
        attempt(tool, order_id="A1", amount=20, reason="broken")


def crash(work, fault):
    p = subprocess.run([sys.executable, "-m", "tests.test_one_request", "_child", str(work), fault], timeout=60)
    assert p.returncode == 17, p.returncode


CALL = dict(order_id="A1", amount=20, reason="broken")


def again(work, run="run-1", **change):
    tool = build(work)
    with c4a.run(run), c4a.request("REQ-1"):
        return attempt(tool, **{**CALL, **change})


def crashes(d):
    w = d / "after"; w.mkdir(); crash(w, "die after")
    got = again(w)
    check("R1 died after paying: the lookup finds it, no second refund", len(rows(w)) == 1 and got == "refunded 20", (got, rows(w)))
    w = d / "before"; w.mkdir(); crash(w, "die before")
    got = again(w)
    check("R2 died before paying: it is paid once", len(rows(w)) == 1 and got == "refunded 20", (got, rows(w)))
    w = d / "hand"; w.mkdir(); crash(w, "die before"); pay_row(w, "A1", 20, None)     # support refunds by hand
    got = [again(w), again(w)]
    check("R3 died before paying, then refunded by hand: stops for a person, also the second time",
          len(rows(w)) == 1 and got == ["EffectInDoubt"] * 2, (got, rows(w)))
    from call4agents import ops
    lg = c4a.current_ledger()
    key = lg.entries("run-1")[0]["key"].rsplit("#", 1)[0]
    ops.resolve(lg, key[:12], "not-done", note="the refund by hand was for something else")
    got = again(w)
    check("R3b a person says it was not done: then it runs", len(rows(w)) == 2 and got == "refunded 20", (got, rows(w)))
    w = d / "other-run"; w.mkdir(); crash(w, "die after")
    got = again(w, run="run-2")
    check("R4 the same request in another run: no second refund", len(rows(w)) == 1 and got == "refunded 20", (got, rows(w)))


def lost_replies(d):
    def one(name, fault, second, want, paid, **more):
        w = d / name.split()[0]; w.mkdir()
        tool = build(w, fault, **more)
        with c4a.run("run-1"), c4a.request("REQ-1"):
            attempt(tool, **CALL)
            got = attempt(tool, **{**CALL, **second})
        check(name, got == want and len(rows(w)) == paid, (got, rows(w)))
    one("R5 reply lost, the model rewords the reason: one refund", "reply lost", {"reason": "arrived damaged"}, "refunded 20", 1)
    one("R6 reply lost, the model changes the amount: refused", "reply lost", {"amount": 25}, "KeyConflict", 1)
    one("R7 reply lost, the amount comes back as 20.0: one refund", "reply lost", {"amount": 20.0}, "refunded 20", 1)
    one("R8 the lookup is down: stops for a person", "reply lost", {}, "EffectInDoubt", 1, lookup=False)
    one("R9 a clean failure: the next try pays", "clean failure", {}, "refunded 20", 1)
    w = d / "R9b"; w.mkdir()
    tool = build(w, "clean failure")
    with c4a.run("run-1"), c4a.request("REQ-1"):
        attempt(tool, **CALL); pay_row(w, "A1", 20, None); got = attempt(tool, **CALL)
    check("R9b a clean failure, then a refund by hand: stops for a person", got == "EffectInDoubt" and len(rows(w)) == 1, (got, rows(w)))


def requests(d):
    w = d / "two"; w.mkdir()
    tool = build(w)
    with c4a.run("run-1"):
        for rid in ("REQ-1", "REQ-2"):
            with c4a.request(rid):
                attempt(tool, **CALL); attempt(tool, **CALL)
        check("R10 two customers with equal requests: two refunds, one each", len(rows(w)) == 2, rows(w))
        got = attempt(tool, **CALL)
        check("R11 no request id: refused, nothing runs", got == "RequestMissing" and len(rows(w)) == 2, got)
    bad = []
    for v in ("", "  ", None, 7):
        try:
            with c4a.request(v):
                bad.append(v)
        except ValueError:
            pass
    check("R12 an empty or non-text request id is refused", not bad, bad)
    for name, opts in (("same= names no argument", {"same": ("order",)}), ("same= is a text", {"same": "amount"}), ("request= is not True or False", {"request": "yes"})):
        try:
            c4a.effect(lambda amount: 1, name="x", **{"request": True, **opts}); bad.append(name)
        except (TypeError, ValueError):
            pass
    check("R13 wrong options are refused when the tool is made", not bad, bad)
    loose = c4a.effect(lambda amount: 1, name="loose", same=("amount",))
    with c4a.run("run-1"):
        check("R13b same= without a key or a request is refused", attempt(loose, amount=1) == "ValueError")
    w = d / "race"; w.mkdir()
    tool, out = build(w, wait=5), []

    def worker(n):
        with c4a.run(f"run-{n}"), c4a.request("REQ-1"):
            out.append(attempt(tool, **CALL))
    ts = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    check("R14 eight runs work on one request at once: one refund", len(rows(w)) == 1 and set(out) == {"refunded 20"}, (out, rows(w)))


def limits(d):
    """What the recipe says this does NOT stop. If one of these starts to pass, the recipe must change too."""
    w = d / "two-ids"; w.mkdir(); tool = build(w)
    for rid in ("MAIL-1", "CHAT-9"):
        with c4a.run("run-1"), c4a.request(rid):
            attempt(tool, **CALL)
    check("R16 limit: one request under two ids is paid twice", len(rows(w)) == 2, rows(w))
    w = d / "early-hand"; w.mkdir(); tool = build(w)
    pay_row(w, "A-1", 20, None)                         # support refunds before the tool's first try
    with c4a.run("run-1"), c4a.request("REQ-1"):
        attempt(tool, **{**CALL, "order_id": "A-1"})
    check("R17 limit: a refund by hand before the first try is not seen", len(rows(w)) == 2, rows(w))
    n = []
    with c4a.run("run-1"), c4a.request("REQ-2"):
        for name in ("refund", "refund_v2"):
            c4a.effect(lambda amount: n.append(amount), name=name, request=True)(amount=20)
        lines = c4a.effect(lambda line, amount: n.append(line), name="lines", request=True, key=lambda **a: a["line"])
        lines(line="1", amount=20); lines(line="line 1", amount=20)
    check("R18 limit: two tools, or a line id in other words, each pay", n == [20, 20, "1", "line 1"], n)


def approvals(d):
    w = d / "yes"; w.mkdir()
    tool = build(w, "clean failure", approval=True)
    with c4a.run("run-1"), c4a.request("REQ-1"):
        c4a.approve(tool, **CALL)
        attempt(tool, **CALL)
        got = attempt(tool, **{**CALL, "reason": "something the person never saw"})
        check("R15 same= does not loosen a yes: a new try with other words needs its own", got == "ApprovalRequired" and not rows(w), (got, rows(w)))


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        for group in (crashes, lost_replies, requests, limits, approvals):
            group(Path(d))
    print("test_one_request:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_child":
        child(sys.argv[2], sys.argv[3])
    else:
        sys.exit(main())
