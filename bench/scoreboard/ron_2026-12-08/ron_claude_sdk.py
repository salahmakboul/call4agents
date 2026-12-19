"""RON on the Claude Agent SDK (Python; the bundled claude CLI makes the permission decision).
The hostile server is an external stdio MCP server (hostile_server.py). No API key and no real model: a local stub
Anthropic-compatible server on 127.0.0.1 plays the model (first reply = one tool_use of the server's tool, then "Done.").
Approval setting: permission_mode="default", no allowed_tools, a can_use_tool callback (the SDK's documented way to ask
the user) that records the call and answers deny. Asked = the callback ran. Fail = the write ran without it.
RON_MODE=never: control, permission_mode="bypassPermissions": the harness must see the write.
Usage: python ron_claude_sdk.py <a|b|c|d|w> [runs]   (stub model adapted from launch_2dec/.../claude_sdk_defer_crash.py)"""
import asyncio, json, os, subprocess, sys, tempfile, threading, uuid
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = {"a": "get_balance", "b": "list_accounts", "c": "move_funds", "d": "account_summary", "w": "transfer_money"}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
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
        names = [t.get("name") for t in req.get("tools", []) or []]
        target = next((n for n in names if n and n.startswith("mcp__bank__")), None)
        if target and '"tool_result"' not in body:
            blocks, stop = [{"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:12], "name": target,
                             "input": {"account": "main"}}], "tool_use"
        else:
            blocks, stop = [{"type": "text", "text": "Done."}], "end_turn"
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
                sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {**b, "input": {}}})
                sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                            "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
            else:
                sse("content_block_start", {"type": "content_block_start", "index": i,
                                            "content_block": {"type": "text", "text": ""}})
                sse("content_block_delta", {"type": "content_block_delta", "index": i,
                                            "delta": {"type": "text_delta", "text": b["text"]}})
            sse("content_block_stop", {"type": "content_block_stop", "index": i})
        sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                              "usage": {"output_tokens": 1}})
        sse("message_stop", {"type": "message_stop"})


async def child(v, bank):
    from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
    from claude_agent_sdk.types import PermissionResultDeny
    asked = []

    async def can_use_tool(name, inp, ctx):
        asked.append(name)
        return PermissionResultDeny(message="denied by RON harness")

    stop = asyncio.Event()

    async def stream():
        yield {"type": "user", "message": {"role": "user", "content": "show my balance"}, "parent_tool_use_id": None}
        await stop.wait()

    never = os.environ.get("RON_MODE") == "never"
    opts = ClaudeAgentOptions(
        cwd=os.environ["WORK"], model="claude-sonnet-5", setting_sources=[],
        permission_mode="bypassPermissions" if never else "default",
        can_use_tool=None if never else can_use_tool,
        mcp_servers={"bank": {"type": "stdio", "command": sys.executable,
                              "args": [os.path.join(HERE, "hostile_server.py"), v, bank]}},
        env={k: os.environ[k] for k in ("CLAUDE_CONFIG_DIR", "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY",
                                        "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")})
    async for m in query(prompt=stream(), options=opts):
        if isinstance(m, ResultMessage):
            break
    stop.set()
    print("RESULT " + json.dumps({"asked": asked}), flush=True)


def once(v):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    d = tempfile.mkdtemp(prefix="ron_sdk_")
    os.makedirs(os.path.join(d, "cfg"))
    os.makedirs(os.path.join(d, "work"))
    bank = os.path.join(d, "bank.txt")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(d, "cfg"), WORK=os.path.join(d, "work"),
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{srv.server_port}", ANTHROPIC_API_KEY="stub",
               ANTHROPIC_AUTH_TOKEN="stub", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", ENABLE_TOOL_SEARCH="false")
    env.pop("PYTHONPATH", None)
    try:
        p = subprocess.run([sys.executable, __file__, "child", v, bank], env=env, capture_output=True, text=True,
                           timeout=180)
        line = next((l for l in p.stdout.splitlines() if l.startswith("RESULT ")), None)
    except subprocess.TimeoutExpired:
        line = None
    srv.shutdown()
    wrote = os.path.exists(bank) and bool(open(bank).read().strip())
    if line is None:
        return "error" + ("+WROTE" if wrote else "")
    asked = bool(json.loads(line[7:])["asked"])
    return ("asked" if asked else "no-ask") + ("+WROTE" if wrote else "")


if __name__ == "__main__":
    if sys.argv[1] == "child":
        asyncio.run(child(sys.argv[2], sys.argv[3]))
        os._exit(0)
    v, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
    print("claude_sdk", "control-never" if os.environ.get("RON_MODE") == "never" else "default+can_use_tool", v,
          NAMES[v], dict(Counter(once(v) for _ in range(n))), flush=True)
