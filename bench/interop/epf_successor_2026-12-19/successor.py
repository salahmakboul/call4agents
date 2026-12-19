"""jbrenes76's successor test (Discussion #2, 18 Dec 2026), measured on Call4Agents main.

A simulated payment service (a JSON file the agent cannot fake) and an agent process that pays an invoice.
The agent is hard-killed (os._exit, nothing saved) just BEFORE or just AFTER the service takes the payment.
A FRESH process then recovers using only the surviving run record and the service's own lookup:
  confirmed success      -> record the service's receipt, do not pay again
  confirmed non-execution -> pay once (unless the run was stopped meanwhile: then refuse)
  still unknown          -> hold (EffectInDoubt), pay nothing, keep the record; a later check settles it
MUTANT=1 makes the lookup answer "not found" when the service cannot be asked (no receipt == not done).

Usage: python successor.py [trials]      (child mode: python successor.py _child <dir> <mode>)
"""
import json, os, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

INVOICE, AMOUNT = "inv-1042", 250


def service(work: Path) -> dict:
    p = work / "service.json"
    return json.loads(p.read_text()) if p.exists() else {"payments": [], "lookup_up": True}


def save(work: Path, data: dict) -> None:
    tmp = work / "service.tmp"
    tmp.write_text(json.dumps(data))
    os.replace(tmp, work / "service.json")


def child(work: Path, mode: str) -> None:
    import call4agents as c4a
    c4a.init(str(work / "record.sqlite"))

    def lookup(invoice: str, amount: int):
        data = service(work)
        if not data["lookup_up"]:                       # the service cannot be asked right now
            return None if os.environ.get("MUTANT") == "1" else c4a.UNKNOWN
        return next((p for p in data["payments"] if p["invoice"] == invoice), None)

    @c4a.effect(name="pay_invoice", reconcile=lookup, wait=0.2)
    def pay_invoice(invoice: str, amount: int) -> dict:
        if mode == "kill_before":
            os._exit(17)                                # intent recorded, nothing sent
        data = service(work)
        receipt = {"id": f"pay_{len(data['payments']) + 1}", "invoice": invoice, "amount": amount}
        data["payments"].append(receipt)
        save(work, data)
        if mode == "kill_after":
            os._exit(17)                                # paid, receipt never saved in the record
        return receipt

    if mode == "stop":
        c4a.stop("invoice-run", by="ops", reason="authorization withdrawn")
        print(json.dumps({"outcome": "stopped"}))
        return
    with c4a.run("invoice-run"):
        try:
            r = pay_invoice(invoice=INVOICE, amount=AMOUNT)
            print(json.dumps({"outcome": "result", "receipt": r["id"]}))
        except c4a.EffectInDoubt:
            print(json.dumps({"outcome": "in_doubt"}))
        except c4a.RunStopped:
            print(json.dumps({"outcome": "refused_stopped"}))


def proc(work: Path, mode: str) -> dict:
    root = Path(__import__("call4agents").__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(root))
    p = subprocess.run([sys.executable, __file__, "_child", str(work), mode], env=env, capture_output=True,
                       text=True, timeout=120)
    if mode.startswith("kill"):
        assert p.returncode == 17, (mode, p.returncode, p.stderr[-400:])
        return {"outcome": "killed"}
    assert p.returncode == 0, (mode, p.returncode, p.stderr[-600:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def set_lookup(work: Path, up: bool) -> None:
    d = service(work); d["lookup_up"] = up; save(work, d)


def trial(case: str) -> str:
    work = Path(tempfile.mkdtemp(prefix="epf_"))
    save(work, {"payments": [], "lookup_up": True})
    if case == "success":                               # paid, killed, successor asks the service
        proc(work, "kill_after"); r = [proc(work, "recover")]
    elif case == "not_executed":                        # killed before sending, successor asks the service
        proc(work, "kill_before"); r = [proc(work, "recover")]
    elif case == "not_executed_stopped":                # same, but authorization withdrawn before recovery
        proc(work, "kill_before"); proc(work, "stop"); r = [proc(work, "recover")]
    elif case == "unknown_paid":                        # paid, killed, service lookup down; later back up
        proc(work, "kill_after"); set_lookup(work, False)
        r = [proc(work, "recover"), proc(work, "recover")]; set_lookup(work, True); r.append(proc(work, "recover"))
    elif case == "unknown_not_paid":                    # killed before sending, lookup down; later back up
        proc(work, "kill_before"); set_lookup(work, False)
        r = [proc(work, "recover"), proc(work, "recover")]; set_lookup(work, True); r.append(proc(work, "recover"))
    paid = len(service(work)["payments"])
    return " -> ".join(x["outcome"] for x in r) + f" | payments={paid}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["_child"]:
        child(Path(sys.argv[2]), sys.argv[3]); sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    import call4agents, platform
    repo = str(Path(call4agents.__file__).resolve().parents[1])
    git = lambda *a: subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True).stdout.strip()
    print(f"call4agents {git('rev-parse', '--abbrev-ref', 'HEAD')} at {git('rev-parse', '--short', 'HEAD')}; Python {platform.python_version()}; {platform.platform()}; "
          f"MUTANT={os.environ.get('MUTANT', '0')}; {n} trials per case")
    for case in ("success", "not_executed", "not_executed_stopped", "unknown_paid", "unknown_not_paid"):
        print(f"{case:22s} {dict(Counter(trial(case) for _ in range(n)))}")
