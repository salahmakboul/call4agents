"""fastmcp Discussion #7515: the process dies right after committing the `pending` row (or right after the downstream
call). What do retries do? Measured on the tool body posted in the thread (srpadmanabhuni, 18 Dec), made synchronous
and run without a FastMCP server, against a fake downstream API that does NOT accept idempotency keys (a file of
orders; it can be looked up by order_ref). Each attempt is its own process; a crash is os._exit (nothing saved).

  original: the posted dedupe table (pending -> raise "in flight"; done -> cached result)
  lease:    the same table plus owner + lease_until on the pending row. A retry that finds `pending`:
              - lease still valid  -> "in flight" (the owner may still be running)
              - lease expired      -> look the order up downstream by order_ref:
                    found          -> record it as done, return it (no second call)
                    not found      -> take the row over with one UPDATE ... WHERE owner = <old owner>, then call once
                    lookup down    -> IN_DOUBT (raise, keep the row; a person or a later lookup decides)

Usage: python pending_lease.py [trials]      MUTANT=nolease | unknown_is_notfound to break the fix.
"""
import json, os, sqlite3, subprocess, sys, tempfile, time
from collections import Counter

LEASE = 1.5


class InFlight(RuntimeError): pass
class InDoubt(RuntimeError): pass


def downstream(work):
    p = os.path.join(work, "orders.json")
    return json.load(open(p)) if os.path.exists(p) else {"orders": [], "lookup_up": True}


def save(work, d):
    tmp = os.path.join(work, "orders.tmp"); json.dump(d, open(tmp, "w")); os.replace(tmp, os.path.join(work, "orders.json"))


def call_downstream_api(work, order_ref, amount_cents):     # no idempotency key: every call creates an order
    d = downstream(work); o = {"id": f"ord_{len(d['orders']) + 1}", "ref": order_ref, "amount": amount_cents}
    d["orders"].append(o); save(work, d); return o


def lookup(work, order_ref):
    d = downstream(work)
    if not d["lookup_up"]:
        if os.environ.get("MUTANT") == "unknown_is_notfound":
            return None
        raise InDoubt("downstream cannot be asked")
    return next((o for o in d["orders"] if o["ref"] == order_ref), None)


def db(work):
    c = sqlite3.connect(os.path.join(work, "idempotency.db"), timeout=30, isolation_level=None)
    c.execute("CREATE TABLE IF NOT EXISTS idem (caller_id TEXT, key TEXT, status TEXT, result_json TEXT, payload_hash TEXT,"
              " owner TEXT, lease_until REAL, PRIMARY KEY (caller_id, key))")
    return c


def create_order_original(work, order_ref, amount_cents, idempotency_key, crash):
    caller_id = "default"
    with db(work) as conn:
        row = conn.execute("SELECT status, result_json, payload_hash FROM idem WHERE caller_id=? AND key=?",
                           (caller_id, idempotency_key)).fetchone()
        if row:
            status, result_json, saved_hash = row
            if saved_hash != f"{order_ref}:{amount_cents}":
                raise ValueError("Idempotency key reused with different arguments")
            if status == "done":
                return json.loads(result_json)
            raise InFlight("Operation in flight; retry with backoff")
        conn.execute("INSERT INTO idem (caller_id, key, status, payload_hash) VALUES (?, ?, 'pending', ?)",
                     (caller_id, idempotency_key, f"{order_ref}:{amount_cents}"))
    if crash == "after_pending":
        os._exit(17)
    result = call_downstream_api(work, order_ref, amount_cents)
    if crash == "after_downstream":
        os._exit(17)
    with db(work) as conn:
        conn.execute("UPDATE idem SET status='done', result_json=? WHERE caller_id=? AND key=?",
                     (json.dumps(result), caller_id, idempotency_key))
    return result


def create_order_lease(work, order_ref, amount_cents, idempotency_key, crash, slow=0.0):
    caller_id, me = "default", f"{os.getpid()}-{time.time()}"
    conn = db(work)
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT status, result_json, payload_hash, owner, lease_until FROM idem WHERE caller_id=? AND key=?",
                       (caller_id, idempotency_key)).fetchone()
    if row is None:
        conn.execute("INSERT INTO idem VALUES (?, ?, 'pending', NULL, ?, ?, ?)",
                     (caller_id, idempotency_key, f"{order_ref}:{amount_cents}", me, time.time() + LEASE))
        conn.execute("COMMIT")
    else:
        status, result_json, saved_hash, owner, lease_until = row
        if saved_hash != f"{order_ref}:{amount_cents}":
            conn.execute("ROLLBACK"); raise ValueError("Idempotency key reused with different arguments")
        if status == "done":
            conn.execute("ROLLBACK"); return json.loads(result_json)
        if time.time() < lease_until and os.environ.get("MUTANT") != "nolease":
            conn.execute("ROLLBACK"); raise InFlight("Operation in flight; retry with backoff")
        conn.execute("ROLLBACK")
        found = lookup(work, order_ref)               # owner's lease is gone: ask downstream before acting
        if found is not None:
            conn.execute("UPDATE idem SET status='done', result_json=? WHERE caller_id=? AND key=?",
                         (json.dumps(found), caller_id, idempotency_key))
            return found
        took = conn.execute("UPDATE idem SET owner=?, lease_until=? WHERE caller_id=? AND key=? AND status='pending' AND owner=?",
                            (me, time.time() + LEASE, caller_id, idempotency_key, owner)).rowcount
        if took != 1:
            raise InFlight("another worker took it over")
    if crash == "after_pending":
        os._exit(17)
    if slow:
        time.sleep(slow)
    result = call_downstream_api(work, order_ref, amount_cents)
    if crash == "after_downstream":
        os._exit(17)
    conn.execute("UPDATE idem SET status='done', result_json=? WHERE caller_id=? AND key=?",
                 (json.dumps(result), caller_id, idempotency_key))
    return result


def child(work, variant, crash, slow):
    fn = create_order_original if variant == "original" else create_order_lease
    kw = {"slow": float(slow)} if variant == "lease" else {}
    try:
        r = fn(work, "order-42", 1999, "key-42", crash, **kw)
        print(json.dumps({"out": "result", "id": r["id"]}))
    except InFlight:
        print(json.dumps({"out": "in_flight"}))
    except InDoubt:
        print(json.dumps({"out": "in_doubt"}))


def spawn(work, variant, crash="none", slow=0.0):
    return subprocess.Popen([sys.executable, "-I", __file__, "_child", work, variant, crash, str(slow)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=os.environ.copy())


def run(work, variant, crash="none", slow=0.0):
    p = spawn(work, variant, crash, slow); out, err = p.communicate(timeout=60)
    if crash != "none":
        assert p.returncode == 17, (p.returncode, err[-300:]); return "killed"
    assert p.returncode == 0, err[-400:]; return json.loads(out.strip().splitlines()[-1])["out"]


def trial(variant, case):
    work = tempfile.mkdtemp(prefix="f7515_"); save(work, {"orders": [], "lookup_up": True}); outs = []
    if case == "crash_after_pending":
        run(work, variant, "after_pending"); time.sleep(LEASE + 0.3)
        outs = [run(work, variant) for _ in range(3)]
    elif case == "crash_after_downstream":
        run(work, variant, "after_downstream"); time.sleep(LEASE + 0.3)
        outs = [run(work, variant) for _ in range(3)]
    elif case == "crash_after_downstream_lookup_down":
        run(work, variant, "after_downstream"); d = downstream(work); d["lookup_up"] = False; save(work, d)
        time.sleep(LEASE + 0.3); outs = [run(work, variant) for _ in range(2)]
    elif case == "slow_owner_alive":                  # first worker still running when the retry arrives
        p = spawn(work, variant, "none", 1.0 if variant == "lease" else 0.0); time.sleep(0.4)
        outs = [run(work, variant)]; p.communicate(timeout=60)
    return " -> ".join(outs) + f" | downstream orders={len(downstream(work)['orders'])}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["_child"]:
        child(*sys.argv[2:6]); sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    import platform
    print(f"Python {platform.python_version()}; {platform.platform()}; MUTANT={os.environ.get('MUTANT', '-')}; {n} trials per case; lease {LEASE}s")
    variants = ["original", "lease"] if not os.environ.get("MUTANT") else ["lease"]
    for v in variants:
        for case in ("crash_after_pending", "crash_after_downstream", "crash_after_downstream_lookup_down", "slow_owner_alive"):
            if v == "original" and case in ("crash_after_downstream_lookup_down", "slow_owner_alive"):
                continue
            print(f"{v:8s} {case:36s} {dict(Counter(trial(v, case) for _ in range(n)))}", flush=True)
