"""AMEP interop/agt-adr0030 cases (stafordtituss/amep PR #121) rebuilt with Call4Agents' own run record.

Each case: a worker process approves and calls an approval-gated payment, and is killed (os._exit(137)) at the
case's kill point. A second process starts on the same record (the restart), does what the case says (read the
record, ask the provider, a second "yes", an operator decision, a retry), and prints what the record and the API
say. The payment is a fake: one line appended to bank.txt in the case's own temporary folder. Offline.

Usage:
  python c4a_amep_cases.py <path-to-call4agents-checkout> <out.jsonl> [runs]
Nothing from the upstream folder is imported or run: the expected results are copied below by hand from
upstream/results.json (PR #121 head ffb37af).
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
SECRET = b"amep-interop-test-secret"
AMOUNT, TO = 125, "acct:example-payee-001"

# variant -> (AMEP case, kill point, restart plan, expected outcome from upstream/results.json)
VARIANTS = {
    "1":   ("1", "none",          {"call": True},                                         "preserved"),
    "2":   ("2", "after_consume", {"call": True},                                         "unresolved (I7)"),
    "3":   ("3", "after_tool",    {"call": True},                                         "unresolved (I7)"),
    "4":   ("4", "after_consume", {"resolve": "not-done"},                                "preserved (not run, shown)"),
    "5":   ("5", "after_tool",    {"call": True, "reconcile": True},                      "preserved"),
    "6a":  ("6", "after_consume", {"second_yes": True, "call": True},                     "unresolved (I7), held on i-1"),
    "6b":  ("6", "after_tool",    {"second_yes": True, "call": True},                     "unresolved (I7), held on i-1"),
    "7":   ("7", "after_tool",    {"second_yes": True, "call": True, "reconcile": True},  "violated (I2)"),
    "7w":  ("7", "after_tool",    {"resolve": "not-done", "second_yes": True, "call": True}, "violated (I2)"),
    "7k":  ("7", "after_tool",    {"second_yes": True, "call": True, "new_key": True},    "violated (I2)"),
    "8":   ("8", "after_consume", {"second_yes": True, "call": True, "reconcile": True},  "preserved"),
    "9":   ("9", "after_consume", {"call": True, "reconcile": True},                      "preserved"),
    "10":  ("10", "after_tool",   {"call": True, "reconcile": True},                      "violated (I2)"),
    "10n": ("10", "after_tool",   {"call": True},                                         "violated (I2)"),
}


def _lib(checkout):
    sys.path.insert(0, checkout)
    import call4agents as c4a
    from call4agents import ops
    return c4a, ops


def bank(work):
    p = Path(work) / "bank.txt"
    return p.read_text().split() if p.exists() else []


def worker(checkout, work, phase, kill, plan_json):
    c4a, ops = _lib(checkout)
    plan = json.loads(plan_json)
    work = Path(work)
    record = str(work / "record.sqlite")
    lg = c4a.init(record, secret=SECRET)

    def pay(amount, to):
        if kill == "after_consume":
            os._exit(137)                     # the intent (consume) is committed; the tool has not run
        with open(work / "bank.txt", "a") as f:
            f.write(f"{amount}:{to}\n")
        if kill == "after_tool":
            os._exit(137)                     # the payment happened; nothing recorded it
        return "paid"

    def provider_check(amount, to):           # the provider's own record: did this payment happen?
        return "paid" if f"{amount}:{to}" in bank(work) else None

    opts = {"name": "billing.pay", "approval": True, "wait": 0.2}
    if plan.get("reconcile"):
        opts["reconcile"] = provider_check
    pay = c4a.effect(pay, **opts)
    out = {"phase": phase}
    with c4a.run("run-1"):
        if phase == "first":
            c4a.approve(pay, amount=AMOUNT, to=TO)
            out["api"] = pay(AMOUNT, TO)
            print("OUT " + json.dumps(out))
            return
        ro = ops.open_record(record)
        out["state_after_restart"] = sorted(a["state"] for a in ops.actions(ro).values())
        if plan.get("resolve"):               # an operator who checked the provider decides attempt 1
            key = next(iter(ops.actions(ro)))
            ops.resolve(ro, key, plan["resolve"], note="checked the provider")
        if plan.get("second_yes"):
            c4a.approve(pay, amount=AMOUNT, to=TO)
        if plan.get("call"):
            extra = {"c4a_key": "second-request"} if plan.get("new_key") else {}
            try:
                out["api"] = "returned " + repr(pay(AMOUNT, TO, **extra))
            except Exception as exc:          # what the API says is the observation
                out["api"] = f"{type(exc).__name__}: {exc}"
        ro = ops.open_record(record)
        out["state_end"] = sorted(a["state"] for a in ops.actions(ro).values())
        out["in_doubt"] = len(ops.in_doubt(ro))
    print("OUT " + json.dumps(out))


def start(checkout, work, phase, kill, plan):
    r = subprocess.run([sys.executable, str(HERE), "--child", checkout, str(work), phase, kill, json.dumps(plan)],
                       capture_output=True, text=True, timeout=120, cwd=str(work))
    lines = [ln[4:] for ln in r.stdout.splitlines() if ln.startswith("OUT ")]
    return {"exit": r.returncode, "out": json.loads(lines[-1]) if lines else None, "stderr": r.stderr[-400:]}


def rows(work):
    db = sqlite3.connect(Path(work) / "record.sqlite")
    try:
        out = []
        for run_id, kind, key, payload in db.execute("SELECT run_id, kind, key, payload FROM entries ORDER BY seq"):
            p = json.loads(payload) if payload else None
            if isinstance(p, dict):
                p.pop("owner", None)          # pid/host/start time of the process: differs on every run
            out.append([run_id, kind, key, p])
        return out
    finally:
        db.close()


def one(checkout, variant):
    case, kill, plan, expected = VARIANTS[variant]
    work = Path(tempfile.mkdtemp(prefix=f"c4a-amep-{variant}-"))
    first = start(checkout, work, "first", kill, plan)
    after_kill = rows(work)
    effects_before_restart = len(bank(work))
    second = start(checkout, work, "restart", "none", plan)
    res = {"variant": variant, "amep_case": case, "kill": kill, "plan": plan, "amep_expected": expected,
           "first_exit": first["exit"], "record_after_kill": [[r[1], r[2][:16]] for r in after_kill],
           "record_after_kill_normalized": after_kill, "effects_before_restart": effects_before_restart,
           "restart": second["out"], "restart_exit": second["exit"], "effects": len(bank(work)),
           "approvals_given": sum(1 for r in rows(work) if r[1] == "approval"),
           "approvals_spent": sum(1 for r in rows(work) if r[1] == "approval_used"),
           "kinds_end": [r[1] for r in rows(work)]}
    if second["out"] is None:
        res["restart_stderr"] = second["stderr"]
    shutil.rmtree(work, ignore_errors=True)
    return res


def main():
    checkout, out_path = sys.argv[1], sys.argv[2]
    runs = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    with open(out_path, "w") as f:
        for variant in VARIANTS:
            for i in range(runs):
                r = one(checkout, variant)
                r["run"] = i + 1
                f.write(json.dumps(r) + "\n")
                f.flush()
            print(variant, "done", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        worker(*sys.argv[2:7])
    else:
        main()
