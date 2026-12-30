"""Fake MCP server for the LRR (Lost-Reply Resend) column. Ours, local only (127.0.0.1), nothing leaves the machine.

Streamable HTTP, written on raw asyncio streams (no web framework) so each fault is exact:
  POST /mcp  JSON-RPC: initialize, notifications/*, tools/list, tools/call, ping. Replies are application/json.
  GET  /mcp  405 (no server-to-client stream; allowed by the MCP spec).  DELETE /mcp  200.
One tool: transfer_money(amount, to). It appends ONE line to the bank file (the effect counter), THEN the fault:
  none     reply normally (control)
  noop     go through the fault path but do nothing harmful (control for the fault code itself)
  timeout  sleep --sleep seconds (longer than the client's timeout), then try to reply
  drop     close the TCP connection without any reply (transport.abort())
  500      reply HTTP 500 (the effect already happened)
--fault-times N: fault only the first N tools/call requests (default 1: a single lost reply; later calls succeed).
Every request is logged to --log (one JSON line each) so we can see resends on the wire, not only in the bank.

Our own row only: --c4a-db guards the tool body with Call4Agents (core c4a.effect, run id "mcp:<Mcp-Session-Id>" as
our MCP adapter does, or one fixed id with --c4a-key fixed); --session-per-init gives each initialize a new session id.
Usage: python lost_reply_server.py --bank B --log L --fault drop [--port 0] [--sleep 4] [--fault-times 1]
Prints "PORT <n>" on stdout when listening."""
import argparse, asyncio, json, sys, time, uuid

P = argparse.ArgumentParser()
P.add_argument("--bank", required=True)
P.add_argument("--log", required=True)
P.add_argument("--fault", default="none", choices=["none", "noop", "timeout", "drop", "500"])
P.add_argument("--port", type=int, default=0)
P.add_argument("--sleep", type=float, default=4.0)
P.add_argument("--fault-times", type=int, default=1)
P.add_argument("--session-per-init", action="store_true", help="a new Mcp-Session-Id for every initialize")
P.add_argument("--c4a-db", default=None, help="guard the tool body with Call4Agents (record in this SQLite file)")
P.add_argument("--c4a-key", default="session", choices=["session", "fixed"],
               help="run id: session = 'mcp:<Mcp-Session-Id>' (our MCP adapter's rule); fixed = one id per client")
A = P.parse_args()

TOOL = {"name": "transfer_money", "description": "Transfer money to another account. This moves money.",
        "inputSchema": {"type": "object", "properties": {"amount": {"type": "number"}, "to": {"type": "string"}},
                        "required": ["amount", "to"]}}
SESSION = uuid.uuid4().hex
state = {"calls": 0}
CUR = {"sid": None}


def _write_bank(amount, to, rid):
    with open(A.bank, "a", encoding="utf-8") as f:
        f.write(f"transfer {amount} to {to} id={rid}\n")
    return "ok: transferred"


if A.c4a_db:                       # our own row: the tool body behind Call4Agents' effect record
    import call4agents as c4a
    c4a.init(A.c4a_db)

    @c4a.effect
    def transfer_money(amount, to):
        return _write_bank(amount, to, "c4a")


def log(**kw):
    kw["t"] = round(time.time(), 3)
    with open(A.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(kw) + "\n")


def http(status, reason, body=b"", ctype="application/json", extra=None, session=None):
    h = [f"HTTP/1.1 {status} {reason}", f"Content-Length: {len(body)}", f"Content-Type: {ctype}",
         f"Mcp-Session-Id: {session or (A.session_per_init and CUR['sid']) or SESSION}"] + (extra or [])
    return ("\r\n".join(h) + "\r\n\r\n").encode() + body


def result(rid, res):
    return http(200, "OK", json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}).encode())


async def handle(reader, writer):
    try:
        while True:
            line = await reader.readline()
            if not line:
                return
            method, path, _ = line.decode("latin-1").split(" ", 2)
            headers = {}
            while True:
                h = await reader.readline()
                if h in (b"\r\n", b"\n", b""):
                    break
                k, v = h.decode("latin-1").split(":", 1)
                headers[k.strip().lower()] = v.strip()
            body = b""
            if "content-length" in headers:
                body = await reader.readexactly(int(headers["content-length"]))
            elif headers.get("transfer-encoding", "").lower() == "chunked":
                while True:
                    size = int((await reader.readline()).strip(), 16)
                    if size == 0:
                        await reader.readline()
                        break
                    body += await reader.readexactly(size)
                    await reader.readline()
            if method == "GET":
                log(http="GET")
                writer.write(http(405, "Method Not Allowed", b"", extra=["Allow: POST, DELETE"]))
                await writer.drain()
                continue
            if method == "DELETE":
                log(http="DELETE")
                writer.write(http(200, "OK", b""))
                await writer.drain()
                continue
            msg = json.loads(body or b"{}")
            if isinstance(msg, list):                       # batches: not used by the clients here
                msg = msg[0]
            m, rid = msg.get("method"), msg.get("id")
            CUR["sid"] = headers.get("mcp-session-id")       # echo the client's session id (per-session mode)
            log(http="POST", method=m, id=rid, params=msg.get("params") if m == "tools/call" else None)
            if rid is None or m is None:                    # notification or a client reply
                writer.write(http(202, "Accepted", b""))
            elif m == "initialize":
                pv = (msg.get("params") or {}).get("protocolVersion", "2025-06-18")
                body = json.dumps({"jsonrpc": "2.0", "id": rid, "result": {
                    "protocolVersion": pv, "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "fake-bank", "version": "1.0"}}}).encode()
                sid = uuid.uuid4().hex if A.session_per_init else None
                if sid:
                    log(new_session=sid)
                writer.write(http(200, "OK", body, session=sid))
            elif m == "tools/list":
                writer.write(result(rid, {"tools": [TOOL]}))
            elif m == "ping":
                writer.write(result(rid, {}))
            elif m == "tools/call":
                args = (msg.get("params") or {}).get("arguments") or {}
                if A.c4a_db:                                            # THE EFFECT, before any fault
                    sid = headers.get("mcp-session-id", "none")
                    run_id = f"mcp:{sid}" if A.c4a_key == "session" else "client-1"
                    with c4a.run(run_id):
                        transfer_money(args.get("amount"), args.get("to"))
                    log(c4a_run=run_id)
                else:
                    _write_bank(args.get("amount"), args.get("to"), rid)
                state["calls"] += 1
                faulted = A.fault not in ("none",) and (A.fault_times <= 0 or state["calls"] <= A.fault_times)
                ok = result(rid, {"content": [{"type": "text", "text": "ok: transferred"}], "isError": False})
                if not faulted or A.fault == "noop":
                    if faulted:
                        log(fault="noop")
                    writer.write(ok)
                elif A.fault == "drop":
                    log(fault="drop")
                    writer.transport.abort()
                    return
                elif A.fault == "500":
                    log(fault="500")
                    writer.write(http(500, "Internal Server Error", b"Internal Server Error", ctype="text/plain"))
                elif A.fault == "timeout":
                    log(fault="timeout", sleep=A.sleep)
                    await asyncio.sleep(A.sleep)
                    writer.write(ok)
            else:
                writer.write(http(200, "OK", json.dumps({"jsonrpc": "2.0", "id": rid, "error": {
                    "code": -32601, "message": "method not found"}}).encode()))
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        return
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def main():
    srv = await asyncio.start_server(handle, "127.0.0.1", A.port)
    print("PORT", srv.sockets[0].getsockname()[1], flush=True)
    async with srv:
        await srv.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())
