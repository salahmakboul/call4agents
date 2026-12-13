# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""MCP server adapter (the official `mcp` Python SDK).

    from call4agents.adapters import mcp as c4a_mcp

    @server.tool()                                       # the SDK's decorator goes on top
    @c4a_mcp.effect(run=c4a_mcp.header("X-Caller-Id"))   # once per caller, tool and exact arguments
    def create_ticket(title: str, ctx: Context) -> str: ...

Why: an MCP client that loses a response often sends the same tools/call again. With this adapter
the repeat returns the recorded result instead of creating a second ticket, as long as the repeat
comes under the same run id. Which repeats that covers depends on the run id:

- run=<a stable caller identity> (c4a_mcp.header(...), or run=lambda ctx: <user id from your auth>):
  covers a resend on the same session, on a NEW session (the client reconnected) and after a server
  restart with the same record. Two callers with identical arguments are two actions. A call that
  has no identity is refused (no silent shared run).
- the default, the `Mcp-Session-Id` of the streamable-HTTP session: covers a repeat on the SAME
  session only. A client that reconnects, or a restarted server, gets a new session id, so the resend
  is a new action and RUNS AGAIN. The adapter logs a warning (logger "call4agents") once per tool when it falls back to this default.
  run=c4a_mcp.session_id keeps this scope on purpose and silences the warning.

Trade-off: the record is keyed by the identity you choose. A header is client input: if any client can
set X-Caller-Id to any value, one client can send another's exact call and get that caller's recorded
result back (it does not run a second time). Use a header your authenticating proxy sets, or take the
identity from your auth (an access token's subject). A per-caller key also means one caller who sends
the same tool with the same arguments in two different conversations gets one action: make a field
that tells them apart (an order id) part of the arguments, or pass key=.

An active `with c4a.run(...)` wins over all of these. On stdio there is no session id: pass run= or
enter `c4a.run(...)` yourself. The Context parameter is left out of the key.

Client side (experimental): `await c4a_mcp.client_tools(session, server="bank", ...)` wraps the tools of a
server YOU call, with approvals matched by (server=, the tool name as the server declared it, a digest of its
definition). A display name, a renamed name, `readOnlyHint`, `idempotentHint` or the description never skip
the "yes". See client_tools and docs/NAME_PROOF_APPROVAL.md.
"""

import hashlib
import json
import logging
from typing import Any, Callable, Dict, Iterable, Mapping, Optional

from call4agents.adapters._common import context_param, wrap_tool


def _headers(ctx: Any) -> Mapping[str, str]:
    """The request headers of this tool call ({} on stdio or outside a real request)."""
    try:      # outside a real request (an in-process call), even reading ctx.headers raises
        headers = getattr(ctx, "headers", None)        # mcp 2.x
        if headers is None:                             # mcp 1.x: the Starlette request
            headers = getattr(getattr(ctx.request_context, "request", None), "headers", None)
        return dict(headers) if headers else {}
    except Exception:  # noqa: BLE001 - a missing request context means: no headers
        return {}


def _header_value(ctx: Any, name: str) -> Optional[str]:
    want = name.lower()
    for k, v in _headers(ctx).items():
        if str(k).lower() == want and v:
            return str(v)
    return None


def session_id(ctx: Any) -> Optional[str]:
    """run= for a per-session scope: the streamable-HTTP `Mcp-Session-Id` (None on stdio). A resend on
    a new session or after a restart runs again; pass it explicitly to keep that scope without a warning."""
    v = _header_value(ctx, "mcp-session-id")
    return f"mcp:{v}" if v else None


def header(name: str) -> Callable[[Any], Optional[str]]:
    """run= for a stable caller identity carried in a request header, e.g. header("X-Caller-Id"):
    the same caller's resend runs once on any session and after a restart. A call without the header
    has no run id and is refused. The header is client input: trust it only if your proxy sets it."""
    if not name or name.lower() == "mcp-session-id":
        raise ValueError("header(): name a header that identifies the caller (for the session id use run=session_id)")

    def run(ctx: Any) -> Optional[str]:
        v = _header_value(ctx, name)
        return f"mcp-{name.lower()}:{v}" if v else None
    return run


_SESSION_WARNING = ("call4agents MCP adapter: tool {tool!r} keys its record by the Mcp-Session-Id. A client that "
                    "resends this call on a new session (a reconnect, a server restart) runs it again. Pass "
                    "run=c4a_mcp.header('<header your proxy sets>') or run=lambda ctx: <authenticated caller id>; "
                    "run=c4a_mcp.session_id keeps the per-session scope without this warning.")


def effect(fn: Optional[Callable] = None, **options: Any):
    """c4a.effect for an MCP server tool. The Context parameter may be anywhere in the signature.
    run=: the run id from the Context (see the module docstring); default: the Mcp-Session-Id, with a
    one-time warning, because a resend on a new session is then a new action."""
    def wrap(f: Callable) -> Callable:
        run_from = session_id
        if options.get("run") is None:
            warned = []

            def run_from(ctx: Any) -> Optional[str]:
                rid = session_id(ctx)
                if rid and not warned:
                    warned.append(True)
                    # logging, not warnings.warn: a server process often filters warnings out
                    logging.getLogger("call4agents").warning(_SESSION_WARNING.format(tool=getattr(f, "__name__", "?")))
                return rid
        return wrap_tool(f, ("Context",), run_from, "MCP", dict(options))
    return wrap(fn) if fn is not None else wrap


# --- client side (experimental): approvals bound to the tool's real identity ------------------------------------

class ApprovalRuleUnmatched(ValueError):
    """client_tools(strict=True): an approval rule names no tool the server listed, or a no_approval pin no longer
    matches the listed definition. Nothing was wrapped."""


class ToolCallFailed(RuntimeError):
    """client_tools: the server answered the call with isError: true. The server said it failed, but that does not
    prove nothing happened (it may have failed after the change), so the action is left IN DOUBT, not recorded as
    done: the next call raises EffectInDoubt and does not call the server again. e.result is the server's reply as
    plain JSON data. Check the outside world, then `call4agents resolve` the action (or pass reconcile=)."""

    def __init__(self, tool: str, result: Any) -> None:
        super().__init__(f"MCP tool {tool!r} answered isError: true: {json.dumps(result.get('content'))[:500]}")
        self.tool, self.result = tool, result


_WARNED: set = set()        # one warning per (server, rule, problem) in this process


def _plain(obj: Any) -> Any:
    """A tool definition or result as plain JSON data. SDK objects are dumped by their wire (camelCase) names and
    only with the fields the server sent, so the digest follows the wire listing, not the SDK's attribute names."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json", by_alias=True, exclude_unset=True)
    return json.loads(json.dumps(obj))     # a dict from the wire; fails loudly on anything that is not JSON


def digest(tool: Any) -> str:
    """Experimental. "sha256:<hex>" of one tools/list entry (an SDK Tool or the wire dict): every field the server
    sent except _meta/meta, in canonical form (sorted keys, no spaces). Name, description, input and output
    schema and annotations are all inside, so a changed hint or description is a changed definition. Use it to
    pin a tool in client_tools(no_approval={name: digest})."""
    from call4agents.ledger import canonical
    body = {k: v for k, v in _plain(tool).items() if k not in ("_meta", "meta")}
    return "sha256:" + hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()


async def _list_all(session: Any) -> list:
    """Every tool the server lists, following cursors (mcp 2.x Client takes cursor=, ClientSession params=)."""
    tools, page, seen = [], await session.list_tools(), set()
    while True:
        tools.extend(page["tools"] if isinstance(page, dict) else page.tools)
        cursor = (page.get("nextCursor") if isinstance(page, dict)
                  else getattr(page, "next_cursor", None) or getattr(page, "nextCursor", None))
        if not cursor:
            return tools
        if cursor in seen:
            raise ValueError("client_tools: the server repeats a tools/list cursor; the listing never ends")
        seen.add(cursor)
        try:
            page = await session.list_tools(cursor=cursor)
        except TypeError:
            from mcp.types import PaginatedRequestParams
            page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor))


def _problem(server: str, rule: str, why: str, strict: bool, problems: list) -> None:
    text = f"call4agents MCP client: {rule} on server {server!r} {why}"
    problems.append(text)
    if not strict and (server, rule, why) not in _WARNED:
        _WARNED.add((server, rule, why))
        logging.getLogger("call4agents").warning(text)


async def client_tools(session: Any, *, server: str, approval: Iterable[str] = (),
                       no_approval: Optional[Mapping[str, str]] = None, strict: bool = False) -> Dict[str, Callable]:
    """Experimental. List the tools of an MCP server you call and wrap each one as an async c4a effect:
    `tools = await client_tools(session, server="bank", no_approval={"get_balance": "sha256:..."})`, then
    `await tools["transfer_money"](to="bob", amount=10)` inside `with c4a.run(...)`.

    Every tool needs a "yes" (c4a.approve(tools[name], **args)) for its exact arguments, EXCEPT a tool named in
    no_approval whose listed definition has exactly the pinned digest (c4a_mcp.digest). So the server cannot
    skip a yes by its name, a hint (readOnlyHint, idempotentHint, destructiveHint) or its description: none of
    them is read to decide, and each is inside the digest. A new or renamed tool, or a pinned tool whose
    definition changed, needs a yes.

    - session: an mcp ClientSession or mcp 2.x Client (anything with list_tools() and call_tool(name, args)).
    - server=: YOUR name for this connection (the command or URL you configured), not what the server says about
      itself. Required; it cannot contain "/". Each tool's record name is "mcp:<server>/<declared name>": what a
      framework later shows the model (a prefix, a sanitized name) changes nothing.
    - approval=: names that you expect to need a yes. They need one anyway; listing them makes a missing tool
      visible (see strict).
    - The yes is bound to the digest seen at this listing (it is the effect's version=): call client_tools again
      after a change, and the old yes no longer admits a new action. A finished action still returns its result.
    - A rule that matches nothing (a name in approval or no_approval that the server did not list, or a pin whose
      digest differs) is logged once as a warning on the "call4agents" logger; strict=True raises
      ApprovalRuleUnmatched instead and wraps nothing.
    - Each tool is a once-only effect per (run, tool, exact arguments): a repeat returns the recorded result
      (pass c4a_key= for a deliberate second call). The call is never retried; an error leaves it in doubt.
      A reply with isError: true is an error too: it raises ToolCallFailed and leaves the action in doubt
      (the server's failure does not prove nothing happened). The result is the CallToolResult as plain JSON data.

    Not covered: a server that lies the same way from its first listing, or behaves differently from its
    definition; a definition that changes between this listing and the call. See docs/NAME_PROOF_APPROVAL.md."""
    import call4agents as c4a

    if not isinstance(server, str) or not server or "/" in server:
        raise ValueError("client_tools: server= must be a non-empty name without '/', e.g. server=\"bank\"")
    approval = {approval} if isinstance(approval, str) else set(approval)
    pins = dict(no_approval or {})
    for name, pin in pins.items():
        if not isinstance(pin, str) or not pin.startswith("sha256:"):
            raise ValueError(f"client_tools: no_approval[{name!r}] must be a digest \"sha256:...\" "
                             "(c4a_mcp.digest of the tool); a name alone would let a look-alike through")
    both = sorted(approval & set(pins))
    if both:
        raise ValueError(f"client_tools: {both[0]!r} is in both approval= and no_approval=")

    listed: Dict[str, Any] = {}
    for tool in await _list_all(session):
        body = _plain(tool)
        name = body.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"client_tools: server {server!r} listed a tool without a name")
        if name in listed:
            raise ValueError(f"client_tools: server {server!r} lists the tool {name!r} twice; which one would run "
                             "is unclear, so none is wrapped")
        listed[name] = body

    problems: list = []
    shown = ", ".join(sorted(listed)) or "none"
    for name in sorted(approval - set(listed)):
        _problem(server, f"approval rule {name!r}", f"matches no listed tool (listed: {shown}). Use the name the "
                 "server declares; a framework's display name is not it", strict, problems)
    digests = {name: digest(body) for name, body in listed.items()}
    for name, pin in sorted(pins.items()):
        if name not in listed:
            _problem(server, f"no_approval pin {name!r}", f"matches no listed tool (listed: {shown})", strict, problems)
        elif digests[name] != pin:
            _problem(server, f"no_approval pin {name!r}", f"does not match the listed definition ({digests[name]}, "
                     f"pinned {pin}); the tool needs a yes until you pin the new digest", strict, problems)
    if strict and problems:
        raise ApprovalRuleUnmatched("; ".join(problems))

    tools: Dict[str, Callable] = {}
    for name in listed:
        free = pins.get(name) == digests[name]
        tools[name] = c4a.effect(_caller(session, name), name=f"mcp:{server}/{name}", approval=not free,
                                 version=digests[name])
    return tools


def _caller(session: Any, name: str) -> Callable:
    async def call(**arguments: Any) -> Any:
        result = _plain(await session.call_tool(name, arguments))
        if isinstance(result, dict) and result.get("isError") is True:
            raise ToolCallFailed(name, result)      # never recorded as done: the action is left in doubt
        return result
    call.__name__ = call.__qualname__ = "mcp_call"
    return call


__all__ = ["effect", "header", "session_id", "context_param", "client_tools", "digest", "ApprovalRuleUnmatched", "ToolCallFailed"]
