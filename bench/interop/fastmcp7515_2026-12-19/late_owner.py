"""fastmcp #7515 follow-up (danielpanda19960118, 19 Dec 2026): the owner outlives its lease and wakes up late.

Same tool shape as pending_lease.py (owner + lease + lookup), fake downstream WITHOUT idempotency keys.
The first worker claims the row, then stalls longer than the lease; a retry finds the lease expired, looks the order up
(not there yet), takes the row over and calls downstream. Then the first worker wakes up.

Variants:
  plain   : as posted in the thread (no fencing).
  fence   : the row carries a token that grows on every takeover; the downstream remembers the highest token it saw
            for this order_ref and rejects a lower one (a fencing token checked at write time).
  recheck : before calling downstream, the worker renews its lease with UPDATE ... WHERE owner = me; 0 rows -> stop.
  both    : fence + recheck.

Timings (seconds after the first worker starts; lease 1.5 s; retry starts at 2.0 s):
  T1 late_after_takeover_call : first worker stalls 3.5 s -> its call lands AFTER the takeover's call.
  T2 late_between             : first worker stalls 2.5 s, retry stalls 1.0 s after its lookup -> the first worker's
                                call lands BETWEEN the takeover's lookup and the takeover's call.
  T3, T4: as T1, T2, but the first worker stalls AFTER its re-check (the window a re-check cannot see).
          (Without recheck, T3/T4 equal T1/T2.)
  T4c: as T4, but the takeover worker crashes (os._exit) after taking the row over, before its own write
       (xmohamedtariq's variant 1, 20 Dec): the same "called but not owner" signal with only one order.
Usage: python late_owner.py [trials] [T1,T2,T3,T4,T4c]

Usage: python late_owner.py [trials]
"""
import json, os, platform, sqlite3, subprocess, sys, tempfile, time

LEASE = 1.5


def dpath(work): return os.path.join(work, "orders.json")


def downstream(work):
    return json.load(open(dpath(work))) if os.path.exists(dpath(work)) else {"orders": [], "max_token": {}, "rejected": 0}


def save(work, d):
    tmp = os.path.join(work, "orders.tmp"); json.dump(d, open(tmp, "w")); os.replace(tmp, dpath(work))


def call_downstream_api(work, order_ref, amount_cents, token, fence):
    lock = os.path.join(work, "ds.lock")              # the fake service serialises its own writes
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL); break
        except FileExistsError:
            time.sleep(0.005)
    try:
        d = downstream(work)
        if fence and token < d["max_token"].get(order_ref, 0):
            d["rejected"] += 1; save(work, d); raise PermissionError("stale fencing token")
        d["max_token"][order_ref] = max(token, d["max_token"].get(order_ref, 0))
        o = {"id": f"ord_{len(d['orders']) + 1}", "ref": order_ref, "amount": amount_cents, "token": token}
        d["orders"].append(o); save(work, d); return o
    finally:
        os.close(fd); os.remove(lock)


def lookup(work, order_ref):
    return next((o for o in downstream(work)["orders"] if o["ref"] == order_ref), None)


def db(work):
    c = sqlite3.connect(os.path.join(work, "idem.db"), timeout=30, isolation_level=None)
    c.execute("CREATE TABLE IF NOT EXISTS idem (key TEXT PRIMARY KEY, status TEXT, result_json TEXT, owner TEXT,"
              " lease_until REAL, token INTEGER)")
    return c


def create_order(work, variant, stall_before_call, stall_after_recheck=0.0, crash_before_call=False):
    fence, recheck = variant in ("fence", "both"), variant in ("recheck", "both")
    key, ref, me = "key-42", "order-42", f"{os.getpid()}-{time.time()}"
    conn = db(work); conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT status, result_json, owner, lease_until, token FROM idem WHERE key=?", (key,)).fetchone()
    if row is None:
        token = 1
        conn.execute("INSERT INTO idem VALUES (?, 'pending', NULL, ?, ?, ?)", (key, me, time.time() + LEASE, token))
        conn.execute("COMMIT")
    else:
        status, result_json, owner, lease_until, token = row
        if status == "done":
            conn.execute("ROLLBACK"); return "result"
        if time.time() < lease_until:
            conn.execute("ROLLBACK"); return "in_flight"
        found = lookup(work, ref)
        if found is not None:
            conn.execute("UPDATE idem SET status='done', result_json=? WHERE key=?", (json.dumps(found), key))
            conn.execute("COMMIT"); return "found"
        token += 1
        conn.execute("UPDATE idem SET owner=?, lease_until=?, token=? WHERE key=? AND owner=?",
                     (me, time.time() + LEASE, token, key, owner))
        conn.execute("COMMIT")
    time.sleep(stall_before_call)
    if recheck:
        n = conn.execute("UPDATE idem SET lease_until=? WHERE key=? AND owner=? AND status='pending'",
                         (time.time() + LEASE, key, me)).rowcount
        if n != 1:
            return "lost_ownership"
    time.sleep(stall_after_recheck)
    if crash_before_call:
        os._exit(17)                                  # took the row over, crashed before its own write
    try:
        result = call_downstream_api(work, ref, 1999, token, fence)
    except PermissionError:
        return "fenced_off"
    n = conn.execute("UPDATE idem SET status='done', result_json=? WHERE key=? AND owner=?",
                     (json.dumps(result), key, me)).rowcount
    return "called" if n == 1 else "called_but_not_owner"


def spawn(work, variant, stall, after=0.0, crash=0):
    return subprocess.Popen([sys.executable, "-I", __file__, "_child", work, variant, str(stall), str(after), str(crash)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def trial(variant, timing):
    work = tempfile.mkdtemp(prefix="f7515late_"); save(work, downstream(work))
    first, retry = {"T1": ((3.5, 0), (0, 0)), "T2": ((2.5, 0), (1.0, 0)),
                    "T3": ((0, 3.5), (0, 0)), "T4": ((0, 2.5), (1.0, 0)),
                    "T4c": ((0, 2.5), (1.0, 0, 1))}[timing]
    p1 = spawn(work, variant, *first); time.sleep(2.0)
    p2 = spawn(work, variant, *retry)
    o2, e2 = p2.communicate(timeout=60); o1, e1 = p1.communicate(timeout=60)
    assert p1.returncode == 0 and p2.returncode == (17 if timing == "T4c" else 0), (e1[-300:], e2[-300:])
    d = downstream(work)
    return len(d["orders"]), f"first={o1.strip()} retry={o2.strip()}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["_child"]:
        print(create_order(sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5]), sys.argv[6] == '1')); sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    print(f"Python {platform.python_version()}; {platform.platform()}; {n} trials per cell; lease {LEASE}s; retry at 2.0s")
    timings = sys.argv[2].split(",") if len(sys.argv) > 2 else ["T1", "T2", "T3", "T4"]
    for timing in timings:
        for variant in ("plain", "fence", "recheck", "both"):
            counts, outs = {}, {}
            for _ in range(n):
                k, o = trial(variant, timing); counts[k] = counts.get(k, 0) + 1; outs[o] = outs.get(o, 0) + 1
            print(f"{timing} {variant:8s} orders {dict(sorted(counts.items()))}  outcomes {outs}", flush=True)
