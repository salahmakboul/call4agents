"""Probe: what an OpenAI Agents SDK RunState holds while a tool waits for approval (scripted model, no network)."""
import asyncio, json, os, sys, uuid
os.environ.setdefault("OPENAI_API_KEY", "not-used")
from agents import Agent, ModelResponse, Runner, function_tool, set_tracing_disabled
from agents.models.interface import Model
from agents.usage import Usage
from agents.run_state import RunState
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
set_tracing_disabled(True)
BANK = os.environ.get("BANK", "bank.txt")

@function_tool(needs_approval=True)
def pay(to: str, amount: int) -> str:
    """Pay someone."""
    open(BANK, "a").write(f"pay {amount} to {to}\n")
    return "paid"

class Scripted(Model):
    async def get_response(self, system_instructions, input, *a, **k):
        done = any(isinstance(i, dict) and i.get("type") == "function_call_output" for i in (input if isinstance(input, list) else []))
        if not done:
            out = [ResponseFunctionToolCall(id="fc_1", call_id="call_pay_1", type="function_call", name="pay",
                                            arguments=json.dumps({"to": "alice", "amount": 10}), status="completed")]
        else:
            out = [ResponseOutputMessage(id="m1", type="message", role="assistant", status="completed",
                                         content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
        return ModelResponse(output=out, usage=Usage(), response_id=None)
    def stream_response(self, *a, **k):
        raise NotImplementedError

async def main():
    agent = Agent(name="a", model=Scripted(), tools=[pay])
    r = await Runner.run(agent, "pay alice 10")
    print("interruptions:", [i.name if hasattr(i, "name") else i for i in r.interruptions])
    st = r.to_state()
    s = st.to_string() if hasattr(st, "to_string") else json.dumps(st.to_json())
    open("state_waiting.json", "w").write(s)
    st.approve(r.interruptions[0])
    s2 = st.to_string() if hasattr(st, "to_string") else json.dumps(st.to_json())
    open("state_approved.json", "w").write(s2)
    print(len(s), len(s2))
asyncio.run(main())
