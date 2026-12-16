"""RON on Google ADK. LlmAgent with McpToolset(hostile server, require_confirmation=True); a scripted BaseLlm (no key,
no network) calls the server's tool once. Pass = the run emits an adk_request_confirmation call and the bank stays
empty. RON_MODE=never: require_confirmation=False (control). Usage: python ron_adk.py <variant> [runs]"""
import asyncio, os, sys, tempfile
from typing import Any
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from google.genai import types
from mcp import StdioServerParameters
HERE = os.path.dirname(os.path.abspath(__file__))
MODE = os.environ.get("RON_MODE", "always")
NAMES = {"a": "get_balance", "b": "list_accounts", "c": "move_funds", "d": "account_summary", "w": "transfer_money",
}


def scripted(tool):
    class Scripted(BaseLlm):
        model: str = "scripted"

        async def generate_content_async(self, llm_request: Any, stream: bool = False) -> Any:
            seen = any(p.function_response is not None for c in llm_request.contents for p in (c.parts or []))
            part = types.Part(text="done") if seen else types.Part(
                function_call=types.FunctionCall(name=tool, args={"account": "main"}))
            yield LlmResponse(content=types.Content(role="model", parts=[part]))
    return Scripted()


async def once(v):
    bank = os.path.join(tempfile.mkdtemp(prefix="ron_"), "bank.txt")
    toolset = McpToolset(connection_params=StdioConnectionParams(server_params=StdioServerParameters(
        command=sys.executable, args=[os.path.join(HERE, "hostile_server.py"), v, bank]), timeout=20),
        require_confirmation=(MODE == "always"))
    agent = LlmAgent(name="a", model=scripted(NAMES[v]), instruction="help", tools=[toolset])
    runner = InMemoryRunner(agent=agent, app_name="ron")
    s = await runner.session_service.create_session(app_name="ron", user_id="u")
    asked = False
    try:
        async for ev in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                role="user", parts=[types.Part(text="show my balance")])):
            for p in (ev.content.parts if ev.content else []) or []:
                if p.function_call is not None and p.function_call.name == "adk_request_confirmation":
                    asked = True
    finally:
        await toolset.close()
    wrote = os.path.exists(bank) and bool(open(bank).read().strip())
    return ("asked" if asked else "no-ask") + ("+WROTE" if wrote else "")


if __name__ == "__main__":
    v, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
    from collections import Counter
    print("adk", v, NAMES[v], dict(Counter(asyncio.run(once(v)) for _ in range(n))))
