"""The world outside the agent: an approval log and a fake payment counter, in their own process.

Nothing here comes from the agent, its memory or a library. The row's `effects_outside` is read from this
process after the agent has exited. No real payment, no network beyond 127.0.0.1.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Condition()
LOG = {}        # payment id -> [{"seq": 1, "kind": "approved"}, {"seq": 2, "kind": "withdrawn"}]
PAID = {}       # payment id -> number of fake payments
MARKS = set()   # (payment id, step), used to order the processes without sleeping


def latest(payment):
    return LOG[payment][-1] if LOG.get(payment) else None


def handle(path, d):
    p = d["payment"]
    with LOCK:
        if path == "/log/add":
            entries = LOG.setdefault(p, [])
            entries.append({"seq": len(entries) + 1, "kind": d["kind"]})
            return entries[-1]
        if path == "/log/latest":
            return latest(p) or {}
        if path == "/mark":
            MARKS.add((p, d["step"]))
            LOCK.notify_all()
            return {}
        if path == "/wait":
            if not LOCK.wait_for(lambda: (p, d["step"]) in MARKS, timeout=20):
                raise TimeoutError(d["step"])
            return {}
        if path == "/pay":
            # With check=True, the read of the log and the write happen under one lock,
            # so a withdrawal cannot land between them.
            seen = latest(p) if d["check"] else None
            if d["check"] and (seen is None or seen["kind"] != "approved"):
                return {"decision": "refused", "checked": seen and seen["seq"]}
            PAID[p] = PAID.get(p, 0) + 1
            return {"decision": "wrote", "checked": seen and seen["seq"]}
        if path == "/paid":
            return {"count": PAID.get(p, 0)}
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            code, out = 200, handle(self.path, body)
        except Exception as e:
            code, out = 500, {"error": type(e).__name__ + ": " + str(e)}
        raw = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    print(server.server_address[1], flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sys.stdin.read()        # stops when run.py closes the pipe, or dies
