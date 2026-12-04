"""A client that retries `tools/call` after a timeout, against a fake MCP server. No network, no API keys.

Run: python -m call4agents.examples.mcp_retries   (see docs/recipes/mcp_retries.md)"""
import tempfile
from pathlib import Path

import call4agents as c4a

REFUNDS = []  # the outside world: every refund the "bank" really paid


def bank_refund(order: str, amount: int) -> dict:
    REFUNDS.append((order, amount))
    return {"refund_id": f"re_{len(REFUNDS)}", "order": order, "amount": amount}


class FakeMcpServer:
    """Answers `tools/call` for one write tool. `guard` decides whether the tool is wrapped."""

    def __init__(self, guard: bool) -> None:
        self.guard = guard
        refund = bank_refund
        if guard:
            refund = c4a.effect(name="refund")(bank_refund)
        self._refund = refund

    def handle(self, request: dict) -> dict:
        args = request["params"]["arguments"]
        if self.guard:
            with c4a.run(f"mcp-request-{request['id']}"):  # the JSON-RPC id of the request
                result = self._refund(**args)
        else:
            result = self._refund(**args)
        return {"jsonrpc": "2.0", "id": request["id"], "result": result}


def client_call_with_retry(server: FakeMcpServer, request: dict) -> dict:
    """The first reply is lost (a timeout, or a 5xx from a proxy), so the client sends the same request again."""
    server.handle(request)  # the server ran it; the reply never arrived
    return server.handle(request)  # the retry


def scenario(guard: bool) -> int:
    """Run one retried request and return how many refunds the bank paid."""
    REFUNDS.clear()
    server = FakeMcpServer(guard)
    request = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
               "params": {"name": "refund", "arguments": {"order": "A-100", "amount": 40}}}
    reply = client_call_with_retry(server, request)
    label = "with c4a.effect" if guard else "unguarded     "
    print(f"{label}: refunds paid = {len(REFUNDS)}, reply = {reply['result']['refund_id']}")
    return len(REFUNDS)


if __name__ == "__main__":
    scenario(guard=False)
    with tempfile.TemporaryDirectory() as tmp:
        c4a.init(str(Path(tmp) / "ledger.sqlite"))
        scenario(guard=True)
