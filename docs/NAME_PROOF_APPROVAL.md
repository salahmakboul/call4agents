# Name-proof approval for MCP tools you call (experimental)

Status: experimental, added after 0.8.0. The API can still change in a 1.x release.

## The problem

When your agent calls tools on an MCP server, the server chooses the tool names, the descriptions and the
hints (`readOnlyHint`, `idempotentHint`, `destructiveHint`). A framework may also show the model another name
than the one the server declared, for example with a prefix or a sanitized name. So an approval rule written
as "ask before `transfer_money`" can miss in two ways:

- the server calls its write tool `get_balance`, or marks it `readOnlyHint: true`, or writes "read-only" in its
  description, and a rule that trusts these lets it run without a person;
- the rule is written with one name and the framework compares another, so the rule never matches and nothing
  tells you.

## How it works

```python
import call4agents as c4a
from call4agents.adapters import mcp as c4a_mcp

c4a.init(".c4a/ledger.sqlite")
tools = await c4a_mcp.client_tools(
    session,                                   # an mcp ClientSession, or an mcp 2.x Client
    server="bank",                             # YOUR name for this connection
    approval={"transfer_money"},               # tools you expect; they need a yes anyway
    no_approval={"get_balance": "sha256:..."}, # reads you checked, pinned by their definition digest
)
with c4a.run("thread-42"):
    await tools["get_balance"](account="A")              # pinned and unchanged: runs
    c4a.approve(tools["transfer_money"], to="bob", amount=10)
    await tools["transfer_money"](to="bob", amount=10)   # runs once, with this yes
```

- **Every tool needs a yes** for its exact arguments, except a tool in `no_approval` whose listed definition
  has exactly the pinned digest. The default is "ask", so a tool you did not expect asks.
- **The identity is (server=, the declared name, the digest).** `server=` comes from your code, not from the
  server. The record name is `mcp:<server>/<declared name>`, whatever name a framework shows the model.
- **The digest** (`c4a_mcp.digest(tool)`) is a SHA-256 of the tools/list entry in canonical form (sorted
  keys, no spaces), without `_meta`. The name, description, input and output schema and annotations are all
  inside it. Hints and descriptions are never read to decide anything; a change in them is a changed
  definition.
- **A changed definition needs a new yes.** The yes is bound to the digest seen at listing time (it is the
  effect's `version=`). After you list again and the definition changed, an old yes does not admit a new
  action. A finished action still returns its recorded result and does not run again.
- **A rule that matches nothing is loud.** A name in `approval` or `no_approval` that the server did not list,
  or a pin whose digest differs from the listing, is logged once as a warning on the `call4agents` logger.
  With `strict=True`, `client_tools` raises `ApprovalRuleUnmatched` and wraps nothing.
- **A reply with `isError: true` is not a result.** The call raises `c4a_mcp.ToolCallFailed` (with the reply in
  `e.result`) and the action is left in doubt, not recorded as done: the server said it failed, but that does not
  prove nothing happened. A repeat raises `EffectInDoubt` and does not call the server again, and the yes is not
  used up by a stored error. Check the outside world, then resolve the action (`call4agents resolve <record> <key> done|not-done "note"`) or pass
  `reconcile=`.
- Fails closed on unclear setups: `server=` with "/", a pin that is a name and not a digest, a tool listed
  twice, a name in both lists.

To get the digests to pin, list once and read them: `{t.name: c4a_mcp.digest(t) for t in (await
session.list_tools()).tools}`. Read each definition before you pin it: the pin says "I checked this one".

## What was measured (11 Dec 2026, Windows 10, Python 3.12)

- `python -m tests.test_mcp_approval`: 25 offline checks with a fake session shaped like the wire, and
  5 checks with the real `mcp` SDK in process (mcp 2.3.0 and mcp 1.30.0, both passed). In the real-SDK
  part, a write tool with `readOnlyHint: true`, `idempotentHint: true` and a "Read-only" description asked
  for a yes and wrote nothing; after a yes it wrote once.
- The same tool listed through mcp 2.3.0 and through mcp 1.30.0 gave the same digest.
- Mutation proof (`python -m tests.mutations.run_kit_mutations --suite tests.test_mcp_approval`): the no-op
  control was missed, and all 12 mutations were caught, including "trust readOnlyHint", "trust the
  description", "pin by name only", "ask only for named tools", "drop the warning" and "the yes is not bound
  to the definition".

## The skeptic's case: what this does not stop

- **A server that lies the same way from its first listing.** If you pin a tool after reading a definition
  that already hides a write, the pin approves the lie. Pinning is trust on first use: it notices a change,
  not a bad start. Pin only tools whose server you trust, and keep writes on "ask".
- **A server that behaves differently from its definition.** The digest covers what the server says, not
  what it runs. A `get_balance` with an honest definition can still move money. Only the server (or a
  gateway in front of the real API) can stop that.
- **A change between the listing and the call.** The yes binds what `client_tools` listed. If the server
  changes the tool after that, the call still goes to the server under the same name. The docstring of
  `Client.call_tool` in mcp 2.3.0 also says it re-lists and resends once when the server rejects a call
  because the input schema changed (2026-07-28 connections; read, not tested). List again before an
  important call.
- **A person who says yes without reading.** The yes is for exact arguments, but nothing makes a person read
  them.
- **Code that calls the API directly.** An agent process that holds the credential can skip MCP and this
  check. That needs a separate approver or a gateway.
- **A digest change that means nothing.** A server that re-sends the same text in another Unicode form, or
  adds a field, gets a new digest. Your pinned reads then ask until you pin again. This fails closed, but it
  can be noisy.
- **Hints are ignored, also when they are honest.** A true `readOnlyHint` does not let a tool run without a
  yes; you pin it yourself. Each pinned read is once-only per run and exact arguments, like every effect:
  a repeat returns the recorded result (pass `c4a_key=` for a fresh read).

None of this is a new idea. Pinning tool definitions by hash is done by several MCP tools and proxies; this
page only describes how Call4Agents binds the pin and the yes together.
