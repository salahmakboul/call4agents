"""LRR, our own row, client side: Call4Agents around the code that sends the MCP call.

transfer(amount, to) speaks streamable HTTP to our fake server with the standard library (initialize,
notifications/initialized, tools/call; 3 s socket timeout). The CALLER resends on any error, up to 3 tries in all
(3 attempts). So without a guard a lost reply means a second transfer.
Setups:
  bare      no Call4Agents: the resend runs (expected: 2 effects). Shows the harness can see a resend.
  c4a       @c4a.effect on transfer (defaults). After the first error the action is in doubt; the resend raises
            EffectInDoubt and nothing is sent.
  c4a_wrong @c4a.effect(retry_on=(OSError, HTTPError)): the developer wrongly declares "these errors prove nothing
            happened". Shows the guard is only as good as that declaration.
Run id: one per run ("order-<n>"), record in a fresh SQLite file per run.
Usage: PYTHONPATH=<call4agents checkout> python lrr_call4agents_client.py <bare|c4a|c4a_wrong> <fault> [runs]"""
import json, os, sys, tempfile, urllib.error, urllib.request
from collections import Counter
import call4agents as c4a
from common import Fake, record, HERE

SETUP = sys.argv[1]


def post(url, msg, sid=None, timeout=3.0):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if sid:
        h["Mcp-Session-Id"] = sid
    req = urllib.request.Request(url, data=json.dumps(msg).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.headers.get("Mcp-Session-Id"), (r.read() or b"{}")


def make_transfer(url):
    def transfer(amount, to):
        sid, _ = post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "lrr", "version": "1"}}})
        post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        _, body = post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                             "params": {"name": "transfer_money", "arguments": {"amount": amount, "to": to}}}, sid)
        return json.loads(body)["result"]["content"][0]["text"]
    transfer.__qualname__ = transfer.__name__ = "transfer"
    if SETUP == "c4a":
        return c4a.effect(transfer)
    if SETUP == "c4a_wrong":
        return c4a.effect(transfer, retry_on=(OSError, urllib.error.HTTPError))
    return transfer


def once(i, fault):
    fake = Fake(fault, sleep=5.0)
    c4a.init(os.path.join(tempfile.mkdtemp(prefix="lrr_c4a_"), "record.sqlite"))
    transfer = make_transfer(fake.url)
    outcome = "no-success"
    try:
        with c4a.run(f"order-{i}"):
            for attempt in range(3):                     # the resending caller
                try:
                    transfer(100, "bob")
                    outcome = f"ok-on-try-{attempt + 1}"
                    break
                except c4a.EffectInDoubt:
                    outcome = f"in-doubt-on-try-{attempt + 1}"
                    break
                except Exception:
                    continue
    finally:
        import time
        time.sleep(0.2)
        n, w = fake.effects(), fake.wire_calls()
        fake.stop()
    return f"effects={n} wire={w} {outcome}"


if __name__ == "__main__":
    fault = sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    c = Counter(once(i, fault) for i in range(n))
    record(os.path.join(HERE, "results_call4agents.txt"),
           f"call4agents {c4a.__version__} (checkout c03a94e) side=client setup={SETUP} fault={fault} runs={n} {dict(c)}")
