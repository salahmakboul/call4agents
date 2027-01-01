# API reference

This page is generated from the code by `python docs/make_api.py`. Do not edit it by hand; CI fails if
it is out of date. Import the package as `import call4agents as c4a`.

## Stable

Covered by the 1.0 promise (see PLAN_1_0.md).

### `init`

```python
init(path: str = '.c4a/ledger.sqlite', secret: Optional[bytes] = None, replay_from: Optional[str] = None, old_secrets: Optional[list] = None, allow_network_drive: bool = False, witness: Optional[str] = None) -> call4agents.ledger.Ledger
```

Open (or create) the run record and the approval secret. Call it once, before any action.

path: a SQLite file (default .c4a/ledger.sqlite; the secret goes next to it in .c4a/secret).
secret: the approval secret as bytes; pass it when several processes or machines share one record.
replay_from: a recorded run record. Model calls and effects then come from it (offline).
old_secrets: secrets you rotated away from; approvals they signed still count (C4A_OLD_SECRETS works too).
witness (experimental): a small file OUTSIDE the record's folder that remembers the last row. If an older copy of
the record is put back, init() raises OlderCopy instead of running finished actions again. SQLite records only.
path "postgresql://...": one run record shared by several machines (needs call4agents[postgres] and the
same secret on every machine).

### `run`

```python
run(run_id: str, *, ordered: Optional[bool] = None)
```

`with c4a.run("thread-42"):` - every action and approval inside belongs to this run. Use the id your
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
flag out (None) follows the record. A nested `with c4a.run(same id)` keeps the outer flag.

### `effect`

```python
effect(fn: Optional[Callable] = None, *, approval: bool = False, name: Optional[str] = None, reconcile: Optional[Callable[..., Any]] = None, key: Optional[Callable[..., str]] = None, wait: float = 2.0, idempotent_for: Optional[float] = None, retry_on: tuple = (), exclude: tuple = (), undo: Optional[Callable[..., Any]] = None, retries: int = 0, backoff: float = 0.5, limit: Optional[ForwardRef('Limit')] = None, rules: Any = None, lease: float = 600.0, version: Optional[str] = None, request: bool = False, same: Optional[tuple] = None, unchanged: Optional[Callable[..., Any]] = None, settles: Optional[float] = None)
```

Mark a function that changes the outside world.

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

### `approve`

```python
approve(tool: Any, *, ttl: Optional[float] = 86400.0, by: str = '', **args: Any) -> str
```

Record a "yes" for this tool with exactly these arguments (in the current run).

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
within ttl (docs/GUARANTEES.md, G2a).

### `deny`

```python
deny(tool: Any, *, by: str = '', **args: Any) -> str
```

Record a "no" for this tool with exactly these arguments: earlier "yes" answers no longer count.
Always allowed, also in a stopped run. by=: who said no (recorded, not signed), as for approve().

### `current_ledger`

```python
current_ledger() -> call4agents.ledger.Ledger
```

The record opened by c4a.init(). RuntimeError if init() was not called.

### `idempotency_key`

```python
idempotency_key() -> str
```

Inside an @effect: the stable key of this effect - the same on every retry, resume or
re-run of the same (run, tool, arguments). Send it to the outside API.

### `idempotency_headers`

```python
idempotency_headers(header: str = 'Idempotency-Key') -> Dict[str, str]
```

{header: key} for HTTP APIs (Stripe/Adyen: Idempotency-Key; PayPal: PayPal-Request-Id).

### `ApprovalRequired`

```python
class ApprovalRequired(tool: str, args: Dict[str, Any], why: str = '') -> None
```

The effect needs a "yes" for exactly these arguments, and none matches.

### `EffectInDoubt`

```python
class EffectInDoubt(tool: str, args: Dict[str, Any], why: str = 'crash during the effect') -> None
```

The intent was recorded but no result: the process died DURING the effect.
We cannot know if it happened, so we refuse to repeat it (no silent duplicate).

### `KeyConflict`

```python
class KeyConflict(tool: str, name: str, recorded: Any, new: Dict[str, Any]) -> None
```

A named action (c4a_key= or key=) was called again with arguments that mean something else.
Nothing ran: an explicit key names ONE action, like an idempotency key at a payment API.

### `UNKNOWN`

```
UNKNOWN = c4a.UNKNOWN
```

What a reconcile function returns when the outside world cannot tell yet (a search that lags
behind writes, a transaction still pending). Nothing is recorded, nothing runs, and the call stays
in doubt: the next try asks reconcile again. Returning None would mean "it did not happen" and run
the action once more, so None must only be returned when the provider can really confirm it.

## Experimental

Works and is tested; the exact form may still change in a 1.x release.

### `attempt`

```python
attempt() -> int
```

Inside an @effect: the number of THIS attempt of the effect (1, 2, ...). It only grows: a new attempt is
admitted only after the earlier one was closed (given up or resent), and it is never reused. Send it to a
receiver that keeps the highest number it accepted for the idempotency key and refuses anything not higher:
a fencing epoch. Then an owner that stalled past its lease and wakes up after a newer attempt ran is refused
BY THE RECEIVER, which is the only place that can stop its payment (docs/GUARANTEES.md G1).
The fence alone still accepts attempt N+1 after attempt N already paid. For a payment, the receiver also keeps
the key's result and returns it instead of charging again (unique key + status), and it does both checks and
the write in one transaction (SQLite BEGIN IMMEDIATE; Postgres INSERT ... ON CONFLICT DO UPDATE ... WHERE the
stored epoch is lower). Tests L4 (fence) and L4k (key) in tests/test_lease_pause.py show each on its own.

### `pause`

```python
pause(tool: Any, *, ttl: float = 86400.0, **args: Any) -> str
```

Experimental. Record that the current run waits for a person to decide on exactly this call, and
return a ticket to show them with the call. Only c4a.decide(ticket, ...) turns it into a "yes" or "no",
and only for these arguments: the ticket holds none, so nothing the client sends back can change them.

### `decide`

```python
decide(ticket: str, decision: str, *, by: str = '') -> Dict[str, Any]
```

Experimental. "approve" or "deny" the call a ticket was issued for, recording who decided.
Refused (TicketRefused) if this record did not issue the ticket, or it was changed, expired or already
decided. Returns the run, tool and arguments that were decided.

### `TicketRefused`

```python
class TicketRefused
```

A decision came with a ticket this record did not issue, or one that was edited, expired or already used.

### `Limit`

```python
class Limit(name: str, maximum: float, cost: Optional[Callable[..., float]] = None, per: Optional[float] = None) -> None
```

A limit shared by every process that uses the same record (experimental).

    refunds = c4a.Limit("refunds", 500, cost=lambda amount, **_: amount, per=86400)
    @c4a.effect(limit=refunds)
    def refund(order, amount): ...

Each action admitted under `name` holds its cost (default 1, so `maximum` counts actions) from the moment its
intent is written. The check and the hold are one transaction with the intent, so workers racing for the last
unit cannot both get it. The cost is given back only when the kit proves the action did not happen (an error in
retry_on, or reconcile= saying so). An action in doubt keeps holding it. per=SECONDS counts only holds made in
that window. Every process must use the same name, maximum and per: each checks its own.

### `LimitReached`

```python
class LimitReached(name: str, used: float, cost: float, maximum: float) -> None
```

A shared limit would be exceeded. Nothing ran and nothing was recorded (an approval stays unspent).

### `Rules`

```python
class Rules(tools: 'Dict[str, Any]', source: 'str' = 'inline') -> 'None'
```

Per-tool rules from a file or a dict. See the module docstring.

### `RuleRefused`

```python
class RuleRefused(tool: 'str', args: 'Dict[str, Any]', rule: 'str', why: 'str') -> 'None'
```

A rule refused this call. Nothing ran and no intent was recorded.

### `OrderRefused`

```python
class OrderRefused(tool: str, args: Dict[str, Any], why: str, refused_tool: str, refused_args: Dict[str, Any], earlier_key: str) -> None
```

Ordered runs (0.8): a NEW action was refused because an EARLIER action of the run has no final outcome.
Nothing ran and nothing was recorded for the refused action. Like every EffectInDoubt, e.tool and e.call_args
name the action that may have happened: the EARLIER one, the one to resolve. e.refused_tool and
e.refused_args name the action that was refused; e.earlier_key is the earlier action's key (for resolve).

### `RunIsOrdered`

```python
class RunIsOrdered(run_id: str, seq: Optional[int]) -> None
```

Ordered runs (0.8): a caller passed ordered=False for a run that the record says is ordered (an earlier
caller opened it with ordered=True). Nothing ran and nothing was recorded: an ordered run cannot be made
unordered. Remove ordered=False (leaving the flag out follows the record).

### `stop`

```python
stop(run_id: Optional[str] = None, *, by: str = '', reason: str = '') -> Dict[str, Any]
```

The person pressed Stop: from now on nothing NEW starts in this run (default: the current run).

In one transaction it records the stop and closes every open ticket of the run. Until c4a.reopen(run_id):
a new action raises RunStopped (nothing runs, nothing is recorded), and so do c4a.approve() and c4a.pause();
c4a.decide() on a ticket of the run raises TicketRefused ("the run was stopped"). Every yes given before the
stop stays void, also after a reopen, so a late answer from an old dialog never runs the call.
Not stopped: an action already running (the kit cannot interrupt your code); a finished action, which still
returns its recorded result; an action in doubt, which can still be resolved; c4a.deny(), always allowed.
Returns {"seq": the stop row, "tickets_closed": [ticket ids]}. Calling it again records another stop.

### `reopen`

```python
reopen(run_id: Optional[str] = None, *, by: str = '') -> Optional[int]
```

Let a stopped run go on (default: the current run), for hosts whose run id outlives one task (a chat
session). New actions, yeses and tickets count again; every yes and ticket from before the stop stays void.
Returns the reopen row, or None if the run was not stopped (nothing recorded).

### `RunStopped`

```python
class RunStopped(run_id: str, what: str, stop: Dict[str, Any]) -> None
```

The run was stopped (c4a.stop) and not reopened: nothing new may start in it. Nothing ran and nothing was
recorded. A finished action still returns its recorded result; an action in doubt can still be resolved.
To go on in the same run, c4a.reopen(run_id); every "yes" given before the stop stays void.

### `OlderCopy`

```python
class OlderCopy
```

The run record is behind its witness file: an older copy was put back (a backup, a snapshot) or it was deleted.
Nothing ran. Put the newest copy back, or check what happened since and then delete the witness file.

### `trust`

```python
trust(values: str, value: str, *, kind: str = 'exact', by: str = '') -> int
```

Experimental. A PERSON puts a value (a bank account, an email address) on a list that an ask_new rule reads:
calls with it no longer need a "yes" because of that rule. Refused inside c4a.run(): a tool the agent calls must not
be able to add the value it is about to use. kind: as in the rule ("exact", "iban" or "email"). See call4agents/rules.py.

### `distrust`

```python
distrust(values: str, value: str, *, kind: str = 'exact', by: str = '') -> int
```

Experimental. Take a value off a list: the next call with it needs a "yes" again. Allowed everywhere.

### `request`

```python
request(request_id: str)
```

Experimental. `with c4a.request("REQ-1"):` - the id of the customer request the agent is working on, given by
YOUR APP (a ticket, order or message id), never by the model. Tools declared with request=True run once per
request, also in another run and also when the model changes its words. Two customers' equal requests have two
ids, so both run. Like c4a.run, new threads do not inherit it.

### `RequestMissing`

```python
class RequestMissing
```

A tool declared with request=True was called without `with c4a.request(<id>):`. Nothing ran.

## Testing and inspection tools

Useful around the once-only promise; not part of it.

### `recorded`

```python
recorded(fn: Optional[Callable] = None, *, name: Optional[str] = None, encode: Optional[Callable] = None, decode: Optional[Callable] = None)
```

Record a model call's arguments and result; in replay mode return the recording instead.
Results keep their type (call4agents.codec); a type it cannot keep raises NotRecordable at
record time unless you pass encode= (value -> JSON) and decode= (JSON -> value).

### `diff`

```python
diff(path_a: str, path_b: str, run_id: Optional[str] = None) -> Dict[str, Any]
```

(no docstring)

### `prove`

```python
prove(check: str, mutations: List[Dict[str, str]], cwd: str = '.') -> Dict[str, Any]
```

(no docstring)

### `undo`

```python
undo(run_id: Optional[str] = None) -> Dict[str, list]
```

Reverse the finished actions of a run, newest first, with the undo= each one registered.

Each undo is itself a once-only action (keyed by the action it reverses), so calling undo() again
after a crash continues where it stopped and never reverses the same action twice. Actions with no
undo= are listed in "no_undo", not silently skipped. The tools' modules must be imported (their
decorators register the undo functions). Returns {"undone": [...], "no_undo": [...]}, newest first.

### `UndoFailed`

```python
class UndoFailed(tool: str, error: BaseException, undone: list) -> None
```

An undo raised. Undos already done stay done; this one is in doubt (it may have run), and
the older actions were NOT undone. Resolve it (`call4agents doubt` / `resolve`), then call undo again.

### `ReplayMismatch`

```python
class ReplayMismatch
```

(no docstring)

### `ReplayMissing`

```python
class ReplayMissing
```

(no docstring)

### `Ledger`

```python
class Ledger(path: str = '.c4a/ledger.sqlite', secret: Optional[bytes] = None, old_secrets: Optional[List[bytes]] = None, allow_network_drive: bool = False, witness: Optional[str] = None) -> None
```

(no docstring)

## Framework adapters

Each adapter leaves the framework's context object out of the key and finds the run id for you.

### `call4agents.adapters.langgraph`

LangGraph / LangChain adapter.

The run id is LangGraph's thread id, so a resumed thread finds its own effects and approvals.

    from call4agents.adapters import langgraph as c4a_lg

    @c4a_lg.effect(approval=True)       # inside any node or tool
    def pay(amount: int, to: str): ...

    # when the human says yes to the interrupt, bind the yes to the arguments they SAW:
    c4a_lg.approve(pay, config, amount=10, to="alice")
    graph.invoke(Command(resume=...), config)

#### `langgraph.thread_id`

```python
thread_id(config: Optional[Dict[str, Any]]=None)
```

(no docstring)

#### `langgraph.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect, with the run id taken from the current LangGraph thread.

#### `langgraph.approve`

```python
approve(tool: Any, config: Dict[str, Any], **args: Any)
```

Record the human's yes for exactly these arguments, in this thread.

#### `langgraph.deny`

```python
deny(tool: Any, config: Dict[str, Any], **args: Any)
```

Record the human's no for exactly these arguments, in this thread (cancels an earlier yes).

#### `langgraph.pause`

```python
pause(tool: Any, config: Optional[Dict[str, Any]]=None, *, ttl: float=86400.0, **args: Any)
```

Experimental. An approval ticket for exactly this call, in this thread. Put it in the interrupt
payload; the person's answer goes to c4a.decide(ticket, "approve" | "deny") before you resume. When the
node runs again on resume, the same undecided ticket comes back, so one decision answers it.

    def ask(state, config):
        ticket = c4a_lg.pause(pay, config, **state["call"])
        interrupt({"call": state["call"], "ticket": ticket})

### `call4agents.adapters.pydantic_ai`

Pydantic AI adapter.

    from call4agents.adapters import pydantic_ai as c4a_pai

    @agent.tool                      # Pydantic AI's decorator goes on top
    @c4a_pai.effect                  # once per conversation, tool and exact arguments
    def send_email(ctx: RunContext[Deps], to: str, body: str) -> str: ...

The run id is the run's `conversation_id`, which Pydantic AI keeps when you resume with the saved
message history (or pass conversation_id= yourself). `ctx` is left out of the key. An active
`with c4a.run(...)` wins over the conversation id.

#### `pydantic_ai.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for a Pydantic AI tool (with or without a RunContext first parameter).

#### `pydantic_ai.tickets`

```python
tickets(result: Any, tools: Any, *, ttl: float=86400.0)
```

Experimental. For a run that ended with DeferredToolRequests: one approval ticket per waiting call,
{tool_call_id: ticket}. Show each ticket with its call; send the person's decisions to results().
`tools`: the agent's tools wrapped with c4a_pai.effect(approval=True).

#### `pydantic_ai.results`

```python
results(decisions: Dict[str, str], *, by: str='')
```

Experimental. {ticket: "approve" | "deny"} -> DeferredToolResults for the next run. The tool call ids
come from THIS record, not from the client, and each ticket is decided once (c4a.decide).

### `call4agents.adapters.openai_agents`

OpenAI Agents SDK adapter.

    from call4agents.adapters import openai_agents as c4a_oa

    @function_tool                   # the SDK's decorator goes on top
    @c4a_oa.effect                   # once per run id, tool and exact arguments
    def send_email(ctx: RunContextWrapper[MyContext], to: str, body: str) -> str: ...

    with c4a.run(session_id):        # e.g. your SQLiteSession's id
        await Runner.run(agent, "...", session=session)

The run id comes from an active `with c4a.run(...)`. Without one, it is read from the run's context
object: a string, or a dict / object with `c4a_run_id`, `conversation_id`, `session_id` or
`thread_id`. The ctx parameter is left out of the key.

#### `openai_agents.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for an OpenAI Agents SDK function tool (with or without a context first parameter).

#### `openai_agents.tickets`

```python
tickets(result: Any, tools: Any, *, run_id: Optional[str]=None, ttl: float=86400.0)
```

Experimental. For a run that stopped on approvals (`result.interruptions`): one approval ticket per
waiting call, {call_id: ticket}. Show each ticket with its call; give the person's answers to apply().
`tools`: the agent's tools wrapped with c4a_oa.effect(approval=True). The run id is `run_id`, an active
`with c4a.run(...)`, or the run's context (as for effect).

#### `openai_agents.apply`

```python
apply(state: Any, decisions: Dict[str, str], *, by: str='')
```

Experimental. {ticket: "approve" | "deny"} -> state.approve / state.reject for exactly the waiting call
each ticket was issued for (the call id comes from THIS record). Returns the state for Runner.run(agent, state).

### `call4agents.adapters.mcp`

MCP server adapter (the official `mcp` Python SDK).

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

#### `mcp.session_id`

```python
session_id(ctx: Any)
```

run= for a per-session scope: the streamable-HTTP `Mcp-Session-Id` (None on stdio). A resend on
a new session or after a restart runs again; pass it explicitly to keep that scope without a warning.

#### `mcp.header`

```python
header(name: str)
```

run= for a stable caller identity carried in a request header, e.g. header("X-Caller-Id"):
the same caller's resend runs once on any session and after a restart. A call without the header
has no run id and is refused. The header is client input: trust it only if your proxy sets it.

#### `mcp.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for an MCP server tool. The Context parameter may be anywhere in the signature.
run=: the run id from the Context (see the module docstring); default: the Mcp-Session-Id, with a
one-time warning, because a resend on a new session is then a new action.

#### `mcp.digest`

```python
digest(tool: Any)
```

Experimental. "sha256:<hex>" of one tools/list entry (an SDK Tool or the wire dict): every field the server
sent except _meta/meta, in canonical form (sorted keys, no spaces). Name, description, input and output
schema and annotations are all inside, so a changed hint or description is a changed definition. Use it to
pin a tool in client_tools(no_approval={name: digest}).

#### `mcp.client_tools`

```python
client_tools(session: Any, *, server: str, approval: Iterable[str]=(), no_approval: Optional[Mapping[str, str]]=None, strict: bool=False)
```

Experimental. List the tools of an MCP server you call and wrap each one as an async c4a effect:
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
definition; a definition that changes between this listing and the call. See docs/NAME_PROOF_APPROVAL.md.

### `call4agents.adapters.pytest_plugin`

pytest plugin (experimental): `call4agents crashtest` inside your test suite.

    def test_refund_survives_a_crash(c4a_crashtest):
        c4a_crashtest("agents/refund_agent.py", watch=["refund"], test_accounts=True)

The fixture runs the script once cleanly, then kills it before and after each action and each save, restarts it,
and fails the test if an action ran twice or a call ran that the clean run never made. It returns the report.

Every action really runs, many times. The fixture refuses to start until you pass test_accounts=True, which says
the script talks only to fakes, sandboxes or test accounts. Installed with call4agents; pytest loads it by itself.

#### `pytest_plugin.c4a_crashtest`

```python
c4a_crashtest()
```

(no docstring)

### `call4agents.adapters.crewai`

CrewAI adapter.

    from crewai.tools import tool
    from call4agents.adapters import crewai as c4a_crew

    @tool("send_email")              # CrewAI's decorator goes on top
    @c4a_crew.effect                 # once per crew run, tool and exact arguments
    def send_email(to: str, body: str) -> str:
        "Send an email."

The run id is the crew's `id`. CrewAI keeps it when it retries a failed task (the agent's
max_retry_limit) and when you resume with Crew.from_checkpoint(...) or kickoff(from_checkpoint=...).
A new Crew(...) gets a new id, and CrewAI does not let you set it: to make a fresh start of the same
job find its effects, wrap kickoff in `with c4a.run("<your job id>"):` or pass run=lambda _: "<id>".
An active `with c4a.run(...)` wins over the crew id. CrewAI gives a function tool no context object,
so every parameter is part of the key. On a BaseTool subclass, put it on `_run` (`self` is left out).

#### `crewai.run_id`

```python
run_id(crew: Any)
```

The run id the adapter uses for this crew (to approve a call before kickoff).

#### `crewai.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for a CrewAI tool function (or a BaseTool's _run method).

#### `crewai.approve`

```python
approve(tool: Any, crew: Any, **args: Any)
```

Record the person's yes for exactly these arguments, in this crew's run. `tool` may be the
CrewAI Tool (from @tool), a BaseTool, or the wrapped function.

#### `crewai.deny`

```python
deny(tool: Any, crew: Any, **args: Any)
```

Record the person's no for exactly these arguments, in this crew's run.

### `call4agents.adapters.llamaindex`

LlamaIndex adapter (llama-index-core agents and workflows).

    from llama_index.core.tools import FunctionTool
    from llama_index.core.workflow import Context
    from call4agents.adapters import llamaindex as c4a_li

    @c4a_li.effect                   # once per run id, tool and exact arguments
    async def send_email(ctx: Context, to: str, body: str) -> str: ...

    tool = FunctionTool.from_defaults(send_email)
    with c4a.run("order-42"):        # your job id: the same when you resume a saved Context
        await agent.run(ctx=Context.from_dict(agent, saved))

The run id comes from an active `with c4a.run(...)`, else from run=lambda ctx: <id>. LlamaIndex has
no id that survives a resume: each run, also one resumed from a saved Context, gets a new workflow
run id, and one process cannot start a run with an id it used before. So this adapter does not fall
back to it; without a run id it raises a clear error. The Context parameter is found the way
LlamaIndex finds it (annotated Context or Context[...], anywhere in the signature) and left out of
the key: LlamaIndex passes a new Context object on each run.

#### `llamaindex.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for a LlamaIndex function tool (sync or async, with or without a Context parameter).

### `call4agents.adapters.smolagents`

smolagents adapter.

    from smolagents import ToolCallingAgent, tool
    from call4agents.adapters import smolagents as c4a_smol

    @tool                            # smolagents' decorator goes on top
    @c4a_smol.effect                 # once per run id, tool and exact arguments
    def send_email(to: str, body: str) -> str: ...

    with c4a.run("order-42"):        # your job id: the same when the job is retried
        agent.run("email bob")

smolagents has no run, session or conversation id, so the run id comes from an active
`with c4a.run(...)`, else from run=lambda _: <id>; without one the call is refused with a clear
error. A smolagents tool gets no context object, so every parameter is part of the key. On a Tool
subclass, put it on `forward` (`self` is left out).

CodeAgent: by default it runs the model's code in a worker thread (for its time limit), and that
thread does not see `with c4a.run(...)`. Pass run=lambda _: <id>, or build the agent with
executor_kwargs={"timeout_seconds": None}. ToolCallingAgent keeps it (it copies the context into
its tool threads).

#### `smolagents.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for a smolagents tool function (or a Tool's forward method).

#### `smolagents.approve`

```python
approve(tool: Any, **args: Any)
```

Record the person's yes for exactly these arguments, in the current run (`with c4a.run(...)`).
`tool` may be the smolagents Tool (from @tool or a Tool subclass) or the wrapped function.

#### `smolagents.deny`

```python
deny(tool: Any, **args: Any)
```

Record the person's no for exactly these arguments, in the current run.

### `call4agents.adapters.google_adk`

Google ADK adapter.

    from call4agents.adapters import google_adk as c4a_adk

    @c4a_adk.effect                  # once per session, tool and exact arguments
    def send_email(to: str, body: str, tool_context: ToolContext) -> str: ...

    agent = LlmAgent(..., tools=[send_email])

The run id is the ADK session (app name, user id, session id). A resumed invocation, and a message sent
again after a timeout, run in the same session; the invocation id is new for each new message, so it
would let a re-sent message act again. The tool context is left out of the key. An active
`with c4a.run(...)` wins over the session.

ADK tool confirmation (`FunctionTool(..., require_confirmation=True)`): wrap the tool with
`c4a_adk.effect(approval=True)` and build the person's answer with `confirm(...)`. It records the yes
(or no) in call4agents for exactly the arguments shown in the `adk_request_confirmation` call, so a
call changed after the yes is refused when it runs.

#### `google_adk.run_id`

```python
run_id(session: Any)
```

The run id for an ADK session (a Session, or a tool / callback context). A string is used as it is.

#### `google_adk.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for an ADK function tool (with or without a ToolContext parameter).

#### `google_adk.confirm`

```python
confirm(call: Any, confirmed: bool, *, tools: Any, session: Any=None)
```

The person's answer to an `adk_request_confirmation` call, as the Content to send back to ADK.
First records c4a.approve (or c4a.deny) for exactly the arguments in that call, in this session.
`tools`: the agent's tools, wrapped with c4a_adk.effect(approval=True).
After Stop, do not send a late confirm(call, True) for a dialog opened before it: the latest answer wins, so it
also cancels a confirm(call, False) recorded at Stop, and the call runs (docs/APPROVERS.md, "A yes after Stop").

### `call4agents.adapters.agent_framework`

Microsoft Agent Framework (Python) adapter.

    from call4agents.adapters import agent_framework as c4a_maf

    @tool
    @c4a_maf.effect                  # once per session, tool and exact arguments
    def send_email(to: str, body: str, ctx: FunctionInvocationContext) -> str: ...

    session = agent.create_session(session_id="order-42")
    await agent.run("...", session=session)

The run id is the AgentSession's `session_id`: it is kept when the session is saved and loaded again
(to_dict / from_dict) and in workflow checkpoints, so a retried or restored run finds its effects. The
FunctionInvocationContext parameter is left out of the key. An active `with c4a.run(...)` wins.
Without session=, Agent Framework may make a new session for each run: then each run is a new run id.

Tool approval (`@tool(approval_mode="always_require")`): wrap the tool with
`c4a_maf.effect(approval=True)` and turn the person's answer into the response with `respond(...)`. It
records the yes (or no) in call4agents for exactly the arguments in the approval request, so a call
changed after the yes is refused when it runs.

#### `agent_framework.run_id`

```python
run_id(session: Any)
```

The run id for an AgentSession (or a FunctionInvocationContext). A string is used as it is.

#### `agent_framework.effect`

```python
effect(fn: Optional[Callable]=None, **options: Any)
```

c4a.effect for an Agent Framework function tool (with or without a FunctionInvocationContext).

#### `agent_framework.respond`

```python
respond(request: Any, approved: bool, *, tools: Any, session: Any=None)
```

The person's answer to a function_approval_request, as the response Content to send back.
First records c4a.approve (or c4a.deny) for exactly the arguments in that request, in this session.
`tools`: the agent's tools, wrapped with c4a_maf.effect(approval=True).
