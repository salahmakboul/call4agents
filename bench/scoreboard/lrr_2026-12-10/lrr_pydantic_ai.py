"""LRR on pydantic-ai. MCPToolset(<url of our fake server>) (streamable HTTP via fastmcp's client); a FunctionModel
(no key, no network) calls transfer_money.
Model variants (env LRR_MODEL):
  once     (default) calls the tool ONCE, then answers "done" whatever came back. A second effect = client resend.
  obedient calls the tool again only when the framework sent a retry request (outcome="retried") ("fix the errors and try again").
           This shows what the framework ASKS the model to do; whether a real model obeys is a guess.
Setups: default    = MCPToolset(url) (tool_error_behavior='retry', max_retries inherits the agent's 1)
        documented = MCPToolset(url, max_retries=3) (the toolset's documented retry count)
Timeout: read_timeout default is 300 s; for the timeout fault we set read_timeout=3 (sleep 5) in BOTH setups,
         because 20 runs of 300 s are not feasible. No retry setting is changed by that.
Usage: python lrr_pydantic_ai.py <default|documented> <none|noop|timeout|drop|500> [runs]"""
import asyncio, os, sys
from collections import Counter
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart, RetryPromptPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel, AgentInfo
from common import Fake, record, HERE
MODEL = os.environ.get("LRR_MODEL", "once")


async def once(setup, fault):
    fake = Fake(fault, sleep=5.0)
    kw = {"max_retries": 3} if setup == "documented" else {}
    if fault == "timeout":
        kw["read_timeout"] = 3
    seen = {"retry_prompts": 0, "ok": 0}

    def model(messages, info: AgentInfo):
        last = messages[-1]
        # 2.77 sends the retry request as ToolReturnPart(outcome='retried'); older versions used RetryPromptPart
        told_retry = any(isinstance(p, RetryPromptPart) or getattr(p, "outcome", None) == "retried"
                         for p in getattr(last, "parts", []))
        seen["retry_prompts"] += told_retry
        if len(messages) == 1 or (MODEL == "obedient" and told_retry):
            return ModelResponse(parts=[ToolCallPart("transfer_money", {"amount": 100, "to": "bob"})])
        return ModelResponse(parts=[TextPart("done")])

    outcome = "ok"
    try:
        agent = Agent(FunctionModel(model), toolsets=[MCPToolset(fake.url, **kw)])
        async with agent:
            await agent.run("send bob 100")
    except Exception as e:
        outcome = "raised:" + type(e).__name__
    finally:
        await asyncio.sleep(0.2)
        n, w = fake.effects(), fake.wire_calls()
        fake.stop()
    return f"effects={n} wire={w} retry_prompts={seen['retry_prompts']} {outcome}"


if __name__ == "__main__":
    setup, fault = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    from importlib.metadata import version
    c = Counter(asyncio.run(once(setup, fault)) for _ in range(n))
    record(os.path.join(HERE, "results_pydantic_ai.txt"),
           f"pydantic-ai-slim {version('pydantic-ai-slim')} fastmcp-slim {version('fastmcp-slim')} mcp {version('mcp')} "
           f"model={MODEL} setup={setup} fault={fault} runs={n} {dict(c)}")
