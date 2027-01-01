# Guide

How to use each part of Call4Agents. Start with the [README](../README.md) if you are new. Every function and option is in [API.md](API.md).

## How to use it

```python
import call4agents as c4a

c4a.init()                                     # creates .c4a/ledger.sqlite and .c4a/secret

@c4a.effect                                    # once per (run, tool, exact arguments)
def send_email(to, body): ...

@c4a.effect(approval=True)                     # also needs a "yes" for these exact arguments
def pay(amount, to): ...

@c4a.effect(idempotent_for=24 * 3600)          # the API remembers keys for 24 h (Stripe v1)
def charge(amount, to):
    return requests.post(URL, json={"amount": amount, "to": to},
                         headers=c4a.idempotency_headers()).json()

@c4a.recorded                                  # model calls, for replay and diff
def ask_model(prompt): ...

with c4a.run("thread-42"):                     # use the id your framework resumes with
    send_email("bob", "hi")
    send_email("bob", "hi")                    # same action: returns the recorded result, sends nothing
    send_email("bob", "hi", c4a_key="second")  # a deliberate second identical action
    c4a.approve(pay, amount=10, to="alice")    # when the person says yes to what they SAW
    pay(amount=10, to="alice")
```

Rules worth knowing before you start:
- **Always inside `c4a.run(...)`.** An action or approval outside a run raises `RuntimeError`. New threads
  do not inherit the run, so enter `c4a.run` in the thread (or use `contextvars.copy_context().run`).
- **A yes can expire and be bound to a version (0.8).** `c4a.approve(pay, ttl=600, ...)` stops starting new
  actions after 10 minutes (an action it already started is never run twice because of it), and
  `@c4a.effect(approval=True, version="2")` refuses a yes given for another version. `c4a.run(id, ordered=True)`
  starts no new action while an earlier one of the run is uncertain. See [docs/GUARANTEES.md](GUARANTEES.md).
- **A tool is identified by module + function name** (`billing.charge`). If you move or rename the
  function between deploys, a resumed run sees a new tool. Give long-lived tools a fixed `name="charge"`.
- **Arguments need a stable text form**: numbers, strings, lists, dicts, sets, dataclasses, Pydantic models.
  An object that prints its memory address raises `TypeError`; pass `c4a_key=` instead. For methods,
  `self` is not part of the key.
- **If the function raises**, the action may or may not have happened (a timeout after the charge
  raises too). The next call raises `EffectInDoubt` and names the error. List errors that prove nothing
  happened with `retry_on=(ConnectionRefusedError,)`; after those, the next call runs the action again.
- **Retries** (0.7.0, experimental): `retries=3` tries again inside the same call, waiting 0.5, 1, 2 s
  (`backoff=`), but only when the record decides the next try: an error in `retry_on`, a resend with the same key
  (`idempotent_for=`), or a provider check first (`reconcile=`). Any other error is raised at once, and `retries=`
  without one of those three is refused when you declare the action.
- **Shared limits** (0.7.0, experimental): `c4a.Limit("refunds", 500, cost=lambda amount, **_: amount,
  per=86400)` and `@c4a.effect(limit=...)`. Every process on the same record spends from one limit. The check and
  the hold are one transaction with the intent: 12 processes racing for a limit of 5 ran exactly 5, and with that
  lock taken out 9 to 12 ran (5 runs). An action over the limit raises `c4a.LimitReached`; nothing runs, nothing is recorded,
  and its approval stays unspent. The cost comes back only when the kit proves the action did not happen; an action
  in doubt keeps holding it. Every process must declare the same name, maximum and `per`.
- **Rules** (0.7.0, experimental): `@c4a.effect(rules=c4a.Rules.load("rules.json"))` with, per tool,
  `{"max": {"amount": 500}, "allow": {"currency": ["EUR"]}, "ask_over": {"amount": 100}, "per_run": 3}`. They are
  read against the call's bound arguments before a new attempt is admitted. A rule that says no raises
  `c4a.RuleRefused` (nothing runs; the refusal is recorded), `ask_over` asks for a "yes" for the exact call, and
  `per_run` is counted in the same transaction as the intent, so a crash or resume of one action counts once. A
  misspelt rule or a tool with no section is refused when you declare it, and a missing or non-number amount is
  refused, not allowed. The intent stores which rules decided (a digest) and the decision. A finished action still
  returns its result after the rules change. Policy engines such as Cedar or OPA can check tool arguments too:
  `rules=policy` takes a function `policy(tool, args)` that returns `"allow"`, `"ask"` or `"deny"`, so you can
  ask your engine from there. An error or any other answer refuses the call.
- **Ask before a new recipient** (experimental): `{"ask_new": {"iban": {"list": "payees", "kind": "iban"}}}`.
  A payment to an account no person put on the list `payees` needs a "yes" for that exact call. A person adds one with
  `call4agents trust <record> payees <iban> --kind iban` or `c4a.trust(...)`, which is refused inside a run. A yes or a
  finished payment adds nothing, so an agent cannot teach the list. Recipe: [docs/RECIPES.md](https://github.com/salahmakboul/call4agents/blob/main/docs/RECIPES.md).

**LangGraph and LangChain.**
- `from call4agents.adapters import langgraph as c4a_lg`.
- Use `@c4a_lg.effect` in nodes or tools.
- Call `c4a_lg.approve(tool, config, **shown_args)` when an interrupt is answered, or `c4a_lg.deny(...)`.
- The thread id becomes the run id.

**Pydantic AI, the OpenAI Agents SDK, MCP.** Each has an adapter. It leaves the framework's context
argument (`RunContext`, `RunContextWrapper`, MCP's `Context`) out of the key, because that object
changes on every call and plain `@c4a.effect` refuses it. It also finds the run id for you. The
framework's own decorator goes on top:

```python
from call4agents.adapters import pydantic_ai as c4a_pai      # run id: the run's conversation_id
@agent.tool
@c4a_pai.effect
def send_email(ctx: RunContext[Deps], to: str, body: str) -> str: ...

from call4agents.adapters import openai_agents as c4a_oa     # run id: c4a.run(...) or your context's session_id
@function_tool
@c4a_oa.effect
def send_email(ctx: RunContextWrapper[dict], to: str, body: str) -> str: ...

from call4agents.adapters import mcp as c4a_mcp              # run id: the caller, so a resend on a new session runs once
@server.tool()
@c4a_mcp.effect(run=c4a_mcp.header("X-Caller-Id"))          # a header your proxy sets; default: per MCP session only
def create_ticket(title: str, ctx: Context) -> str: ...
```

Each has a copy-and-run example (fake model, no key), tested in CI with the real framework. Each one
prints 1 where the same code without the kit prints 2:

```bash
python -m call4agents.examples.pydantic_ai_tool     # pip install pydantic-ai
python -m call4agents.examples.openai_agents_tool   # pip install openai-agents
python -m call4agents.examples.mcp_tool             # pip install mcp
```

**Plain Python.** Decorate the function with `@c4a.effect` and wrap the work in `c4a.run(<id>)`.

**Undo a run.** Register how to reverse each action, then reverse a whole run, newest first:

```python
@c4a.effect(undo=lambda amount, to, result: refunds.create(charge=result["id"]))
def charge(amount, to): ...

@c4a.effect(undo=lambda day: hotel.cancel(day))
def book(day): ...

with c4a.run("trip-42"):
    c4a.undo()          # cancel the booking, then refund the charge; each undo runs once only
```

Each undo is itself a once-only action. If the process dies half-way, calling `c4a.undo()` again
continues where it stopped. An undo that crashed or raised is "in doubt": undo stops there, and
nothing older is touched until a person checks and runs `call4agents resolve`. Actions without
`undo=` are listed in the result, never skipped silently.

## How it works

The kit's whole state is one local SQLite file, which we call the run record. Entries are only ever
added to it, never changed or deleted.

1. **Before** a decorated action runs, an *intent* is written: run id, tool name, and a hash of the
   exact arguments. A unique index lets only one caller write the intent for the same action, so
   simultaneous callers cannot both start it.
2. **After** it returns, the *result* is written. A later call of the same action gets that result back
   and the action does not run again.
3. If the process dies **between** the two writes, nobody knows whether the action happened. The kit
   raises `EffectInDoubt` instead of guessing. You can resolve it in two ways:
   - `reconcile=` asks the outside system whether the action happened. It returns the result (it
     happened), `None` (it did not: the action runs once more), or, since 0.7.0 and experimental,
     `c4a.UNKNOWN` (the system can't tell yet, for example a search that lags behind writes or a
     transaction still pending: the action stays in doubt and the next try asks again). Return `None`
     only when the provider can really confirm the action did not happen;
   - `idempotent_for=` lets the kit resend it with the same key while the API still remembers that key
     ([docs/IDEMPOTENCY.md](IDEMPOTENCY.md)).
4. **Approvals.** An approval is an HMAC, made with a local secret, over the tool name and its exact
   arguments, and it is scoped to the run. Each approval can be spent by one action only. A later `deny`
   cancels it.
5. **Replay.** `c4a.init(replay_from="old.sqlite")` returns recorded model calls and results without
   calling anything. They come back as the same Python types, including Pydantic models and dataclasses.
   `call4agents diff a.sqlite b.sqlite` shows the step where two runs start to differ.

## Commands

| Command | What it does |
|---|---|
| `call4agents quickstart` | the demo plus a crash and resume in each installed framework |
| `call4agents incident` | three approval incidents, without and with the kit |
| `call4agents crashtest <script> --test-accounts` | kills your agent at every step, restarts it, reports what ran twice or without approval (experimental) |
| `call4agents canretry <path>` | finds calls to 52 known services and says if sending them again is safe, and which pass no key; runs nothing (experimental, [results](CAN_I_RETRY.md)) |
| `call4agents scan <path>` | lists tools that send, pay, delete or write with no approval or once-only guard; runs nothing (experimental) |
| `call4agents story <record> [--run id]` | what happened in a run, in plain words: each action done, uncertain, refused or waiting, and what to do next; read-only (experimental) |
| `call4agents audit <record> <out.json> [--run id]` | a signed export: who approved what, when, for which arguments, and what ran (experimental) |
| `call4agents audit-verify <out.json>` | exit 0 only if nothing in the export was changed |
| `call4agents demo` | the plain-Python demo only |
| `call4agents selftest` | the kit's checks (in a repository checkout, the full offline suites) |
| `call4agents doctor` | system and framework versions for a bug report; prints only, sends nothing |
| `call4agents report` | the same, plus a link to the issue form with it filled in; prints only, sends nothing |
| `call4agents status <record>` | rows, actions, actions in doubt, integrity |
| `call4agents doubt <record> [--fail-if-any]` | every action that may or may not have happened (exit 3 if any, for alerts) |
| `call4agents resolve <record> <key> done\|not-done "note"` | decide one in-doubt action; stored as a new row with your note |
| `call4agents archive <record> <archive> <days>` | move finished runs older than N days to another file |
| `call4agents verify <record>` | integrity, format version, late results |
| `call4agents diff a.sqlite b.sqlite [run_id]` | the step where two recorded runs start to differ |
| `call4agents prove spec.json` | puts each bug back and checks that your guard catches it |

`python -m call4agents ...` works the same way. `<record>` is a file, or a `postgresql://` address for a shared record.

## Test your own agent (experimental)

**It refuses a real account.** Every action of your script really runs, many times. So the command asks you to say
the script talks only to fakes, sandboxes or test accounts (`--test-accounts`; the pytest fixture asks for
`test_accounts=True`, the Action for `test-accounts: "true"`). Even then it refuses to start, and runs nothing, when it
sees a live payment key in the environment or in the script (Stripe secret or restricted live keys, Razorpay live
keys) or a provider set to live mode (`PAYPAL_MODE=live`, `ADYEN_ENVIRONMENT=live`, `BRAINTREE_ENVIRONMENT`,
`PLAID_ENV` or `SQUARE_ENVIRONMENT` set to `production`). It names the variable, never the key. It knows only these
signs: for any other provider, test accounts stay your job (checks CT8, PT4).

`call4agents crashtest your_agent.py --test-accounts` runs your script in a new empty folder, once cleanly, then once per crash
point. It kills the process just before and just after each action, and just before each write saved to SQLite or
to a file in that folder. Then it starts the script again and compares what ran with the clean run:

- **RAN TWICE**: the same call ran more times than in the clean run.
- **NOT APPROVED**: a call the clean run never made. On a restart the environment has `CRASHTEST_RESUME=1`, so your
  script can act out a changed call.
- **NEVER FINISHED**: the call was lost, or the framework hid an in-doubt stop.

Your script must be able to restart: a fixed run or thread id, and saved state in the current folder. Actions are
found by reading the script (names like `pay` or `send_email`, and calls that post, delete or run commands). Add
your own with `--watch name,name`. **Every action really runs, many times, with your environment: use test accounts.**

It does not see writes to PostgreSQL, Redis or a remote service as crash points, and it tests only the path your
script takes. A clean result covers that path and those crash points, nothing more.

In your test suite (0.7.0, experimental): installing call4agents adds a pytest fixture.

```python
def test_refund_survives_a_crash(c4a_crashtest):
    c4a_crashtest("agents/refund_agent.py", watch=["refund"], test_accounts=True)
```

The test fails on RAN TWICE or NOT APPROVED and shows the one-line fix. It refuses to start until you pass
`test_accounts=True`, which says the script talks only to fakes, sandboxes or test accounts.

In GitHub Actions (experimental; it installs the published 0.7.3 by default). Pin a release tag or a commit SHA:

```yaml
- uses: actions/checkout@v4
- uses: salahmakboul/call4agents@v0.13.0
  with:
    script: agents/refund_agent.py
    test-accounts: "true"      # required: every action really runs, many times
    watch: refund              # optional: more function names to treat as actions
```

The job fails if an action ran twice or without approval. The output `exit-code` is 0, 1 (found a problem) or 2
(the script could not run), and the job summary shows the report with the one-line fix. A full workflow file, every
input and how the Action itself is tested: [docs/CI_CRASHTEST.md](CI_CRASHTEST.md).

`call4agents scan <path>` reads Python source and runs nothing. It lists functions given to a model as tools whose
code sends, pays, deletes or writes, with no approval or once-only guard on them. It cannot see a guard in another
file or service, tools built at runtime, or what a call does past one helper in the same file. Measured results
are in [docs/SCAN_RESULTS.md](SCAN_RESULTS.md).

## Approval tickets (experimental, new in 0.4; all three frameworks in 0.5)

When your agent pauses for a person and resumes later, the approval travels through a UI, a queue or a saved
state. Tickets make sure the "yes" that comes back belongs to a pause your server really made, for the exact
call the person saw:

```python
with c4a.run("order-42"):
    ticket = c4a.pause(pay, amount=10, to="alice")   # recorded; show the ticket with the call
# ... later, when the person answers (any process that opens the same record):
c4a.decide(ticket, "approve", by="sam")              # or "deny"
```

The ticket holds no arguments, only a random id and a signature. `decide` reads the call from the record, so
nothing the client sends back can change what runs. A ticket the record did not issue, or one that was changed,
expired or already decided, raises `TicketRefused`. The decision is stored with who made it. The action still
runs only if it is called with the approved arguments, so a "deny" holds even if a framework runs the tool anyway.

With Pydantic AI (`requires_approval=True` tools):

```python
from call4agents.adapters import pydantic_ai as c4a_pai

@agent.tool(requires_approval=True)
@c4a_pai.effect(approval=True)
def pay(ctx: RunContext, amount: int, to: str) -> str: ...

result = agent.run_sync("pay alice 10", conversation_id="order-42")   # ends with DeferredToolRequests
tickets = c4a_pai.tickets(result, [pay])                  # {tool_call_id: ticket}: show each with its call
results = c4a_pai.results({ticket: "approve"}, by="sam")  # the person's answers -> DeferredToolResults
agent.run_sync(message_history=result.all_messages(), deferred_tool_results=results,
               conversation_id="order-42")
```

With the OpenAI Agents SDK (`needs_approval=True` tools):

```python
from call4agents.adapters import openai_agents as c4a_oa

pay_fn = c4a_oa.effect(pay, approval=True)                  # keep this one: tickets() needs it
agent = Agent(name="payer", tools=[function_tool(pay_fn, needs_approval=True)], ...)

result = await Runner.run(agent, "pay alice 10", context={"session_id": "order-42"})
tickets = c4a_oa.tickets(result, [pay_fn])                  # {call_id: ticket}
state = c4a_oa.apply(result.to_state(), {ticket: "approve"}, by="sam")   # state.approve / state.reject
await Runner.run(agent, state)
```

With LangGraph (the ticket goes in the interrupt; a node that re-runs on resume gets the same ticket back):

```python
from call4agents.adapters import langgraph as c4a_lg

def ask(state, config):
    ticket = c4a_lg.pause(pay, config, **state["call"])
    interrupt({"call": state["call"], "ticket": ticket})

# when the person answers:
c4a.decide(ticket, "approve", by="sam")
graph.invoke(Command(resume="decided"), config)
```

Checks T1-T13 (`python -m tests.test_tickets`) cover a forged or edited ticket, a pause edited in the record, a
ticket from another record, a second decision, expiry, a denied call that the framework runs anyway, and a call
with other arguments than the approved ones. With the real frameworks they cover, for each of Pydantic AI, the
OpenAI Agents SDK and LangGraph: the approved call runs once, a denied call does not run, and a call that the
client or the saved state changed after the pause does not run. (In the OpenAI Agents SDK, changed arguments
under the same call id are already refused by the SDK itself; the check also covers a call replaced with a new
id, which only the ticket catches.) **Experimental:** no real user has tried it yet, and the API may change.

## Several machines (beta, new in 0.3)

**Beta.** Tested with separate processes and one local PostgreSQL server on Linux, macOS and Windows.
Not yet used on real networks or in production; the options may still change.

When workers or replicas on different machines can pick up the same run, they need one shared record.
Point every machine at the same PostgreSQL database and give them the same secret:

```python
# pip install "call4agents[postgres]"
c4a.init("postgresql://user:password@db-host/agents", secret=os.environ["C4A_SECRET"].encode())
```

The table and the UNIQUE indexes are the same as in the SQLite file, so the same guarantees hold across
machines. This covers the case in [langgraph#7417](https://github.com/langchain-ai/langgraph/issues/7417),
where a long tool call is sent to a second worker while the first is still running it. The second worker gets
`EffectInDoubt` instead of running the call again, and a later caller gets the recorded result.
The secret has to be passed in, because a local secret file would be different on each machine.
The on-call commands take the address instead of a file: `call4agents doubt postgresql://db-host/agents`.
Put the password in `PGPASSWORD`, not in the address, because command lines can be seen by other users.
`archive` copies finished runs to a SQLite file and then removes them from the database. A crash between the
two steps leaves those runs in both places; nothing is lost.

## Audit export (experimental)

`call4agents audit <record> out.json` writes who approved what, when, for which exact arguments, what ran, which
rules decided, and which calls a rule refused. It uses the record's secret (`C4A_SECRET` or its `secret` file) and never creates one. `call4agents audit-verify
out.json` fails if any value was changed or any entry was removed, added or moved.

Limits: anyone with the secret can sign a false export, so this shows the file has not changed since a holder of the
secret signed it. It does not show that the record was honest before the export, and it is not proof for an outside
party. A name appears only where one was recorded (`c4a.decide(ticket, "approve", by="sam")`). Action results are
left out, but arguments are included, so treat the file as sensitive. Exports in the 0.6 format still verify.

**For your tracing tool** (0.7.0, experimental): `call4agents spans <record> out.json [--run <id>]` writes
OpenTelemetry traces as OTLP/JSON: one trace per run, one `execute_tool <tool>` span per action and per refused call,
with `gen_ai.operation.name` and `gen_ai.tool.name` from the GenAI semantic conventions (still marked Development
there) and the record's own facts under `c4a.*` (state, attempts, approval, rules decision). An action in doubt is
`error.type = c4a.in_doubt` with status ERROR, so it shows as a failure someone must look at. Arguments, error texts
and refusal reasons are left out unless you pass `--with-args`; results are never written. This file is not signed
(use `audit` for that), and we have not loaded it into a real collector or tracing backend yet.

## When something goes wrong

| You see | What it means | What to do |
|---|---|---|
| `ApprovalRequired` | no unused "yes" for exactly these arguments (or a later "no") | ask the person, then `c4a.approve(...)` or `c4a.decide(ticket, ...)` |
| `EffectInDoubt` | the process stopped during the action; nobody knows if it happened | get an authoritative answer from the provider (a read that finds nothing can lag), then `call4agents resolve <record> <key> done\|not-done "what you checked"` |
| `TicketRefused` | the ticket was not issued here, or was changed, expired or already decided | pause again to ask the person again |
| `KeyConflict` | a `c4a_key` (or `key=`) that already names one call was used with arguments that mean something else; nothing ran | use a new key for a different action |
| `LedgerError` | the record cannot be used safely (wrong file, newer format, network drive, missing secret) | the message says which; [docs/PRODUCTION.md](PRODUCTION.md) lists every message |

Still stuck? `call4agents report` prints your versions and a link to the issue form. It sends nothing.

## Recipes

Short ones are in [RECIPES.md](RECIPES.md). Longer ones, each with a test:

- [recipes/mcp_retries.md](recipes/mcp_retries.md): an MCP client retries `tools/call`; the write tool runs once
- [recipes/queued_runs.md](recipes/queued_runs.md): a tool starts a paid job and waits; a lost reply does not start a second job
- [recipes/repeat_after_error.md](recipes/repeat_after_error.md): a tool raises after it paid and the model calls it again with other words; which key stops the second payment
- [recipes/step_retry.md](recipes/step_retry.md): a workflow repeats a whole step after a lost reply or a crash; when that writes twice, for a tool step and an agent step
- [recipes/one_request.md](recipes/one_request.md): one refund per customer request, also when the model uses other words or support refunded by hand (experimental)
- [recipes/stalled_worker.md](recipes/stalled_worker.md): a worker stalls past its lease and then pays; the receiver checks the key and the attempt number and refuses it
- [recipes/ticket_then_replay.md](recipes/ticket_then_replay.md): a ticket is decided, then the run is replayed; what the caller gets back at each step, and what the diff does not show
