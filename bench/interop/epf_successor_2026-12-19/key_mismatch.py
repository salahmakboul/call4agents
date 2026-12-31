"""Same key, different payload or principal, after a committed effect and a lost reply (jbrenes76, discussion 2).
usage: python key_mismatch.py [runs]   every worker is a new process; the payment service is a local SQLite file.
The service does NOT refuse duplicates, so a second effect would be visible. The lookup finds a receipt by key only."""
import os, sqlite3, subprocess, sys, tempfile
import call4agents as c4a

def db():
    d = sqlite3.connect("service.sqlite", isolation_level=None)
    d.execute("create table if not exists effects(key, principal, amount)"); d.execute("create table if not exists lookups(key)")
    return d

def worker(setup, principal, amount, crash):
    c4a.init("ledger.sqlite")
    def send(invoice, who, amt):
        db().execute("insert into effects values(?,?,?)", (invoice, who, amt))
        if crash == "crash": os._exit(9)                      # paid, reply lost
        return "receipt-of-%s-%s" % (who, amt)
    def find(invoice, **_):
        d = db(); d.execute("insert into lookups values(?)", (invoice,))
        row = d.execute("select principal, amount from effects where key=?", (invoice,)).fetchone()
        return "receipt-of-%s-%s" % row if row else None      # the genuine original receipt, whoever asks
    key = None if setup == "nokey" else (lambda invoice, **_: invoice)
    if setup == "hidden":                                     # the principal is not an argument of the tool
        @c4a.effect(name="pay", key=key, reconcile=find)
        def pay(invoice, amount): return send(invoice, principal, amount)
        call = lambda: pay(invoice="inv-1", amount=amount)
    else:
        @c4a.effect(name="pay", key=key, reconcile=find)
        def pay(invoice, principal, amount): return send(invoice, principal, amount)
        call = lambda: pay(invoice="inv-1", principal=principal, amount=amount)
    with c4a.run("job-1"):
        try: print("returned " + call())
        except (c4a.KeyConflict, c4a.EffectInDoubt) as e: print(type(e).__name__)

if len(sys.argv) > 2: worker(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]); sys.exit()

def finished():
    d = sqlite3.connect("file:ledger.sqlite?mode=ro", uri=True)
    t = [r[0] for r in d.execute("select name from sqlite_master where type='table'")]
    for name in t:
        cols = [c[1] for c in d.execute(f"pragma table_info({name})")]
        if "kind" in cols: return d.execute(f"select count(*) from {name} where kind='tool_done'").fetchone()[0]
    raise SystemExit("no record table with a kind column: %s" % t)

n = int(sys.argv[1]) if len(sys.argv) > 1 else 3; seen = {}; here = os.path.abspath(__file__); home = os.getcwd()
CASES = [("named", "alice", 100, "exact match"), ("named", "alice", 900, "payload changed"), ("named", "bob", 100, "principal changed"),
         ("named", "bob", 900, "both changed"), ("hidden", "bob", 100, "principal changed, not an argument"), ("nokey", "alice", 900, "payload changed, no key named")]
for setup, who, amt, label in CASES:
    for _ in range(n):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.chdir(d)
            def go(w, a, c="no"):
                p = subprocess.run([sys.executable, here, setup, w, str(a), c], capture_output=True, text=True)
                return p.returncode, p.stdout.strip() or p.stderr[-300:]
            first = go("alice", 100, "crash"); assert first[0] == 9, first
            changed = go(who, amt)[1]; s = db(); done = finished()
            looked = s.execute("select count(*) from lookups").fetchone()[0]
            original = go("alice", 100)[1]                    # then the original request itself recovers
            effects = s.execute("select count(*) from effects").fetchone()[0]; s.close(); os.chdir(home)
            k = (label, changed, done, looked, original, effects); seen[k] = seen.get(k, 0) + 1
print("call4agents", c4a.__version__, "python", sys.version.split()[0], sys.platform)
for (label, changed, done, looked, original, effects), v in seen.items():
    print(f"{label:36}| successor: {changed} | results recorded then: {done} | lookups: {looked} | original after: {original} | effects: {effects} | {v} runs")
