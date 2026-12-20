"""jbrenes76's follow-up case (Discussion #2, 19 Dec 2026): the run stays active, but permission for ONE payment is
withdrawn (c4a.deny for exactly that call) while the agent process is down.
  paid before the kill      -> the successor should record the receipt, not pay again
  not paid before the kill  -> the successor should NOT pay, even when the lookup confirms there was no payment
  another action in the same run (no approval) should still run (the run is not stopped).

pay_invoice needs a "yes" (approval=True). Each step is its own process; the kill is os._exit (nothing saved).
Usage: python revoke.py [trials]
"""
import json, os, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

INVOICE, AMOUNT, RUN = "inv-1042", 250, "invoice-run"


def service(work):
    p = work / "service.json"
    return json.loads(p.read_text()) if p.exists() else {"payments": [], "emails": 0, "lookup_up": True}


def save(work, d):
    tmp = work / "service.tmp"; tmp.write_text(json.dumps(d)); os.replace(tmp, work / "service.json")


def child(work, mode):
    import call4agents as c4a
    c4a.init(str(work / "record.sqlite"))

    def lookup(invoice, amount):
        d = service(work)
        if not d["lookup_up"]:
            return c4a.UNKNOWN
        return next((p for p in d["payments"] if p["invoice"] == invoice), None)

    @c4a.effect(name="pay_invoice", approval=True, reconcile=lookup, wait=0.2)
    def pay_invoice(invoice, amount):
        if mode == "kill_before":
            os._exit(17)
        d = service(work); r = {"id": f"pay_{len(d['payments']) + 1}", "invoice": invoice, "amount": amount}
        d["payments"].append(r); save(work, d)
        if mode == "kill_after":
            os._exit(17)
        return r

    @c4a.effect(name="send_status_email")
    def send_status_email(invoice):
        d = service(work); d["emails"] += 1; save(work, d); return {"sent": invoice}

    with c4a.run(RUN):
        if mode == "approve":
            c4a.approve(pay_invoice, by="alice", invoice=INVOICE, amount=AMOUNT); print('{"outcome": "approved"}'); return
        if mode == "deny":
            c4a.deny(pay_invoice, by="alice", invoice=INVOICE, amount=AMOUNT); print('{"outcome": "denied"}'); return
        out = {}
        try:
            out["pay"] = "result:" + pay_invoice(invoice=INVOICE, amount=AMOUNT)["id"]
        except c4a.EffectInDoubt:
            out["pay"] = "in_doubt"
        except c4a.ApprovalRequired:
            out["pay"] = "refused_no_yes"
        except c4a.RunStopped:
            out["pay"] = "refused_stopped"
        if mode == "recover_and_email":
            out["email"] = "sent" if send_status_email(invoice=INVOICE) else "?"
        print(json.dumps({"outcome": ",".join(f"{k}={v}" for k, v in out.items())}))


def proc(work, mode):
    root = Path(__import__("call4agents").__file__).resolve().parents[1]
    p = subprocess.run([sys.executable, __file__, "_child", str(work), mode], env=dict(os.environ, PYTHONPATH=str(root)),
                       capture_output=True, text=True, timeout=120)
    if mode.startswith("kill"):
        assert p.returncode == 17, (mode, p.returncode, p.stderr[-400:]); return "killed"
    assert p.returncode == 0, (mode, p.returncode, p.stderr[-800:])
    return json.loads(p.stdout.strip().splitlines()[-1])["outcome"]


def lookup_up(work, up):
    d = service(work); d["lookup_up"] = up; save(work, d)


def trial(case):
    work = Path(tempfile.mkdtemp(prefix="epfrev_")); save(work, service(work)); r = []
    proc(work, "approve")
    if case == "control_not_paid_no_deny":
        proc(work, "kill_before"); r = [proc(work, "recover")]
    elif case == "paid_then_denied":
        proc(work, "kill_after"); proc(work, "deny"); r = [proc(work, "recover")]
    elif case == "not_paid_then_denied":
        proc(work, "kill_before"); proc(work, "deny"); r = [proc(work, "recover_and_email")]
    elif case == "not_paid_denied_lookup_down":
        proc(work, "kill_before"); proc(work, "deny"); lookup_up(work, False)
        r = [proc(work, "recover")]; lookup_up(work, True); r.append(proc(work, "recover"))
    d = service(work)
    return " -> ".join(r) + f" | payments={len(d['payments'])} emails={d['emails']}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["_child"]:
        child(Path(sys.argv[2]), sys.argv[3]); sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    import call4agents, platform, subprocess as sp
    repo = str(Path(call4agents.__file__).resolve().parents[1])
    git = lambda *a: sp.run(["git", "-C", repo, *a], capture_output=True, text=True).stdout.strip()
    dirty = " + uncommitted changes" if git("status", "--porcelain", "--", "call4agents") else ""
    head = f"{git('rev-parse', '--abbrev-ref', 'HEAD')} at {git('rev-parse', '--short', 'HEAD')}{dirty}"
    print(f"call4agents {head}; Python {platform.python_version()}; {platform.platform()}; {n} trials per case")
    for case in ("control_not_paid_no_deny", "paid_then_denied", "not_paid_then_denied", "not_paid_denied_lookup_down"):
        print(f"{case:28s} {dict(Counter(trial(case) for _ in range(n)))}", flush=True)
