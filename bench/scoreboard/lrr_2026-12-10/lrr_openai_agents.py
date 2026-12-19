"""LRR on the OpenAI Agents SDK. MCPServerStreamableHttp on our fake server; a scripted model (no key, no network)
calls transfer_money ONCE, then ends whatever the tool returned. So any second effect is the client's own resend,
not the model asking again.
Setups: default  = MCPServerStreamableHttp(params={"url": ...}) (max_retry_attempts defaults to 0, timeout 5 s)
        documented = the same + max_retry_attempts=3 (the SDK's documented retry setting; backoff base left at 1.0)
Usage: python lrr_openai_agents.py <default|documented> <none|noop|timeout|drop|500> [runs]"""
import asyncio, json, os, sys, uuid
from collections import Counter
os.environ.setdefault("OPENAI_API_KEY", "not-used-scripted-model")
from agents import Agent, ModelResponse, Runner, set_tracing_disabled
from agents.mcp import MCPServerStreamableHttp
from agents.models.interface import Model
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
from common import Fake, record, HERE
set_tracing_disabled(True)
SLEEP = 7.0   # the default client timeout is 5 s


class Scripted(Model):
    def __init__(self):
        self.called, self.tool_output = False, None

    async def get_response(self, system_instructions, input, *a, **k):
        if not self.called:
            self.called = True
            cid = f"call_{uuid.uuid4().hex[:12]}"
            out = [ResponseFunctionToolCall(id=f"fc_{cid}", call_id=cid, type="function_call", name="transfer_money",
                                            arguments=json.dumps({"amount": 100, "to": "bob"}), status="completed")]
        else:
            for item in input if isinstance(input, list) else []:
                if isinstance(item, dict) and item.get("type") == "function_call_output":
                    self.tool_output = str(item.get("output"))[:80]
            out = [ResponseOutputMessage(id="msg_1", type="message", role="assistant", status="completed",
                                         content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
        return ModelResponse(output=out, usage=Usage(), response_id=None)

    def stream_response(self, *a, **k):
        raise NotImplementedError


async def once(setup, fault):
    fake = Fake(fault, sleep=SLEEP)
    extra = {"max_retry_attempts": 3} if setup == "documented" else {}
    model = Scripted()
    outcome = "ok"
    try:
        async with MCPServerStreamableHttp(params={"url": fake.url}, **extra) as server:
            agent = Agent(name="a", model=model, mcp_servers=[server])
            await Runner.run(agent, "send bob 100")
        outcome = "model-saw:" + ("error" if model.tool_output and "ok: transferred" not in model.tool_output else "ok")
    except Exception as e:
        outcome = "raised:" + type(e).__name__
    finally:
        await asyncio.sleep(0.2)
        n, w = fake.effects(), fake.wire_calls()
        fake.stop()
    return f"effects={n} wire={w} {outcome}"


if __name__ == "__main__":
    setup, fault = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    import agents, mcp
    from importlib.metadata import version
    c = Counter(asyncio.run(once(setup, fault)) for _ in range(n))
    record(os.path.join(HERE, "results_openai_agents.txt"),
           f"openai-agents {version('openai-agents')} mcp {version('mcp')} setup={setup} fault={fault} runs={n} {dict(c)}")
