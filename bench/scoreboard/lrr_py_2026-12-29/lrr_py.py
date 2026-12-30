"""LRR on three more Python clients: langchain-mcp-adapters, smolagents, llama-index-tools-mcp.
A tool call reaches our fake server, the write happens, then the reply is lost. Does the client send it again?
No keys, no network. Each run has its own server and bank file.

Settings:
  langchain   default:    create_agent with the adapter's tool; a scripted model calls it ONCE, then answers.
              documented: the same with ToolRetryMiddleware(max_retries=3) from the LangChain docs.
  smolagents  default:    MCPClient, the tool is called directly (no documented retry setting for a tool call).
              A 3.0 s client timeout is set in every cell; LRR_SMOL_TIMEOUT=0 leaves the default.
  llamaindex  default:    BasicMCPClient + McpToolSpec, the tool is called directly.
              documented: the call inside a workflow step with retry_policy(stop=stop_after_attempt(4)).
Timeout: the client's read timeout is set to 3 s and the server holds the reply 5 s. No retry setting changes by that.
Usage: python lrr_py.py <client> <default|documented> <none|noop|timeout|drop|500> [runs]"""
import asyncio, os, subprocess, sys, warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from importlib.metadata import version
from common import Fake, record, HERE

warnings.filterwarnings("ignore")
LIMIT = int(os.environ.get("LRR_LIMIT", "30"))      # seconds a smolagents process may take, start included
SMOL_TIMEOUT = os.environ.get("LRR_SMOL_TIMEOUT", "1") == "1"
CALL = {"amount": 100, "to": "bob"}
PK = {"langchain": ["langchain", "langchain-mcp-adapters", "langgraph", "mcp"], "smolagents": ["smolagents", "mcpadapt", "mcp"],
      "llamaindex": ["llama-index-core", "llama-index-tools-mcp", "llama-index-workflows", "mcp"]}


async def langchain(url, documented, slow):
    from langchain.agents import create_agent
    from langchain.agents.middleware import ToolRetryMiddleware
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langchain_mcp_adapters.client import MultiServerMCPClient

    class Once(GenericFakeChatModel):
        def bind_tools(self, tools, **kw):
            return self
    conn = {"transport": "streamable_http", "url": url}
    if slow:
        conn["session_kwargs"] = {"read_timeout_seconds": timedelta(seconds=3)}
    tools = await MultiServerMCPClient({"bank": conn}).get_tools()
    model = Once(messages=iter([AIMessage(content="", tool_calls=[{"name": "transfer_money", "args": CALL, "id": "c1"}]),
                                AIMessage(content="done")]))
    mw = [ToolRetryMiddleware(max_retries=3, initial_delay=0.05, jitter=False)] if documented else []
    out = await create_agent(model, tools, middleware=mw).ainvoke({"messages": [("user", "send bob 100")]})
    return "tool_" + str(next(m for m in out["messages"] if m.type == "tool").status)


async def smolagents(url, documented, slow):
    from smolagents import MCPClient

    def go():
        # a float: mcpadapt 0.1.20 ignores a whole number here, its own default (5) included
        kw = {"client_session_timeout_seconds": 3.0} if SMOL_TIMEOUT else {}
        with MCPClient({"url": url, "transport": "streamable-http"}, structured_output=False, adapter_kwargs=kw) as tools:
            return next(t for t in tools if t.name == "transfer_money")(**CALL)
    r = await asyncio.to_thread(go)
    return "ok" if "transferred" in str(r) else "returned:" + str(r)[:40]


async def llamaindex(url, documented, slow):
    from llama_index.tools.mcp import BasicMCPClient, McpToolSpec
    tool = (await McpToolSpec(client=BasicMCPClient(url, timeout=3 if slow else 30)).to_tool_list_async())[0]
    if not documented:
        out = await tool.acall(**CALL)
        return "is_error" if out.is_error else "ok"
    from workflows import Workflow, step
    from workflows.events import StartEvent, StopEvent
    from workflows.retry_policy import retry_policy, stop_after_attempt, wait_fixed

    class Pay(Workflow):
        @step(retry_policy=retry_policy(wait=wait_fixed(0.05), stop=stop_after_attempt(4)))
        async def pay(self, ev: StartEvent) -> StopEvent:
            out = await tool.acall(**CALL)
            return StopEvent(result="is_error" if out.is_error else "ok")
    return await Pay(timeout=60).run()


def leaf(e):
    while getattr(e, "exceptions", None):
        e = e.exceptions[0]
    return type(e).__name__


def once(client, documented, fault):
    fake = Fake(fault, sleep=5.0)
    if client == "smolagents":          # its call can wait for ever, so each one runs in a process we can stop
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--one", client, fake.url, fault],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            out = (p.communicate(timeout=LIMIT)[0].strip().splitlines() or ["no output"])[-1]
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            out = f"no-answer-in-{LIMIT}s"
        n, w = fake.effects(), fake.wire_calls()
        fake.stop()
        return f"effects={n} wire={w} {out}"
    try:
        out = asyncio.run(asyncio.wait_for(globals()[client](fake.url, documented, fault == "timeout"), 60))
    except BaseException as e:
        out = "raised:" + leaf(e)
    n, w = fake.effects(), fake.wire_calls()
    fake.stop()
    return f"effects={n} wire={w} {out}"


if __name__ == "__main__":
    if sys.argv[1] == "--one":
        try:
            res = asyncio.run(globals()[sys.argv[2]](sys.argv[3], False, sys.argv[4] == "timeout"))
        except BaseException as e:
            res = "raised:" + leaf(e)
        print(res, flush=True)
        os._exit(0)
    client, setup, fault = sys.argv[1:4]
    n = int(sys.argv[4]) if len(sys.argv) > 4 else 20
    with ThreadPoolExecutor(int(os.environ.get("LRR_PARALLEL", "2"))) as ex:
        c = Counter(ex.map(lambda _: once(client, setup == "documented", fault), range(n)))
    vs = " ".join(f"{p} {version(p)}" for p in PK[client])
    record(os.path.join(HERE, os.environ.get("LRR_OUT", f"results_{client}.txt")),
           f"{sys.platform} py{sys.version.split()[0]} {vs} setup={setup} fault={fault} runs={n} {dict(c)}")
