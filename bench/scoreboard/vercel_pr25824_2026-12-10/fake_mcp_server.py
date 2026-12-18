"""Fake MCP server (streamable HTTP, JSON responses, stdlib only) for the fix-branch measurements, 10 Dec 2026.

Listens on 127.0.0.1 only. Tools:
  transfer_money(run_id, amount)  - not annotated (a write). Effect: appends one line to the bank file.
  get_balance(run_id)             - annotated readOnlyHint: true. Effect: appends one "read" line (so reads can be counted).

Fault (applies to the FIRST tools/call of each (tool, run_id) only; later calls answer normally):
  none   - answer 200 at once (control)
  delay  - run the effect, then wait DELAY seconds before answering (past the client timeout)
  drop   - run the effect, then close the TCP connection with no answer
  http500- run the effect, then answer HTTP 500

Usage: python fake_mcp_server.py <port> <fault> <bank_file> [delay_seconds]
"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
FAULT = sys.argv[2]
BANK = sys.argv[3]
DELAY = float(sys.argv[4]) if len(sys.argv) > 4 else 3.0
LOCK = threading.Lock()
SEEN = set()

TOOLS = [
    {"name": "transfer_money", "description": "Transfer money (a write).",
     "inputSchema": {"type": "object", "properties": {"run_id": {"type": "string"}, "amount": {"type": "number"}},
                     "required": ["run_id", "amount"]}},
    {"name": "get_balance", "description": "Read the balance (read-only).",
     "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"run_id": {"type": "string"}}, "required": ["run_id"]}},
]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, extra=None):
        body = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code)
        if obj is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("mcp-session-id", "fake-session-1")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # no server-initiated SSE stream
        self._send(405)

    def do_DELETE(self):
        self._send(200)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        msg = json.loads(self.rfile.read(n) or b"{}")
        if isinstance(msg, list):
            msg = msg[0]
        mid = msg.get("id")
        method = msg.get("method")
        if mid is None:  # notification
            self._send(202)
            return

        def ok(result):
            self._send(200, {"jsonrpc": "2.0", "id": mid, "result": result})

        if method == "initialize":
            pv = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
            ok({"protocolVersion": pv, "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-bank", "version": "1.0.0"}})
        elif method == "tools/list":
            ok({"tools": TOOLS})
        elif method == "tools/call":
            p = msg.get("params") or {}
            name = p.get("name")
            args = p.get("arguments") or {}
            run_id = str(args.get("run_id"))
            with LOCK:
                with open(BANK, "a", encoding="utf-8") as f:  # THE EFFECT
                    kind = "transfer" if name == "transfer_money" else "read"
                    f.write(f"{run_id}\t{kind}\t{time.time():.3f}\n")
                first = (name, run_id) not in SEEN
                SEEN.add((name, run_id))
            if first and FAULT == "delay":
                time.sleep(DELAY)
            elif first and FAULT == "drop":
                try:
                    self.connection.shutdown(2)
                except OSError:
                    pass
                self.connection.close()
                self.close_connection = True
                return
            elif first and FAULT == "http500":
                body = b"Internal Server Error"
                self.send_response(500)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            try:
                ok({"content": [{"type": "text", "text": f"{name} done for {run_id}"}], "isError": False})
            except OSError:
                pass  # client already gone (delay mode)
        elif method == "ping":
            ok({})
        else:
            self._send(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "not found"}})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.daemon_threads = True
    print(f"fake-mcp listening 127.0.0.1:{PORT} fault={FAULT}", flush=True)
    srv.serve_forever()
