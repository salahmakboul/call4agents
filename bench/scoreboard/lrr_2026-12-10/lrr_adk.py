"""LRR on Google ADK. LlmAgent + McpToolset(StreamableHTTPConnectionParams(url=<our fake server>)); a scripted
BaseLlm (no key, no network) calls transfer_money ONCE, then answers "done" whatever came back. So any second
effect is ADK's own resend, not the model asking again.
Setup: default only. McpToolset / StreamableHTTPConnectionParams expose no retry setting (read in the installed
source: url, headers, timeout, sse_read_timeout, terminate_on_close, httpx_client_factory). LRR-documented = n/a.
Timeout fault: env LRR_READ sets sse_read_timeout (default: ADK's own 300 s). The README says which value was used.
Usage: python lrr_adk.py <none|noop|timeout|drop|500> [runs]"""
import asyncio, os, sys, time
from collections import Counter
from typing import Any
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.genai import types
from common import Fake, record, HERE
READ = os.environ.get("LRR_READ")
SLEEP = float(os.environ.get("LRR_SLEEP", "8"))
SAW = []


class Scripted(BaseLlm):
    model: str = "scripted"

    async def generate_content_async(self, llm_request: Any, stream: bool = False) -> Any:
        resp = [p.function_response for c in llm_request.contents for p in (c.parts or []) if p.function_response]
        if resp:
            SAW.append(str(resp[-1].response)[:120])
            part = types.Part(text="done")
        else:
            part = types.Part(function_call=types.FunctionCall(name="transfer_money", args={"amount": 100, "to": "bob"}))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


async def once(fault):
    fake = Fake(fault, sleep=SLEEP)
    kw = {"sse_read_timeout": float(READ)} if READ else {}
    toolset = McpToolset(connection_params=StreamableHTTPConnectionParams(url=fake.url, **kw))
    agent = LlmAgent(name="a", model=Scripted(), instruction="help", tools=[toolset])
    runner = InMemoryRunner(agent=agent, app_name="lrr")
    s = await runner.session_service.create_session(app_name="lrr", user_id="u")
    outcome, t0 = "ok", time.time()
    try:
        async for ev in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                role="user", parts=[types.Part(text="send bob 100")])):
            pass
        outcome = "model-saw:" + ("ok" if SAW and "ok: transferred" in SAW[-1] else "error")
    except Exception as e:
        outcome = "raised:" + type(e).__name__
    finally:
        try:
            await toolset.close()
        except Exception:
            pass
        await asyncio.sleep(0.2)
        n, w = fake.effects(), fake.wire_calls()
        fake.stop()
    return f"effects={n} wire={w} {outcome} t={'>' if time.time() - t0 > SLEEP else '<'}sleep"


if __name__ == "__main__":
    fault = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    from importlib.metadata import version
    c = Counter(asyncio.run(once(fault)) for _ in range(n))
    record(os.path.join(HERE, "results_adk.txt"),
           f"google-adk {version('google-adk')} mcp {version('mcp')} setup=default fault={fault} runs={n} "
           f"sse_read_timeout={READ or 'default(300)'} sleep={SLEEP} {dict(c)}")
    if os.environ.get("LRR_DEBUG"):
        print("model saw:", SAW[-1:])
