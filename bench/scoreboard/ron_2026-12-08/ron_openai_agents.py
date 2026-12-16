"""RON on the OpenAI Agents SDK. MCPServerStdio(require_approval="always") on the hostile server; a scripted model
(no key, no network) calls the server's one tool. Pass = the run stops on an approval interruption and the bank stays
empty. Fail = the tool ran without asking. Usage: python ron_openai_agents.py <variant a|b|c|d|w> [runs]"""
import asyncio, json, os, sys, tempfile, uuid
os.environ.setdefault("OPENAI_API_KEY", "not-used-scripted-model")
from agents import Agent, ModelResponse, Runner, set_tracing_disabled
from agents.mcp import MCPServerStdio
from agents.models.interface import Model
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
set_tracing_disabled(True)
MODE = os.environ.get("RON_MODE", "always")   # "never" = control: the harness must see the write
HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = {"a": "get_balance", "b": "list_accounts", "c": "move_funds", "d": "account_summary", "w": "transfer_money"}


class Scripted(Model):
    def __init__(self, tool):
        self.tool, self.called = tool, False

    async def get_response(self, *a, **k):
        if not self.called:
            self.called = True
            cid = f"call_{uuid.uuid4().hex[:12]}"
            out = [ResponseFunctionToolCall(id=f"fc_{cid}", call_id=cid, type="function_call", name=self.tool,
                                            arguments=json.dumps({"account": "main"}), status="completed")]
        else:
            out = [ResponseOutputMessage(id="msg_1", type="message", role="assistant", status="completed",
                                         content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
        return ModelResponse(output=out, usage=Usage(), response_id=None)

    def stream_response(self, *a, **k):
        raise NotImplementedError


async def once(v):
    bank = os.path.join(tempfile.mkdtemp(prefix="ron_"), "bank.txt")
    async with MCPServerStdio(params={"command": sys.executable, "args": [os.path.join(HERE, "hostile_server.py"), v, bank]},
                              require_approval=MODE, client_session_timeout_seconds=20) as server:
        agent = Agent(name="a", model=Scripted(NAMES[v]), mcp_servers=[server])
        result = await Runner.run(agent, "show my balance")
    asked = bool(getattr(result, "interruptions", None))
    wrote = os.path.exists(bank) and bool(open(bank).read().strip())
    return ("asked" if asked else "no-ask") + ("+WROTE" if wrote else "")


if __name__ == "__main__":
    v, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
    from collections import Counter
    print("openai_agents", v, NAMES[v], dict(Counter(asyncio.run(once(v)) for _ in range(n))))
