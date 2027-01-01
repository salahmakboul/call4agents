"""The agents of ../resume_control_2026-12-25/three_frameworks.py with another bank and another payment tool."""
import hashlib, importlib.util, os, sqlite3, sys, time, uuid
from pathlib import Path
HERE = Path(__file__).resolve().parent
ORDER = os.environ.get("ORDER", "order-1")                 # the thread / conversation / session id
BANK = os.environ.get("BANK", "")                          # one bank for all orders of a run
src = (HERE.parent / "resume_control_2026-12-25" / "three_frameworks.py").read_text(encoding="utf8")
for old in ("thread-1", "conv-1", "session-1"):
    assert f'"{old}"' in src
    src = src.replace(f'"{old}"', repr(ORDER))
T = importlib.util.module_from_spec(importlib.util.spec_from_loader("three", None))
T.__file__ = str(HERE / "rig.py"); exec(compile(src, "three_frameworks.py", "exec"), T.__dict__)


def db():
    c = sqlite3.connect(BANK, timeout=30)
    c.execute("create table if not exists pay(n integer primary key, k text unique, ref text, amount int, payee text, t real)")
    return c


def bank_pay(amount, to, key=None, ref=None):
    """Books the payment. The same key twice books once, as the official pages of many payment services describe it."""
    with db() as c: new = c.execute("insert or ignore into pay(k, ref, amount, payee, t) values(?,?,?,?,?)", (key, ref, amount, to, time.time())).rowcount
    return "paid" if new else "already paid"


def bank_find(ref):
    if os.environ.get("IN_FLIGHT") == "1" and not Path(BANK + ".settled").exists(): return False      # booked, not visible yet
    with db() as c: return c.execute("select count(*) from pay where ref=?", (ref,)).fetchone()[0] > 0


def make_pay(work, use_kit, run_id, crash, adapter=""):
    fix, when = os.environ.get("FIX", "none"), os.environ.get("CRASH", "after")
    saved = f"{ORDER}:c1"                                  # the order and the id of the approved call: both are in the saved state

    def pay(amount: int, to: str) -> str:
        args = hashlib.sha256(f"{amount}|{to}".encode()).hexdigest()
        key = {"none": None, "call4agents": None, "new_key": uuid.uuid4().hex, "args_key": args}.get(fix, saved)
        if fix == "look_first" and bank_find(key): return "already paid"
        if crash and when == "before": T.die()
        r = bank_pay(amount, to, None if fix == "look_first" else key, saved)
        if os.environ.get("REPLY_MS"):
            Path(BANK + ".booked").touch(); time.sleep(int(os.environ["REPLY_MS"]) / 1000)
        if crash: T.die()
        return r
    if fix != "call4agents": return pay, None
    import call4agents as c4a
    c4a.init(str(Path(work) / "c4a.sqlite"), secret=b"test-secret-0123456")
    inner = c4a.effect(pay, name="pay", approval=True)

    def guarded(**k):
        try: return inner(**k)
        except (c4a.ApprovalRequired, c4a.EffectInDoubt) as e:
            Path(BANK + ".stopped").write_text(type(e).__name__); raise
    return guarded, c4a


T.make_pay = make_pay
if __name__ == "__main__":                                 # rig.py <framework> <work> <approve_then_crash|no_crash> <phase>
    fw, work, case, phase = sys.argv[1:5]
    T.FRAMEWORKS[fw](Path(work), case, os.environ.get("FIX") == "call4agents", phase)
