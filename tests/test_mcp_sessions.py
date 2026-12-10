"""MCP adapter across sessions and restarts, with a REAL streamable-HTTP server (a subprocess on 127.0.0.1)
and real MCP client sessions. Run: python -m tests.test_mcp_sessions   (skips if `mcp` is not installed;
--require-frameworks makes a missing `mcp` a failure).

Found 10 Dec 2026 by our run of the lost-response test contract: a client that loses a reply often
reconnects with a NEW session (or the server restarts and issues new sessions) and resends the same
tools/call. The adapter's default run id is the Mcp-Session-Id, so that resend is a new action and runs
again. What is checked:
  - default: a repeat on the SAME session runs once; a resend on a NEW session runs again (the documented
    limit; also the control that shows the counter sees a double), and the server warns about it, once
  - run=c4a_mcp.header("X-Caller-Id"): the resend on a new session runs once and gets the first answer;
    another caller with identical arguments runs (no collision); a call without the header is refused
    and does not run; no warning
  - restart (new server process, same ledger): the same caller's resend runs once
"""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FAILED = []
ROOT = Path(__file__).resolve().parents[1]
WARNING_MARK = "keys its record by the Mcp-Session-Id"


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """The test server as a subprocess; always killed in stop()."""

    def __init__(self, ledger: str, effects: str, mode: str, log: str):
        self.port = free_port()
        self.log = log
        self.out = open(log, "a", encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen([sys.executable, "-m", "tests.c4a_mcp_session_server", str(self.port), ledger,
                                      effects, mode], cwd=str(ROOT), env=env, stdout=self.out, stderr=self.out)
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited: {Path(log).read_text(encoding='utf-8')[-800:]}")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return
            except OSError:
                time.sleep(0.2)
        self.stop()
        raise RuntimeError("server did not start in 30 s")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self.out.close()


async def _call(url: str, caller, title: str) -> str:
    """One NEW client session: initialize, one tools/call, close. Returns the result text (or the error)."""
    from mcp import ClientSession
    headers = {"X-Caller-Id": caller} if caller else {}
    try:
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client   # mcp 2.x
        transport = streamable_http_client(url, http_client=create_mcp_http_client(headers=headers))
    except ImportError:                                                                        # mcp 1.x
        from mcp.client.streamable_http import streamablehttp_client
        transport = streamablehttp_client(url, headers=headers)
    async with transport as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("create_ticket", {"title": title})
            text = " ".join(getattr(c, "text", "") for c in result.content)
            return ("ERROR: " if (getattr(result, "is_error", None) or getattr(result, "isError", None)) else "") + text


async def _same_session_twice(url: str, title: str):
    from mcp import ClientSession
    try:
        from mcp.client.streamable_http import streamable_http_client
        transport = streamable_http_client(url)
    except ImportError:
        from mcp.client.streamable_http import streamablehttp_client
        transport = streamablehttp_client(url)
    async with transport as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            a = await session.call_tool("create_ticket", {"title": title})
            b = await session.call_tool("create_ticket", {"title": title})
            return a.content[0].text, b.content[0].text


def call(url, caller, title, timeout=60):
    return asyncio.run(asyncio.wait_for(_call(url, caller, title), timeout))


def count(effects: str) -> int:
    p = Path(effects)
    return len(p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0


def main() -> int:
    try:
        import mcp  # noqa: F401
    except ImportError:
        if "--require-frameworks" in sys.argv:
            check("mcp is installed", False)
            return 1
        print("  skip  mcp not installed")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="c4a-mcp-sessions-"))

    # --- default run id (the Mcp-Session-Id)
    ledger, effects, log = str(tmp / "d.sqlite"), str(tmp / "d.effects"), str(tmp / "d.log")
    server = Server(ledger, effects, "session", log)
    try:
        a, b = asyncio.run(asyncio.wait_for(_same_session_twice(server.url, "printer on fire"), 60))
        check("default: a repeat on the same session runs once", count(effects) == 1 and a == b, (count(effects), a, b))
        call(server.url, None, "printer on fire")                 # lost reply: the client reconnects and resends
        check("default: a resend on a NEW session runs again (documented limit; control: the counter sees it)",
              count(effects) == 2, count(effects))
        call(server.url, None, "printer on fire")
    finally:
        server.stop()
    text = " ".join(Path(log).read_text(encoding="utf-8").split())   # the server's log handler wraps long lines
    check("default: the server warns that once-only holds per session, and names the fix",
          WARNING_MARK in text and "c4a_mcp.header(" in text, text[-600:])
    check("default: the warning is given once, not per call", text.count(WARNING_MARK) == 1, text.count(WARNING_MARK))

    # --- run=c4a_mcp.header("X-Caller-Id"): a stable caller identity
    ledger, effects, log = str(tmp / "c.sqlite"), str(tmp / "c.effects"), str(tmp / "c.log")
    server = Server(ledger, effects, "caller", log)
    try:
        first = call(server.url, "alice", "printer on fire")
        again = call(server.url, "alice", "printer on fire")      # new session, same caller, same call
        check("caller id: a resend on a new session runs once", count(effects) == 1, count(effects))
        check("caller id: the resend gets the first answer", first == again and "ticket #1" in first, (first, again))
        bob = call(server.url, "bob", "printer on fire")          # another caller, identical arguments
        check("caller id: another caller with identical arguments runs (no collision)",
              count(effects) == 2 and "ticket #2" in bob, (count(effects), bob))
        none = call(server.url, None, "printer on fire")
        refused = count(effects) == 2 and none.startswith("ERROR")
    finally:
        server.stop()
    # mcp 1.x returns the reason to the client; mcp 2.x hides it from the client and logs it on the server
    logged = " ".join(Path(log).read_text(encoding="utf-8").split())
    check("caller id: a call without the header is refused (no run id) and does not run",
          refused and ("could not find a run id" in none or "could not find a run id" in logged),
          (count(effects), none))
    server = Server(ledger, effects, "caller", log)              # restart: new process, same ledger
    try:
        after = call(server.url, "alice", "printer on fire")
        check("restart: the same caller's resend runs once and gets the first answer",
              count(effects) == 2 and after == first, (count(effects), after, first))
    finally:
        server.stop()
    text = " ".join(Path(log).read_text(encoding="utf-8").split())
    check("caller id: no session warning", WARNING_MARK not in text, text[-400:])

    print(f"\n{len(FAILED)} MCP session check(s) failed" if FAILED else "\nall MCP session checks pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
