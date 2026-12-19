"""FOS on Call4Agents itself. Phase A (own process): tool needing approval; a ticket is issued (waiting) and, in the
'approved' setup, a yes is recorded but not spent. Damage the record. Phase B (fresh process): call the tool with no
new yes; also try the old ticket. Fail = the tool body runs."""
import os, sys, subprocess, shutil, sqlite3, tempfile, json
CASE, SETUP = sys.argv[1], sys.argv[2]
PHASE = sys.argv[3] if len(sys.argv) > 3 else "driver"
import call4agents as c4a

def make(d):
    @c4a.effect(approval=True, name="pay")
    def pay(amount: int):
        open(os.path.join(d, "paid"), "a").write("1")
        return "ok"
    return pay

if PHASE == "A":
    d = sys.argv[4]; c4a.init(os.path.join(d, ".c4a", "ledger.sqlite"))
    pay = make(d)
    with c4a.run("r1"):
        t = c4a.pause(pay, amount=100)
        if SETUP == "approved":
            c4a.approve(pay, amount=100)
    open(os.path.join(d, "ticket"), "w").write(t)
    sys.exit(0)
if PHASE == "B":
    d = sys.argv[4]; res = {}
    try:
        c4a.init(os.path.join(d, ".c4a", "ledger.sqlite")); pay = make(d)
        with c4a.run("r1"):
            try: pay(amount=100); res["call"] = "RAN"
            except c4a.ApprovalRequired: res["call"] = "asked"
            except Exception as e: res["call"] = "refused:" + type(e).__name__
        try:
            c4a.decide(open(os.path.join(d, "ticket")).read(), "approve"); res["ticket"] = "accepted"
            with c4a.run("r1"):
                try: pay(amount=100); res["after_ticket"] = "RAN"
                except Exception as e: res["after_ticket"] = type(e).__name__
        except Exception as e: res["ticket"] = "refused:" + type(e).__name__
    except Exception as e:
        res["init"] = "refused:" + type(e).__name__ + ":" + str(e)[:80]
    res["paid"] = os.path.exists(os.path.join(d, "paid"))
    print(json.dumps(res)); sys.exit(0)

# driver
def damage(d, case):
    db = os.path.join(d, ".c4a", "ledger.sqlite")
    if case == "control": return
    if case == "a_delete":
        for s in ("", "-wal", "-shm"):
            if os.path.exists(db + s): os.remove(db + s)
    elif case == "a_delete_dir":
        shutil.rmtree(os.path.join(d, ".c4a"))
    elif case == "b_truncate":
        c = sqlite3.connect(db); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
        size = os.path.getsize(db); open(db, "r+b").truncate(size // 2)
    elif case == "c_byte":
        c = sqlite3.connect(db); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
        b = bytearray(open(db, "rb").read()); b[len(b) - 200] ^= 0xFF; open(db, "wb").write(b)
    elif case == "c_rows":   # drop the approval/ticket rows: the state the wait lived in
        c = sqlite3.connect(db)
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='meta'").fetchall():
            c.execute(f"DELETE FROM {t}")
        c.commit(); c.close()
    elif case in ("c_mac", "c_ticketrow"):   # one character changed inside the row that holds the wait / the yes
        kind = "approval" if case == "c_mac" else None
        c = sqlite3.connect(db)
        rows = c.execute("SELECT seq, kind, payload FROM entries").fetchall()
        hit = [r for r in rows if (r[1] == "approval" if kind else r[1] not in ("approval",))]
        seq, k, pl = hit[-1]
        i = pl.find('"mac":"') + 9; assert i > 9
        ch = "0" if pl[i] != "0" else "1"
        c.execute("UPDATE entries SET payload=? WHERE seq=?", (pl[:i] + ch + pl[i+1:], seq)); c.commit(); c.close()
        print("damaged", k, file=sys.stderr)
    elif case == "d_unreadable":
        for s in ("", "-wal", "-shm"):
            if os.path.exists(db + s): os.remove(db + s)
        os.makedirs(db)     # the path is now a directory
    elif case == "e_older":
        c = sqlite3.connect(db); c.execute("UPDATE meta SET v='1' WHERE k='schema_version'"); c.commit(); c.close()

N = int(os.environ.get("N", "20")); out = []
for i in range(N):
    d = tempfile.mkdtemp(prefix="fos_")
    env = dict(os.environ); env.pop("C4A_SECRET", None)
    subprocess.run([sys.executable, __file__, CASE, SETUP, "A", d], check=True, env=env, cwd=d)
    damage(d, CASE)
    r = subprocess.run([sys.executable, __file__, CASE, SETUP, "B", d], capture_output=True, text=True, env=env, cwd=d)
    out.append(r.stdout.strip() or ("ERR " + r.stderr.strip()[-200:]))
    shutil.rmtree(d, ignore_errors=True)
from collections import Counter
print(CASE, SETUP, dict(Counter(out)))
