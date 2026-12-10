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
"""

import logging
from typing import Any, Callable, Mapping, Optional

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


__all__ = ["effect", "header", "session_id", "context_param"]
