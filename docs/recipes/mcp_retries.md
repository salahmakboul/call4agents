# Recipe: an MCP client retries a write tool

Several MCP clients and agent frameworks resend `tools/call` after a timeout or a 5xx from a proxy. The server may
already have run the tool, so a write tool such as a refund runs twice. Public reports: openai-agents-python issue
6366, crewAI issue 8932, and the retry after a server error in vercel/ai.

Wrap the write tool in `c4a.effect` and open a run with an id that is the same on every retry of one request. The
repeat then returns the recorded result and the tool body does not run again.

## See it, offline

`python -m call4agents.examples.mcp_retries` (in a checkout with `pip install -e .`; the file ships with the next
release, not with 0.8.0) runs a fake MCP server (no network, no API keys). The first reply is
lost, so the client sends the same request again:

```text
unguarded     : refunds paid = 2, reply = re_2
with c4a.effect: refunds paid = 1, reply = re_1
```

The fix is these lines inside the server:

```python
refund = c4a.effect(name="refund")(bank_refund)

def handle(request):                                 # one `tools/call` request
    args = request["params"]["arguments"]
    with c4a.run(f"mcp-request-{request['id']}"):    # the same id on every retry of this request
        return refund(**args)
```

`python -m tests.test_mcp_retries` checks both numbers in CI.

## What this does not cover

- **The run id must be the same on every retry.** The script above uses the JSON-RPC request id. A client that
  makes up a new id for each retry looks like two requests: with ids 7 and 8 and the same arguments, the fake bank
  paid 2 refunds. Then use an id that comes from the business action instead (for example the order), or pass an
  explicit `c4a_key`. See [IDEMPOTENCY.md](../IDEMPOTENCY.md).
- **A crash between the refund and the saved result** is a different case. Use `idempotent_for=` or `reconcile=`
  from [RECIPES.md](../RECIPES.md).
- **Only a fake server was run.** No real framework client (OpenAI Agents SDK, CrewAI, Vercel AI) was run against
  this script, so how often each retries, and with which id, is not measured here.
- **Approval** (`approval=True`) is a separate decision from retries; see the README.
