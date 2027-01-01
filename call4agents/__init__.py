# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""Call4Agents v0.1 - once-only side effects and approvals bound to exact arguments,
for any Python agent. Standard library only.

    import call4agents as c4a
    c4a.init()                                  # ledger at ./.c4a/ledger.sqlite

    @c4a.effect(approval=True)                  # once-only + needs a "yes" for THESE arguments
    def send_email(to, body): ...

    with c4a.run("thread-42"):                  # the id your framework resumes with
        send_email(to="bob", body="hi")
"""

import contextlib
import contextvars
import functools
import inspect
import json
import threading
import time
import warnings
from typing import Any, Callable, Dict, Optional, Tuple

from call4agents import codec as _codec
from call4agents import owner as _owner
from call4agents import replay as _replay
from call4agents.ledger import (DEFAULT_YES_TTL, Ledger, LimitReached, OlderCopy, RunIsOrdered, RunStopped,
                                 TicketRefused, Unsettled, canonical, effect_key, intent_key)
from call4agents.rules import RuleRefused, Rules, gate_for
from call4agents.replay import ReplayMismatch, ReplayMissing, diff, recorded  # noqa: F401
from call4agents.proof import prove  # noqa: F401  (module named proof: a 'prove' module would be hidden)

__all__ = ["init", "run", "effect", "approve", "deny", "current_ledger", "idempotency_key", "idempotency_headers", "attempt", "recorded", "diff", "prove",
           "undo", "UndoFailed", "ReplayMismatch", "ReplayMissing", "ApprovalRequired", "EffectInDoubt", "Ledger",
           "pause", "decide", "TicketRefused", "KeyConflict", "UNKNOWN", "Limit", "LimitReached",
           "Rules", "RuleRefused", "OrderRefused", "RunIsOrdered", "stop", "reopen", "RunStopped", "OlderCopy", "trust", "distrust",
           "request", "RequestMissing"]
__version__ = "0.13.0"

_LEDGER: Optional[Ledger] = None
_RUN: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("c4a_run", default=None)
# (run id, ordered flag the caller passed: True or False); None when no enclosing c4a.run of this id passed one
_ORDERED: contextvars.ContextVar[Optional[Tuple[str, bool]]] = contextvars.ContextVar("c4a_ordered", default=None)


def current_run() -> str:
    """The run id set by c4a.run(...). Outside a run this is an error, not a shared default run: a
    thread pool or a callback that lost the context would otherwise mix runs silently."""
    run_id = _RUN.get()
    if run_id is None:
        raise RuntimeError("no current run: call this inside `with c4a.run(<your thread/session id>):` "
                           "(new threads do not inherit it: use contextvars.copy_context().run or enter c4a.run there)")
    return run_id


_REQUEST: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("c4a_request", default=None)


class RequestMissing(RuntimeError):
    """A tool declared with request=True was called without `with c4a.request(<id>):`. Nothing ran."""


@contextlib.contextmanager
def request(request_id: str):
    """Experimental. `with c4a.request("REQ-1"):` - the id of the customer request the agent is working on, given by
    YOUR APP (a ticket, order or message id), never by the model. Tools declared with request=True run once per
    request, also in another run and also when the model changes its words. Two customers' equal requests have two
    ids, so both run. Like c4a.run, new threads do not inherit it."""
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("request_id must be a non-empty string that your app gives to this request")
    token = _REQUEST.set(request_id)
    try:
        yield
    finally:
        _REQUEST.reset(token)


class _Unknown:
    """What a reconcile function returns when the outside world cannot tell yet (a search that lags
    behind writes, a transaction still pending). Nothing is recorded, nothing runs, and the call stays
    in doubt: the next try asks reconcile again. Returning None would mean "it did not happen" and run
    the action once more, so None must only be returned when the provider can really confirm it."""
    _instance: Optional["_Unknown"] = None

    def __new__(cls) -> "_Unknown":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "c4a.UNKNOWN"

    def __bool__(self) -> bool:
        raise TypeError("c4a.UNKNOWN has no truth value: compare with `is c4a.UNKNOWN`")


UNKNOWN = _Unknown()


class Limit:
    """A limit shared by every process that uses the same record (experimental).

        refunds = c4a.Limit("refunds", 500, cost=lambda amount, **_: amount, per=86400)
        @c4a.effect(limit=refunds)
        def refund(order, amount): ...

    Each action admitted under `name` holds its cost (default 1, so `maximum` counts actions) from the moment its
    intent is written. The check and the hold are one transaction with the intent, so workers racing for the last
    unit cannot both get it. The cost is given back only when the kit proves the action did not happen (an error in
    retry_on, or reconcile= saying so). An action in doubt keeps holding it. per=SECONDS counts only holds made in
    that window. Every process must use the same name, maximum and per: each checks its own.
    """

    def __init__(self, name: str, maximum: float, cost: Optional[Callable[..., float]] = None,
                 per: Optional[float] = None) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("a Limit needs a name")
        if isinstance(maximum, bool) or not isinstance(maximum, (int, float)) or maximum < 0:
            raise ValueError("a Limit's maximum must be a number, 0 or more")
        if per is not None and (isinstance(per, bool) or not isinstance(per, (int, float)) or per <= 0):
            raise ValueError("per= must be a number of seconds above 0")
        self.name, self.maximum, self.cost, self.per = name, float(maximum), cost, per

    def spec(self, call_args: Dict[str, Any]) -> Tuple[str, float, float, Optional[float]]:
        cost = 1 if self.cost is None else self.cost(**call_args)
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0 or cost != cost:
            raise ValueError(f"limit {self.name!r}: cost must be a number, 0 or more, not {cost!r}")
        return self.name, self.maximum, float(cost), self.per


class ApprovalRequired(Exception):
    """The effect needs a "yes" for exactly these arguments, and none matches."""

    def __init__(self, tool: str, args: Dict[str, Any], why: str = "") -> None:
        super().__init__(f"{tool} needs approval for exactly {canonical(args)}" + (f" ({why})" if why else ""))
        self.tool, self.call_args = tool, args      # not self.args: that is Exception's own message tuple


class EffectInDoubt(Exception):
    """The intent was recorded but no result: the process died DURING the effect.
    We cannot know if it happened, so we refuse to repeat it (no silent duplicate)."""

    def __init__(self, tool: str, args: Dict[str, Any], why: str = "crash during the effect") -> None:
        super().__init__(f"{tool}{canonical(args)} may already have run ({why}); "
                         "pass reconcile= to check the outside world, or resolve it by hand")
        self.tool, self.call_args = tool, args


class OrderRefused(EffectInDoubt):
    """Ordered runs (0.8): a NEW action was refused because an EARLIER action of the run has no final outcome.
    Nothing ran and nothing was recorded for the refused action. Like every EffectInDoubt, e.tool and e.call_args
    name the action that may have happened: the EARLIER one, the one to resolve. e.refused_tool and
    e.refused_args name the action that was refused; e.earlier_key is the earlier action's key (for resolve)."""

    def __init__(self, tool: str, args: Dict[str, Any], why: str, refused_tool: str,
                 refused_args: Dict[str, Any], earlier_key: str) -> None:
        super().__init__(tool, args, why)
        self.refused_tool, self.refused_args, self.earlier_key = refused_tool, refused_args, earlier_key


class KeyConflict(ValueError):
    """A named action (c4a_key= or key=) was called again with arguments that mean something else.
    Nothing ran: an explicit key names ONE action, like an idempotency key at a payment API."""

    def __init__(self, tool: str, name: str, recorded: Any, new: Dict[str, Any]) -> None:
        super().__init__(f"{tool}: the key {name!r} already names the call {canonical(recorded)}, not "
                         f"{canonical(new)}. Nothing ran. Use a new key for a different action.")
        self.tool, self.key, self.recorded, self.call_args = tool, name, recorded, new


def _number(v: Any) -> Any:
    """A number's value, from an int, a float, or the text a Decimal is recorded as; None if not a number."""
    import decimal
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return decimal.Decimal(str(v))
    if isinstance(v, str):
        try:
            d = decimal.Decimal(v.strip())
        except decimal.InvalidOperation:
            return None
        return d if d.is_finite() else None
    return None


def _same_args(a: Any, b: Any) -> bool:
    """Same meaning: equal, with numbers compared by value (10, 10.0 and Decimal("10.00") are the same amount),
    which is the case c4a_key exists for: a model that rewrites 10 as 10.00 on a retry."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_args(a[x], b[x]) for x in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_args(x, y) for x, y in zip(a, b))
    na, nb = _number(a), _number(b)
    if na is not None and nb is not None and (not isinstance(a, str) or not isinstance(b, str)):
        return na == nb
    return a == b


def init(path: str = ".c4a/ledger.sqlite", secret: Optional[bytes] = None,
         replay_from: Optional[str] = None, old_secrets: Optional[list] = None,
         allow_network_drive: bool = False, witness: Optional[str] = None) -> Ledger:
    """Open (or create) the run record and the approval secret. Call it once, before any action.

    path: a SQLite file (default .c4a/ledger.sqlite; the secret goes next to it in .c4a/secret).
    secret: the approval secret as bytes; pass it when several processes or machines share one record.
    replay_from: a recorded run record. Model calls and effects then come from it (offline).
    old_secrets: secrets you rotated away from; approvals they signed still count (C4A_OLD_SECRETS works too).
    witness (experimental): a small file OUTSIDE the record's folder that remembers the last row. If an older copy of
    the record is put back, init() raises OlderCopy instead of running finished actions again. SQLite records only.
    path "postgresql://...": one run record shared by several machines (needs call4agents[postgres] and the
    same secret on every machine)."""
    global _LEDGER
    if str(path).startswith(("postgresql://", "postgres://")):
        if witness is not None:
            raise ValueError("witness= works with a SQLite run record only")
        from call4agents.stores.postgres import PostgresLedger
        _LEDGER = PostgresLedger(path, secret, old_secrets=old_secrets)
    else:
        _LEDGER = Ledger(path, secret, old_secrets=old_secrets, allow_network_drive=allow_network_drive,
                         witness=witness)
    _replay.set_source(replay_from)
    return _LEDGER


def current_ledger() -> Ledger:
    """The record opened by c4a.init(). RuntimeError if init() was not called."""
    # Not named ledger(): that name would hide the call4agents.ledger module.
    if _LEDGER is None:
        raise RuntimeError("call c4a.init() first")
    return _LEDGER


@contextlib.contextmanager
def run(run_id: str, *, ordered: Optional[bool] = None):
    """`with c4a.run("thread-42"):` - every action and approval inside belongs to this run. Use the id your
    framework resumes with (a thread, conversation or session id), so a resumed run finds its record.
    New threads do not inherit it: enter c4a.run there, or use contextvars.copy_context().run.

    ordered=True: a NEW action of this run is refused (OrderRefused, an EffectInDoubt naming the earlier action as
    e.tool and the refused one as e.refused_tool; nothing runs, nothing is recorded) while another action of the run has no final outcome: running, in doubt, or a late result nobody
    checked. Final: done, every attempt proved not to have happened, or resolved by a person. The earlier action's
    own retry is not refused, so reconcile= or `call4agents resolve` unblocks it. The check is in the same
    transaction as the new action's intent (OrderRefused, a kind of EffectInDoubt).
    The flag is stored in the record: the first action an ordered=True caller tries (admitted or refused) marks
    the run as ordered, in the same transaction, and from then on EVERY action of the run is ordered, also from a
    caller (process, worker, adapter) that left the flag out. ordered=False on a run the record marks as ordered
    raises RunIsOrdered (nothing runs, nothing is recorded): an ordered run cannot be made unordered. Leaving the
    flag out (None) follows the record. A nested `with c4a.run(same id)` keeps the outer flag."""
    outer = _ORDERED.get()
    if outer is not None and outer[0] == run_id:
        # Re-entering the same run (an adapter does) keeps the outer flag; another run inside starts without it.
        if outer[1] and ordered is False:
            raise RunIsOrdered(run_id, None)
        ordered = outer[1] if ordered is None else ordered
    token, flag = _RUN.set(run_id), _ORDERED.set(None if ordered is None else (run_id, bool(ordered)))
    try:
        yield
    finally:
        _ORDERED.reset(flag)
        _RUN.reset(token)


def _ttl(ttl: Any) -> Optional[float]:
    import math
    if ttl is None:
        return None
    if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not math.isfinite(ttl) or ttl <= 0:
        raise ValueError("ttl= must be a number of seconds above 0")
    return float(ttl)


def approve(tool: Any, *, ttl: Optional[float] = DEFAULT_YES_TTL, by: str = "", **args: Any) -> str:
    """Record a "yes" for this tool with exactly these arguments (in the current run).

    by="alice": who said yes, as your login system names them. Recorded with the yes (and shown by `call4agents
    story`), NOT signed: it is what the host says, not a proof. `by` and `ttl` are therefore not tool arguments here.
    A stopped run (c4a.stop) refuses a new yes: RunStopped, nothing recorded.

    ttl=SECONDS (default 24 hours since 0.9; ttl=None for a yes that never expires): after that long the yes no longer admits a NEW action (ApprovalRequired, nothing runs). ttl limits
    when the yes is SPENT, not when the action happens: an action it already admitted keeps it, so it can still run
    or resume after the expiry (a resume returns the recorded result, stays in doubt, or reconciles, as without ttl),
    and the expiry never makes it run twice. The expiry time is signed with the yes and read in the transaction that
    spends it, by the admitting process's clock (live while now <= expiry). A tool declared with @c4a.effect(version=...) gets a yes for that version only.

    Clocks: the expiry is THIS process's time.time() + ttl; the process that spends the yes compares it with ITS
    time.time() (with PostgreSQL too: the database clock is not used). If the two machines' clocks differ by S
    seconds, the yes lives S seconds longer or shorter; a clock set back makes an expired yes live again. No safety
    promise depends on the clock (a yes is still spent once, nothing runs twice). Keep clocks synchronized to well
    within ttl (docs/GUARANTEES.md, G2a)."""
    name, args = _tool_and_args(tool, args)
    return current_ledger().record_approval(current_run(), name, args, ttl=_ttl(ttl),
                                            version=getattr(tool, "c4a_version", None), by=_by(by))


def deny(tool: Any, *, by: str = "", **args: Any) -> str:
    """Record a "no" for this tool with exactly these arguments: earlier "yes" answers no longer count.
    Always allowed, also in a stopped run. by=: who said no (recorded, not signed), as for approve()."""
    name, args = _tool_and_args(tool, args)
    return current_ledger().record_denial(current_run(), name, args, by=_by(by))


def _list_row(kind: str, values: str, value: str, as_kind: str, by: str) -> int:
    from call4agents.rules import list_key, same_value
    if not isinstance(values, str) or not values:
        raise ValueError("give the name of the list")
    same = same_value(as_kind, value)
    return current_ledger().change_list(kind, list_key(values, as_kind, same), {
        "list": values, "kind": as_kind, "value": same, "by": _by(by)})


def trust(values: str, value: str, *, kind: str = "exact", by: str = "") -> int:
    """Experimental. A PERSON puts a value (a bank account, an email address) on a list that an ask_new rule reads:
    calls with it no longer need a "yes" because of that rule. Refused inside c4a.run(): a tool the agent calls must not
    be able to add the value it is about to use. kind: as in the rule ("exact", "iban" or "email"). See call4agents/rules.py."""
    if _RUN.get() is not None:
        raise RuntimeError("c4a.trust() is for a person, outside any run: inside c4a.run() the agent could add a value itself")
    return _list_row("value_trusted", values, value, kind, by)


def distrust(values: str, value: str, *, kind: str = "exact", by: str = "") -> int:
    """Experimental. Take a value off a list: the next call with it needs a "yes" again. Allowed everywhere."""
    return _list_row("value_removed", values, value, kind, by)


def _by(by: Any) -> str:
    if not isinstance(by, str):
        raise TypeError("by= must be a string: the name your login system gives the person")
    return by


def stop(run_id: Optional[str] = None, *, by: str = "", reason: str = "") -> Dict[str, Any]:
    """The person pressed Stop: from now on nothing NEW starts in this run (default: the current run).

    In one transaction it records the stop and closes every open ticket of the run. Until c4a.reopen(run_id):
    a new action raises RunStopped (nothing runs, nothing is recorded), and so do c4a.approve() and c4a.pause();
    c4a.decide() on a ticket of the run raises TicketRefused ("the run was stopped"). Every yes given before the
    stop stays void, also after a reopen, so a late answer from an old dialog never runs the call.
    Not stopped: an action already running (the kit cannot interrupt your code); a finished action, which still
    returns its recorded result; an action in doubt, which can still be resolved; c4a.deny(), always allowed.
    Returns {"seq": the stop row, "tickets_closed": [ticket ids]}. Calling it again records another stop."""
    rid = current_run() if run_id is None else run_id
    return current_ledger().stop_run(rid, by=_by(by), reason=str(reason))


def reopen(run_id: Optional[str] = None, *, by: str = "") -> Optional[int]:
    """Let a stopped run go on (default: the current run), for hosts whose run id outlives one task (a chat
    session). New actions, yeses and tickets count again; every yes and ticket from before the stop stays void.
    Returns the reopen row, or None if the run was not stopped (nothing recorded)."""
    rid = current_run() if run_id is None else run_id
    return current_ledger().reopen_run(rid, by=_by(by))


def pause(tool: Any, *, ttl: float = 86400.0, **args: Any) -> str:
    """Experimental. Record that the current run waits for a person to decide on exactly this call, and
    return a ticket to show them with the call. Only c4a.decide(ticket, ...) turns it into a "yes" or "no",
    and only for these arguments: the ticket holds none, so nothing the client sends back can change them."""
    name, args = _tool_and_args(tool, args)
    version = getattr(tool, "c4a_version", None)
    return current_ledger().issue_ticket(current_run(), name, args, ttl,
                                         **({} if version is None else {"version": version}))


def decide(ticket: str, decision: str, *, by: str = "") -> Dict[str, Any]:
    """Experimental. "approve" or "deny" the call a ticket was issued for, recording who decided.
    Refused (TicketRefused) if this record did not issue the ticket, or it was changed, expired or already
    decided. Returns the run, tool and arguments that were decided."""
    return current_ledger().decide_ticket(ticket, decision, by=by)


def _bound_args(fn: Callable, args: tuple, kwargs: dict, exclude: tuple = ()) -> Dict[str, Any]:
    """The call's arguments by name, defaults filled in. `self`/`cls` and the `exclude` names are left
    out: an object's address or a framework context changes per call, so it cannot be part of a key."""
    bound = inspect.signature(fn).bind(*args, **kwargs)
    bound.apply_defaults()
    out = dict(bound.arguments)
    first = next(iter(inspect.signature(fn).parameters), None)
    if first in ("self", "cls"):
        out.pop(first, None)
    for name_ in exclude:
        out.pop(name_, None)
    return out


def _tool_name(f: Callable) -> str:
    """Module + qualified name: `email.send` and `slack.send` are two different tools."""
    return f"{getattr(f, '__module__', '?')}.{getattr(f, '__qualname__', getattr(f, '__name__', repr(f)))}"


def _tool_and_args(tool: Any, args: Dict[str, Any]):
    if isinstance(tool, str):
        return tool, args
    name = getattr(tool, "c4a_name", None) or _tool_name(tool)
    fn = getattr(tool, "c4a_fn", None)
    if fn is not None:          # bind like the call will: defaults filled in, so approve(pay, amount=10, to=x)
        bound = inspect.signature(fn).bind_partial(**args)   # matches pay(10, x) with currency="EUR" by default
        bound.apply_defaults()
        skip = ("self", "cls") + tuple(getattr(tool, "c4a_exclude", ()))
        args = {k: v for k, v in bound.arguments.items() if k not in skip}
    return name, args


_EFFECT_KEY: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("c4a_effect_key", default=None)
_EFFECT_ATTEMPT: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar("c4a_effect_attempt", default=None)


def idempotency_key() -> str:
    """Inside an @effect: the stable key of this effect - the same on every retry, resume or
    re-run of the same (run, tool, arguments). Send it to the outside API."""
    k = _EFFECT_KEY.get()
    if k is None:
        raise RuntimeError("idempotency_key() is only available inside a function decorated with @c4a.effect")
    return k


def attempt() -> int:
    """Inside an @effect: the number of THIS attempt of the effect (1, 2, ...). It only grows: a new attempt is
    admitted only after the earlier one was closed (given up or resent), and it is never reused. Send it to a
    receiver that keeps the highest number it accepted for the idempotency key and refuses anything not higher:
    a fencing epoch. Then an owner that stalled past its lease and wakes up after a newer attempt ran is refused
    BY THE RECEIVER, which is the only place that can stop its payment (docs/GUARANTEES.md G1).
    The fence alone still accepts attempt N+1 after attempt N already paid. For a payment, the receiver also keeps
    the key's result and returns it instead of charging again (unique key + status), and it does both checks and
    the write in one transaction (SQLite BEGIN IMMEDIATE; Postgres INSERT ... ON CONFLICT DO UPDATE ... WHERE the
    stored epoch is lower). Tests L4 (fence) and L4k (key) in tests/test_lease_pause.py show each on its own."""
    a = _EFFECT_ATTEMPT.get()
    if a is None:
        raise RuntimeError("attempt() is only available inside a function decorated with @c4a.effect")
    return a


def idempotency_headers(header: str = "Idempotency-Key") -> Dict[str, str]:
    """{header: key} for HTTP APIs (Stripe/Adyen: Idempotency-Key; PayPal: PayPal-Request-Id)."""
    return {header: idempotency_key()}


def effect(fn: Optional[Callable] = None, *, approval: bool = False, name: Optional[str] = None,
           reconcile: Optional[Callable[..., Any]] = None, key: Optional[Callable[..., str]] = None,
           wait: float = 2.0, idempotent_for: Optional[float] = None, retry_on: tuple = (),
           exclude: tuple = (), undo: Optional[Callable[..., Any]] = None, retries: int = 0,
           backoff: float = 0.5, limit: Optional["Limit"] = None, rules: Any = None, lease: float = 600.0,
           version: Optional[str] = None, request: bool = False, same: Optional[tuple] = None,
           unchanged: Optional[Callable[..., Any]] = None, settles: Optional[float] = None):
    """Mark a function that changes the outside world.

    - Once-only per (run, tool, exact arguments): a repeat returns the recorded result.
    - Crash between intent and result: EffectInDoubt, unless reconcile(**args) returns the
      result (the effect happened) or None (it did not; then it runs once). Experimental: it can
      return c4a.UNKNOWN when the outside world cannot tell yet; the call then stays in doubt
      (EffectInDoubt, nothing recorded, nothing run) and the next try asks reconcile again.
    - reconcile= and idempotent_for= are used only when the attempt's owner is provably not running it
      any more (Fix 17): a dead process on this host, or this process with the call no longer in progress.
      An owner on another machine, or a live process on this host, counts as running for `lease` seconds
      (default 600) after the attempt started; until then the call raises EffectInDoubt instead of asking
      the provider, because a call still running gets a truthful "not done yet". Set lease= to the longest
      time one attempt of this action can take PLUS the largest clock skew between the machines that share
      the record: the reader's wall clock is compared with the time the owner wrote, so an owner whose clock
      is S seconds behind the reader's loses S seconds of its lease (docs/GUARANTEES.md G1).
    - approval=True: runs only if c4a.approve(...) recorded a "yes" for these exact arguments.
      One "yes" covers ONE action: a retry or resume of the same action reuses it, a deliberate
      second action (new c4a_key) needs a new "yes". c4a.deny(...) cancels earlier "yes" answers,
      also for an action that is in doubt. A "no" after a used "yes" closes that action: a later
      "yes" for the same call does not reopen it (to do it anyway, start a new action with a new
      c4a_key and its own "yes"). Callers racing with a single "yes": one runs, the others get
      ApprovalRequired (nothing runs twice).
    - Explicit key: pass c4a_key="..." at call time, or key=lambda **args: ... here.
      A deliberate second identical action uses a new key. Default: same run + tool + arguments.
      Known limit (0.13.0, fix planned for a later release): the default key uses the exact values, so 1, 1.0
      and "1" are three different calls and the body runs for each. A caller key (c4a_key= or
      key=) compares numbers by value. Give one if callers may send a number in another form.
    - Callers racing on the same effect: exactly one runs it; the others wait up to `wait`
      seconds for its result, then raise EffectInDoubt.
    - idempotent_for=SECONDS: the function passes c4a.idempotency_key() to an outside API
      that removes duplicate requests with the same key, for that long (Stripe v1: 24 h). An
      in-doubt effect is then retried with the SAME key instead of raising (each later call
      within that time may resend it; the API, not luck, prevents the double charge). After that
      time the key may be forgotten by the API, so the effect stays in doubt (a late retry could
      charge twice).
    - The function raises: the action may or may not have happened (a timeout after the charge
      raises too), so the next call raises EffectInDoubt at once, naming the error. retry_on=
      (SomeError, ...) lists errors that prove nothing happened: after those, the next call runs
      the action again.
    - retries=N (experimental): after an error, try again up to N times in the same call, waiting
      backoff * 2**n seconds (at most 30), but ONLY when the record decides the next try: the error
      is in retry_on (nothing happened), or idempotent_for is set (the resend uses the same key), or
      reconcile= is set (the provider is asked first). Any other error is raised at once, never
      retried blind; a try that comes out in doubt stops the retries with EffectInDoubt. Each try is
      recorded with its error.
    - The tool name is module + qualified name; for methods, `self` is not part of the key (pass
      c4a_key= to tell two objects apart). Arguments without a stable text form raise TypeError.
    - exclude=("ctx",): parameters left out of the key (a framework's context object, which changes
      on every call). The framework adapters set this for you.
    - undo=fn: how to reverse this action. fn gets the same arguments (and `result=` if it accepts
      it). c4a.undo() runs the undo of each finished action in a run, newest first, each once only.
    - limit=c4a.Limit(...) (experimental): a limit shared by every process on the record.
    - rules=c4a.Rules.load(path) or rules=policy (experimental): checked against the bound arguments before a new
      attempt is admitted; RuleRefused when a rule says no (nothing runs), approval needed when it says "ask".
      See call4agents/rules.py.
    - version="2": a "yes" is bound to this tool version (signed with it). A yes for another version, or for no
      version, does not admit it; one given with c4a.approve(this_tool, ...) does. The version is not part of the
      action's key: a finished action returns its recorded result under any version, and an action admitted under
      another version's yes and still in doubt is not continued by this one (ApprovalRequired; resolve it by hand).
      Without version= nothing changes, and 0.7 approvals keep working.
    - request=True (experimental): the action is named by the id in `with c4a.request(id):` (plus the key, if you give
      one: an order line, say), not by the run and the model's arguments. Without an active request: RequestMissing,
      nothing runs. The run id is not part of the name, so ids must be unique in this record.
    - same=("order_id", "amount") (experimental; needs request=True, key= or c4a_key=): the arguments that must stay
      the same for a repeat. Another value there is a KeyConflict; the others (a free-text reason) may change.
      Approvals are not loosened: a new attempt still needs a yes for its exact arguments.
    - unchanged=fn (experimental): fn(**args) returns what the outside world looks like for this action (the order's
      refunded total). It is recorded before the first attempt and read again before any later one; if it differs,
      someone may have acted by hand: EffectInDoubt, nothing runs. After a person resolves the action as not done,
      the next attempt runs. A small gap stays between this check and the action: only the provider can close it.
    - settles=SECONDS (experimental; needs reconcile=): how long a request can still arrive after the call failed. For
      that long, None from reconcile counts as "cannot tell yet": EffectInDoubt, nothing runs. It counts from the
      attempt's error, or from its start if it left none (a crash), so set it to the longest attempt PLUS the longest
      delay PLUS the clock skew between machines. A request that arrives even later is still paid twice; only a key
      that the provider checks closes that (c4a.idempotency_key()).
    """
    def wrap(f: Callable) -> Callable:
        if inspect.isgeneratorfunction(f) or inspect.isasyncgenfunction(f):
            raise TypeError(f"@c4a.effect cannot wrap the generator {f.__qualname__}: its work would run after the "
                            "result is recorded. Do the side effect in a normal function and stream around it.")
        if name is None and getattr(f, "__name__", "") == "<lambda>":
            raise TypeError("@c4a.effect on a lambda needs name=...: two lambdas in one place would share one key")
        tool = name or _tool_name(f)
        if type(approval) is not bool:      # None or "" would switch the check off without a word (K46)
            raise TypeError(f"{tool}: approval= must be True or False, not {approval!r}")
        if type(request) is not bool:
            raise TypeError(f"{tool}: request= must be True or False, not {request!r}")
        if same is not None:
            names = [p for p in inspect.signature(f).parameters if p not in exclude and p not in ("self", "cls")]
            if isinstance(same, str) or not same or [n for n in same if n not in names]:
                raise ValueError(f"{tool}: same= must be a tuple of its argument names {names}, not {same!r}")
        if version is not None and (not isinstance(version, str) or not version):
            raise ValueError("version= must be a non-empty string, such as \"2\"")
        bound_version = {} if version is None else {"version": version}   # unchanged calls when no version is set
        gate, per_run = gate_for(rules, tool) if rules is not None else (None, None)
        if isinstance(lease, bool) or not isinstance(lease, (int, float)) or not lease > 0:
            raise ValueError("lease= must be a number of seconds above 0")
        if settles is not None:
            if isinstance(settles, bool) or not isinstance(settles, (int, float)) or not settles > 0:
                raise ValueError("settles= must be a number of seconds above 0")
            if reconcile is None:
                raise ValueError(f"{tool}: settles= needs reconcile=: it says how long its None is not yet a proof")
        if not isinstance(retries, int) or isinstance(retries, bool) or retries < 0:
            raise ValueError("retries must be a whole number, 0 or more")
        if retries and not (retry_on or idempotent_for is not None or reconcile is not None):
            raise ValueError(f"{tool}: retries= needs retry_on=, idempotent_for= or reconcile=. Without one of "
                             "them nothing tells a safe retry from a second action, so nothing would be retried")
        if undo is not None:
            if tool.endswith(".undo"):
                raise TypeError("an undo action cannot have its own undo")
            if inspect.iscoroutinefunction(undo):
                raise TypeError("undo= must be a normal (not async) function: c4a.undo() calls it directly")
            _UNDO[tool] = effect(undo, name=tool + ".undo")

        def per_run_name(run_id: str) -> str:
            return f"c4a.rules/{tool}/per_run/{run_id}"

        def held_names(run_id: str) -> list:
            return ([limit.name] if limit is not None else []) + ([per_run_name(run_id)] if per_run is not None else [])

        def base_key(run_id: str, call_args: Dict[str, Any], explicit: Optional[str]) -> str:
            if explicit is None and key is not None:
                explicit = str(key(**call_args))
            if request:
                rid = _REQUEST.get()
                if rid is None:
                    raise RequestMissing(f"{tool} runs once per request: call it inside `with c4a.request(<the id your "
                                         "app gave this request>):`. Nothing ran.")
                return effect_key("", tool, {"__c4a_request__": rid, "__c4a_key__": explicit})
            if same is not None and explicit is None:
                raise ValueError(f"{tool}: same= needs request=True, key= or c4a_key=. Nothing ran.")
            if explicit is not None:
                return effect_key(run_id, tool, {"__c4a_key__": explicit})
            return effect_key(run_id, tool, call_args)

        def refuse_conflict(lg: Any, run_id: str, call_args: Dict[str, Any], explicit: Optional[str]) -> None:
            # A named action (c4a_key= or key=) reused with arguments that mean something else is a
            # conflict, not a cache hit: the caller must not get another call's result (K21, issue #1).
            if (explicit is None and key is None and not request) or _replay.SOURCE is not None:
                return
            first = lg.latest("tool_intent", intent_key(base_key(run_id, call_args, explicit), 1))
            if first is None:
                return
            was, now = first["payload"]["args"], json.loads(canonical(call_args))
            if same is not None:
                was, now = {n: was.get(n) for n in same}, {n: now.get(n) for n in same}
            if not _same_args(was, now):
                named = explicit if explicit is not None else str(key(**call_args)) if key is not None else _REQUEST.get()
                raise KeyConflict(tool, named, first["payload"]["args"], call_args)

        def check(call_args: Dict[str, Any], explicit: Optional[str]) -> Dict[str, Any]:
            lg, run_id = current_ledger(), current_run()
            refuse_conflict(lg, run_id, call_args, explicit)
            plan = decide_run(lg, run_id, call_args, explicit)
            if "replay" in plan:                # a caller that lost the race to another call of this key (K22)
                refuse_conflict(lg, run_id, call_args, explicit)
            return plan

        def decide_run(lg: Any, run_id: str, call_args: Dict[str, Any], explicit: Optional[str]) -> Dict[str, Any]:
            k = base_key(run_id, call_args, explicit)
            if approval and _replay.SOURCE is not None:
                if not lg.approved(run_id, tool, call_args, version):
                    raise ApprovalRequired(tool, call_args)
            if _replay.SOURCE is not None:          # replay: never touch the outside world
                done = _replay.SOURCE.done(k)
                if done is None:
                    raise ReplayMissing(f"{tool}{canonical(call_args)} has no recorded result")
                if lg.latest("tool_done", k) is None:      # keep the replayed run comparable with diff()
                    lg.claim(run_id, intent_key(k, 1), {"tool": tool, "args": call_args, "replayed": True})
                    lg.append(run_id, "tool_done", k, {"result": done["result"], "replayed": True})
                return {"replay": _codec.decode(done["result"])}

            spec = limit.spec(call_args) if limit is not None else None

            # The flag this caller passed (True / False); none passed: the record decides (its run_ordered mark).
            flag = _ORDERED.get()
            order = {"ordered": flag[1]} if flag is not None and flag[0] == run_id else {}

            def claim(attempt: int, payload: Any) -> bool:
                try:
                    return claim_any(attempt, payload)
                except Unsettled as earlier:    # ordered run: an earlier action has no final outcome yet
                    raise OrderRefused(str(earlier.tool), earlier.call_args or {},
                                       f"an earlier action of the ordered run {run_id!r}, {earlier.key[:12]}, has no "
                                       f"final outcome yet; nothing ran for {tool}{canonical(call_args)}. Resolve "
                                       "the earlier action, then try again", tool, call_args, earlier.key) from None

            def needs_yes(new: str = "") -> ApprovalRequired:
                refuse_conflict(lg, run_id, call_args, explicit)
                spent = lg.latest("effect_approved", k)
                if (spent is not None and lg.latest("tool_done", k) is None and spent["payload"]["approval"]
                        not in lg.matching_approvals(run_id, tool, call_args, version)
                        and spent["seq"] > lg.last_denial(run_id, tool, call_args)):
                    # Started under a yes for another version (K31h): a new yes does not continue it (risk 5, 0.8).
                    return ApprovalRequired(tool, call_args, f"it was started under a yes for another version than "
                                            f"{version!r} and has no result; a new yes does not continue it. If it "
                                            f"happened: call4agents resolve {k[:12]} done. If it did not, only code "
                                            "of the version it started under can retry it; or start it as a new "
                                            "action (another run id or c4a_key=)")
                gone = lg.expired_approvals(run_id, tool, call_args, version)
                return ApprovalRequired(tool, call_args, "; ".join(x for x in (
                    new, "the yes for it expired; approve it again" if gone else "") if x))

            def claim_any(attempt: int, payload: Any) -> bool:
                if gate is not None:
                    return claim_ruled(attempt, payload)
                if not approval:
                    if spec is not None:
                        return lg.claim_limited(run_id, k, intent_key(k, attempt), payload, spec, **order)
                    return lg.claim(run_id, intent_key(k, attempt), payload, **order)
                extra = {} if spec is None else {"limit": spec}   # unchanged call when no limit is set
                owned = lg.claim_approved(run_id, tool, call_args, k, intent_key(k, attempt), payload, **extra,
                                          **bound_version, **order)
                if owned is None:
                    raise needs_yes()
                return owned

            def claim_ruled(attempt: int, payload: Any) -> bool:
                # The rules are read here, for a NEW attempt only: a finished action was replayed above.
                try:
                    decision = gate.decide(tool, call_args)
                    known = gate.must_know(tool, call_args)
                except RuleRefused as refused:
                    lg.append(run_id, "rule_refused", k, {"tool": tool, "args": call_args, "rule": refused.rule,
                                                          "why": refused.why, **gate.stamp()})
                    raise
                payload = dict(payload, rules=dict(gate.stamp(), decision=decision))
                held = [spec] if spec is not None else []
                if per_run is not None:
                    held.append((per_run_name(run_id), per_run, 1.0, None))
                new: list = []
                try:
                    if known and not approval and decision != "ask":
                        admitted = lg.claim_known(run_id, k, intent_key(k, attempt), payload, [key for key, _ in known],
                                                  held, **order)
                        if admitted is not None:
                            return admitted
                        payload["rules"]["decision"] = decision = "ask"       # a value nobody added: a yes is needed
                        missing = lg.unknown_values([key for key, _ in known])
                        new = [say for key, say in known if key in missing]
                    if approval or decision == "ask":
                        admitted = lg.claim_approved(run_id, tool, call_args, k, intent_key(k, attempt), payload,
                                                     limit=held or None, **bound_version, **order)
                        if admitted is None:    # no live yes for exactly this call
                            raise needs_yes("; ".join(new))
                        return admitted
                    if held:
                        return lg.claim_limited(run_id, k, intent_key(k, attempt), payload, held, **order)
                    return lg.claim(run_id, intent_key(k, attempt), payload, **order)
                except LimitReached as over:
                    if over.name != per_run_name(run_id):
                        raise
                    why = f"{per_run} call(s) of {tool} already in this run"
                    lg.append(run_id, "rule_refused", k, {"tool": tool, "args": call_args, "rule": "per_run",
                                                          "why": why, **gate.stamp()})
                    raise RuleRefused(tool, call_args, "per_run", why) from None

            def owned(attempt: int, payload: Any) -> bool:
                """Claim with the attempt marked as running in this process BEFORE its intent is written (Fix 19:
                marked only after check() returned, another thread of this process could find the intent "not
                running", reconcile it and pay; then this call paid too). A lost claim takes its mark back; a won
                one keeps it until the wrapper has recorded the result or the error."""
                running = intent_key(k, attempt)
                _owner.started(running)
                try:
                    won = claim(attempt, payload)
                except BaseException:
                    _owner.finished(running)
                    raise
                if not won:
                    _owner.finished(running)
                return won

            def changed(attempt: int) -> Any:
                """The state for this attempt's record; EffectInDoubt if it differs from the attempt before it."""
                state = json.loads(canonical(unchanged(**call_args)))
                before = (lg.latest("tool_intent", intent_key(k, attempt - 1)) or {}).get("payload") or {}
                closed = [e["payload"] for e in lg.entries_for_key(k, "tool_abandoned")
                          if e["payload"].get("attempt") == attempt - 1]
                checked = any(c.get("resolved_by") == "operator" for c in closed)     # a person looked: go on
                if "state" in before and before["state"] != state and not checked:
                    raise EffectInDoubt(tool, call_args, "the outside state changed since the first try (someone may "
                                                         "have done it by hand); a person must check")
                return {"state": state}

            def may_still_arrive(attempt: int) -> bool:
                """Is it too early to believe "not found"? A clock that went back also counts as too early."""
                last = lg.latest("tool_error", k)
                if last is None or last["payload"].get("attempt") != attempt:
                    last = lg.latest("tool_intent", intent_key(k, attempt))
                return settles is not None and last is not None and time.time() - last["t"] < settles

            for _ in range(2):
                done = lg.latest("tool_done", k)
                if done is not None:
                    return {"replay": _codec.decode(done["payload"]["result"])}
                attempt = lg.next_attempt(k)
                seen = {}
                if unchanged is not None and lg.latest("tool_intent", intent_key(k, attempt)) is None:
                    seen = changed(attempt)
                if owned(attempt, {"tool": tool, "args": call_args, "owner": _owner.me(), **seen}):
                    return {"key": k, "run_id": run_id, "attempt": attempt}
                err = lg.latest("tool_error", k)
                failed = err is not None and err["payload"].get("attempt") == attempt
                why = f"it raised {err['payload'].get('error')}" if failed else "crash during the effect"
                deadline = time.monotonic() + (0 if failed else wait)   # someone else may hold it: wait
                while time.monotonic() < deadline:
                    done = lg.latest("tool_done", k)
                    if done is not None:
                        return {"replay": _codec.decode(done["payload"]["result"])}
                    time.sleep(0.02)
                if not failed and (idempotent_for is not None or reconcile is not None):
                    # Fix 17: an intent with no result may be a crash OR a call still running. Asking the
                    # provider now gets a truthful "not done yet", and running again would pay twice.
                    busy = _owner.may_still_run(intent_key(k, attempt), lg.latest("tool_intent", intent_key(k, attempt)),
                                                lease)
                    if busy is not None:
                        raise EffectInDoubt(tool, call_args, busy)
                if idempotent_for is not None and reconcile is None:
                    first = lg.first_intent_time(k)
                    if first is not None and time.time() - first <= idempotent_for:
                        # The outside API still remembers this key: resending with the SAME key cannot
                        # create a second effect. Close this attempt once, then claim the next one.
                        seen = changed(attempt + 1) if unchanged is not None else {}
                        if not lg.give_up(run_id, k, attempt, "tool_retry_same_key"):
                            continue                # another caller closed it first and owns the resend
                        if owned(attempt + 1, {"tool": tool, "args": call_args, "same_key_retry": True,
                                               "owner": _owner.me(), **seen}):
                            return {"key": k, "run_id": run_id, "attempt": attempt + 1}
                    raise EffectInDoubt(tool, call_args, why)
                if reconcile is None:
                    raise EffectInDoubt(tool, call_args, why)
                early = may_still_arrive(attempt)       # before asking: a slow lookup answers for the past
                found = reconcile(**call_args)
                if found is UNKNOWN:      # the outside world cannot tell yet: never a reason to run again
                    raise EffectInDoubt(tool, call_args, "reconcile could not tell yet")
                if found is not None:
                    lg.append(run_id, "tool_done", k, {"result": _codec.encode(found), "reconciled": True})
                    return {"replay": found}
                if early:
                    raise EffectInDoubt(tool, call_args, f"not found, but it can still arrive (settles={settles:g} s)")
                if unchanged is not None:
                    changed(attempt + 1)        # before closing it, so that a person can still resolve this attempt
                # It did not happen: close this attempt and give its holds back, ONCE. Whoever closes it is
                # not special: the next loop claims attempt + 1, and the unique intent lets one caller win.
                lg.give_up(run_id, k, attempt, release=tuple(held_names(run_id)))
            raise EffectInDoubt(tool, call_args)

        def record_result(plan: Dict[str, Any], result: Any) -> None:
            """Store the result. If this attempt was given up while it ran (a person resolved it as
            "not done", or reconcile said so) and a newer attempt exists, the effect may have happened
            twice: say so loudly, record it, never hide it."""
            lg = current_ledger()
            try:
                encoded = _codec.encode(result)
            except TypeError:
                lg.append(plan["run_id"], "tool_error", plan["key"], {"attempt": plan["attempt"],
                                                                      "error": "result could not be recorded"})
                raise
            lg.append(plan["run_id"], "tool_done", plan["key"], {"result": encoded, "attempt": plan["attempt"]})
            given_up = [e for e in lg.entries_for_key(plan["key"], "tool_abandoned") if e["payload"].get("attempt") == plan["attempt"]]
            if given_up:
                lg.append(plan["run_id"], "late_result", plan["key"], {"attempt": plan["attempt"]})
                warnings.warn(f"{tool}: attempt {plan['attempt']} returned AFTER it was given up; "
                              "the action may have happened twice - check `call4agents doubt`", stacklevel=3)

        def failed(plan: Dict[str, Any], exc: BaseException) -> None:
            lg = current_ledger()
            if retry_on and isinstance(exc, retry_on):      # the caller says: this error means "did not happen"
                lg.append(plan["run_id"], "tool_abandoned", plan["key"], {"attempt": plan["attempt"], "error": repr(exc)[:200]})
                for held in held_names(plan["run_id"]):       # proved not to have happened: give the cost back
                    lg.release_limit(plan["run_id"], plan["key"], held)
            else:
                lg.append(plan["run_id"], "tool_error", plan["key"], {"attempt": plan["attempt"], "error": repr(exc)[:200]})

        def retry_after(n: int, exc: BaseException) -> Optional[float]:
            """Seconds to wait before try n+2, or None: raise now. Only errors whose next try the record
            decides (retry_on, same-key resend, or a reconcile check) are retried; never a cancel or exit."""
            if n >= retries or not isinstance(exc, Exception):
                return None
            if not ((retry_on and isinstance(exc, retry_on)) or idempotent_for is not None or reconcile is not None):
                return None
            return min(30.0, backoff * (2 ** n))

        def never_ran(plan: Dict[str, Any]) -> None:
            """An admitted attempt whose function was never called (its async caller was cancelled during the
            admission): close it as not happened, as after a retry_on error (tool_abandoned, limit holds given
            back), then take its running mark back. The yes its claim spent stays with this action: the retry runs
            under it and it admits nothing else (as after retry_on). Reported by @jabrailkhalil (0.8 review)."""
            if "replay" in plan:
                return
            try:
                current_ledger().give_up(plan["run_id"], plan["key"], plan["attempt"],
                                         payload={"error": "cancelled while it was being admitted; the function "
                                                           "never ran"},
                                         release=tuple(held_names(plan["run_id"])))
            finally:
                _owner.finished(intent_key(plan["key"], plan["attempt"]))

        if inspect.iscoroutinefunction(f):
            @functools.wraps(f)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                import asyncio
                explicit = kwargs.pop("c4a_key", None)
                call_args = _bound_args(f, args, kwargs, exclude)
                n = 0
                while True:
                    # A cancel while the worker thread admits does not stop the thread: it may still win the claim.
                    # Whoever sees the other side gone closes a won attempt as never run: the thread if the caller
                    # was cancelled first, the caller if the thread had already handed its plan over.
                    handover: Dict[str, Any] = {"cancelled": False}
                    lock = threading.Lock()

                    def admit() -> Dict[str, Any]:
                        plan = check(call_args, explicit)
                        with lock:
                            if not handover["cancelled"]:
                                handover["plan"] = plan
                                return plan
                        never_ran(plan)
                        return plan

                    # in a worker thread: waiting for another caller must not block the event loop
                    try:
                        plan = await asyncio.to_thread(contextvars.copy_context().run, admit)
                    except asyncio.CancelledError:
                        with lock:
                            handover["cancelled"] = True
                            handed = handover.get("plan")
                        if handed is not None:
                            never_ran(handed)
                        raise
                    if "replay" in plan:
                        return plan["replay"]
                    token = _EFFECT_KEY.set(plan["key"])
                    token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])
                    running = intent_key(plan["key"], plan["attempt"])   # marked running by its claim (Fix 19)
                    try:
                        result = await f(*args, **kwargs)
                    except BaseException as exc:
                        failed(plan, exc)
                        delay = retry_after(n, exc)
                        if delay is None:
                            raise
                    else:
                        record_result(plan, result)
                        return result
                    finally:
                        _owner.finished(running)
                        _EFFECT_KEY.reset(token)
                        _EFFECT_ATTEMPT.reset(token_attempt)
                    await asyncio.sleep(delay)
                    n += 1
            async_wrapper.c4a_name, async_wrapper.c4a_fn, async_wrapper.c4a_exclude = tool, f, tuple(exclude)
            async_wrapper.c4a_version = version
            return async_wrapper

        @functools.wraps(f)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            explicit = kwargs.pop("c4a_key", None)
            call_args = _bound_args(f, args, kwargs, exclude)
            n = 0
            while True:
                plan = check(call_args, explicit)
                if "replay" in plan:
                    return plan["replay"]
                token = _EFFECT_KEY.set(plan["key"])
                token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])
                running = intent_key(plan["key"], plan["attempt"])     # marked running by its claim (Fix 19)
                try:
                    result = f(*args, **kwargs)
                except BaseException as exc:
                    failed(plan, exc)
                    delay = retry_after(n, exc)
                    if delay is None:
                        raise
                else:
                    record_result(plan, result)
                    return result
                finally:
                    _owner.finished(running)
                    _EFFECT_KEY.reset(token)
                    _EFFECT_ATTEMPT.reset(token_attempt)
                time.sleep(delay)
                n += 1
        wrapper.c4a_name, wrapper.c4a_fn, wrapper.c4a_exclude = tool, f, tuple(exclude)
        wrapper.c4a_version = version
        return wrapper

    return wrap(fn) if fn is not None else wrap


_UNDO: Dict[str, Callable] = {}      # tool name -> its undo, itself a once-only effect named "<tool>.undo"


class UndoFailed(Exception):
    """An undo raised. Undos already done stay done; this one is in doubt (it may have run), and
    the older actions were NOT undone. Resolve it (`call4agents doubt` / `resolve`), then call undo again."""

    def __init__(self, tool: str, error: BaseException, undone: list) -> None:
        super().__init__(f"undo of {tool} failed ({error!r}); {len(undone)} newer action(s) were undone before it, "
                         "older ones were not touched")
        self.tool, self.error, self.undone = tool, error, undone


def undo(run_id: Optional[str] = None) -> Dict[str, list]:
    """Reverse the finished actions of a run, newest first, with the undo= each one registered.

    Each undo is itself a once-only action (keyed by the action it reverses), so calling undo() again
    after a crash continues where it stopped and never reverses the same action twice. Actions with no
    undo= are listed in "no_undo", not silently skipped. The tools' modules must be imported (their
    decorators register the undo functions). Returns {"undone": [...], "no_undo": [...]}, newest first."""
    lg = current_ledger()
    rid = run_id or current_run()
    rows = lg.entries(rid)
    intents: Dict[str, Dict[str, Any]] = {}
    for e in rows:
        if e["kind"] == "tool_intent":
            intents.setdefault(e["key"].rsplit("#", 1)[0], e["payload"] or {})
    finished, seen = [], set()
    for e in rows:
        if e["kind"] == "tool_done" and e["key"] in intents and e["key"] not in seen:
            seen.add(e["key"])
            finished.append(e)
    out: Dict[str, list] = {"undone": [], "no_undo": []}
    for e in reversed(finished):                   # newest first, like a stack
        tool = intents[e["key"]].get("tool", "")
        if tool.endswith(".undo"):
            continue
        fn = _UNDO.get(tool)
        if fn is None:
            out["no_undo"].append(tool)
            continue
        args = dict(intents[e["key"]].get("args") or {})
        params = inspect.signature(fn.c4a_fn).parameters
        if "result" in params:
            args["result"] = _codec.decode(e["payload"]["result"])
        try:
            with run(rid):
                fn(c4a_key=e["key"], **args)
        except BaseException as exc:
            raise UndoFailed(tool, exc, out["undone"]) from exc
        out["undone"].append(tool)
    return out
