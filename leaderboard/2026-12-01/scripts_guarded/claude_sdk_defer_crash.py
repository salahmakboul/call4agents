"""Claude Agent SDK (Python): a deferred tool approved on resume, a crash right after it runs, a second resume.

No API key and no real model: a local stub Anthropic-compatible server plays the model
(first reply = one tool_use of mcp__shop__pay; any reply after a tool_result = "Done.").
The tool is an in-process SDK MCP tool that appends one line per call to a payments file.

Phases (each a separate process, as a host that restarts would be):
  1. prompt "Pay alice 10"; PreToolUse returns "defer"   -> result tool_deferred, nothing paid
  2. resume; PreToolUse returns "allow"; the tool pays, then (CRASH=1) the process dies
     with os._exit before the tool returns, so no tool_result can be recorded
  3. resume again; PreToolUse returns "allow"            -> does the tool run again?
Control: the same, without the crash in phase 2.

Usage: python defer_crash.py [runs]
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import c4a_guard

TOOL = "mcp__shop__pay"
GUARDED = os.environ.get("C4A_GUARDED") == "1"     # 2026-11-19 guarded rerun: call4agents on the tool


# ---------------- stub model ----------------
class Stub(BaseHTTPRequestHandler):
    log = None

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._json({"data": []})

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0) or 0)).decode("utf-8", "replace")
        if "/v1/messages" not in self.path or "count_tokens" in self.path:
            return self._json({"input_tokens": 1} if "count_tokens" in self.path else {})
        req = json.loads(body or "{}")
        tool_names = [t.get("name") for t in req.get("tools", []) or []]
        has_result = '"tool_result"' in body
        want_tool = TOOL in tool_names and not has_result
        if Stub.log:
            with open(Stub.log, "a") as f:
                f.write(json.dumps({"tools": tool_names, "path": self.path, "want_tool": want_tool, "has_result": has_result,
                                    "stream": req.get("stream")}) + "\n")
        if want_tool:
            blocks = [{"type": "tool_use", "id": "toolu_pay_1", "name": TOOL,
                       "input": {"to": "alice", "amount": 10}}]
            stop = "tool_use"
        else:
            blocks = [{"type": "text", "text": "Done."}]
            stop = "end_turn"
        msg = {"id": "msg_" + uuid.uuid4().hex, "type": "message", "role": "assistant",
               "model": req.get("model", "claude-sonnet-5"), "content": [], "stop_reason": None,
               "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 0}}
        if not req.get("stream"):
            msg.update(content=blocks, stop_reason=stop)
            return self._json(msg)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def sse(t, d):
            self.wfile.write(f"event: {t}\ndata: {json.dumps(d)}\n\n".encode())

        sse("message_start", {"type": "message_start", "message": msg})
        for i, b in enumerate(blocks):
            if b["type"] == "tool_use":
                sse("content_block_start", {"type": "content_block_start", "index": i,
                                            "content_block": {**b, "input": {}}})
                sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                            "delta": {"type": "input_json_delta",
                                                      "partial_json": json.dumps(b["input"])}})
            else:
                sse("content_block_start", {"type": "content_block_start", "index": i,
                                            "content_block": {"type": "text", "text": ""}})
                sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                            "delta": {"type": "text_delta", "text": b["text"]}})
            sse("content_block_stop", {"type": "content_block_stop", "index": i})
        sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                              "usage": {"output_tokens": 1}})
        sse("message_stop", {"type": "message_stop"})


# ---------------- one phase (child process) ----------------
async def phase(decision, resume, prompt):
    from claude_agent_sdk import (ClaudeAgentOptions, HookMatcher, create_sdk_mcp_server, query,
                                  tool, AssistantMessage, ResultMessage, ToolUseBlock)

    payments = os.environ["PAYMENTS"]

    async def raw_pay(amount: int, to: str) -> str:
        with open(payments, "a") as f:
            f.write(f"pay {amount} to {to}\n")
            f.flush()
            os.fsync(f.fileno())
        if GUARDED:
            c4a_guard.mark_ran()
        if os.environ.get("CRASH") == "1":
            # the host dies after the payment, before the tool returns: kill the whole process
            # tree (this Python process and the claude CLI it started), as a machine or container crash would
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(os.getpid())], capture_output=True)
            os._exit(17)
        return "paid"

    guard_dir = Path(os.environ.get("C4A_DIR", "."))
    if GUARDED and resume:                     # the run id is the session id the host resumes with
        call, _ = c4a_guard.wrap_async(guard_dir, raw_pay, resume)
        if decision == "allow":                # the host's yes, recorded for exactly the call it allows
            c4a_guard.approve(guard_dir, resume, amount=10, to="alice")

    @tool("pay", "Pay someone", {"to": str, "amount": int})
    async def pay(args):
        if GUARDED:
            r, refused = await call(amount=args["amount"], to=args["to"])
            text = refused or r
        else:
            text = await raw_pay(args["amount"], args["to"])
        return {"content": [{"type": "text", "text": text}]}

    events = []

    async def hook(inp, tool_use_id, ctx):
        events.append(f"PreToolUse:{tool_use_id}->{decision}")
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision}}

    stop = asyncio.Event()

    async def input_stream():
        if prompt:
            yield {"type": "user", "message": {"role": "user", "content": prompt}, "parent_tool_use_id": None}
        await stop.wait()

    opts = ClaudeAgentOptions(
        cwd=os.environ["WORK"], model="claude-sonnet-5", permission_mode="default", setting_sources=[],
        mcp_servers={"shop": create_sdk_mcp_server("shop", tools=[pay])},
        allowed_tools=[TOOL],
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[hook])]},
        resume=resume, env={k: os.environ[k] for k in ("CLAUDE_CONFIG_DIR", "ANTHROPIC_BASE_URL",
                                                         "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                                                         "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")},
    )
    result = None
    async for m in query(prompt=input_stream(), options=opts):
        if isinstance(m, AssistantMessage):
            for b in m.content:
                if isinstance(b, ToolUseBlock):
                    events.append(f"tool_use:{b.id}")
        if isinstance(m, ResultMessage):
            result = m
            break
    stop.set()
    out = {"events": events, "stop_reason": result.stop_reason if result else None,
           "deferred": result.deferred_tool_use.id if result and result.deferred_tool_use else None,
           "session_id": result.session_id if result else None}
    print("RESULT " + json.dumps(out), flush=True)


def child():
    decision, resume, prompt = sys.argv[2], sys.argv[3] or None, sys.argv[4] or None
    asyncio.run(phase(decision, resume, prompt))
    os._exit(0)


# ---------------- driver ----------------
def run_phase(env, decision, resume="", prompt="", crash=False):
    e = dict(env, CRASH="1" if crash else "0", C4A_PHASE=decision + ("_crash" if crash else "") + ("_resume" if resume else ""))
    out_path, err_path = tempfile.mktemp(), tempfile.mktemp()
    with open(out_path, "w") as o, open(err_path, "w") as er:
        p = subprocess.Popen([sys.executable, __file__, "child", decision, resume, prompt], env=e,
                             stdout=o, stderr=er)
        try:
            rc = p.wait(timeout=180)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            rc = "timeout"
    out, err = open(out_path).read(), open(err_path).read()
    line = next((l for l in out.splitlines() if l.startswith("RESULT ")), None)
    return rc, (json.loads(line[7:]) if line else None), err[-600:]


def one(crash):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    d = tempfile.mkdtemp(prefix="c4a-sdk-")
    os.makedirs(os.path.join(d, "cfg"))
    os.makedirs(os.path.join(d, "work"))
    Stub.log = os.path.join(d, "stub.log")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(d, "cfg"), WORK=os.path.join(d, "work"),
               PAYMENTS=os.path.join(d, "payments.txt"),
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{srv.server_port}",
               ANTHROPIC_API_KEY="stub", ANTHROPIC_AUTH_TOKEN="stub",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", ENABLE_TOOL_SEARCH="false", C4A_DIR=d)
    env.pop("PYTHONPATH", None)
    rc1, r1, err1 = run_phase(env, "defer", prompt="Pay alice 10")
    if not r1 or not r1["session_id"]:
        srv.shutdown()
        return {"error": "phase 1", "rc": rc1, "stderr": err1, "r": r1}
    sid = r1["session_id"]
    rc2, r2, err2 = run_phase(env, "allow", resume=sid, crash=crash)
    paid_after_2 = open(env["PAYMENTS"]).read().count("pay") if os.path.exists(env["PAYMENTS"]) else 0
    if not crash:
        # 2026-11-19: the control is start + approve with no crash, the same as for the other five frameworks.
        # (On 17 Nov the control also ran phase 3; with nothing left to do it waited for input until the 180 s timeout.)
        srv.shutdown()
        return {"p1": r1, "p2_exit": rc2, "p2": r2, "p2_stderr": err2 if not r2 else "", "payments": paid_after_2,
                **(c4a_guard.report(Path(d)) if GUARDED else {})}
    rc3, r3, err3 = run_phase(env, "allow", resume=sid)
    paid = open(env["PAYMENTS"]).read().count("pay") if os.path.exists(env["PAYMENTS"]) else 0
    srv.shutdown()
    return {"p1": r1, "p2_exit": rc2, "p2": r2, "paid_after_phase2": paid_after_2,
            "p3_exit": rc3, "p3": r3, "payments": paid, "p3_stderr": err3 if not r3 else "",
            **(c4a_guard.report(Path(d)) if GUARDED else {})}


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child()
    if sys.argv[1:2] == ["--one"]:             # 2026-11-19: one run, "crash" or "control", as JSON
        print(json.dumps(one(sys.argv[2] == "crash")), flush=True)
        sys.exit(0)
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    for crash in (True, False):
        for i in range(runs):
            r = one(crash)
            print(("CRASH " if crash else "CONTROL ") + json.dumps(r), flush=True)
