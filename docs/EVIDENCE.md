# What is measured, and what is not

Every number here can be run again from this repository. No outside audit has been done ([REVIEWED.md](REVIEWED.md)).

## Systems

**Tested on every change** ([tests.yml](../.github/workflows/tests.yml)). These are the only systems we claim:

| | Python 3.10 | Python 3.11 | Python 3.12 | Python 3.13 |
|---|---|---|---|---|
| Linux (GitHub `ubuntu-latest`) | ✓ | ✓ | ✓ | ✓ |
| macOS (GitHub `macos-latest`) | ✓ | ✓ | ✓ | ✓ |
| Windows (GitHub `windows-latest`) | ✓ | ✓ | ✓ | ✓ |

With the real frameworks, on all three systems with Python 3.12: LangGraph (+ LangChain), Pydantic AI,
the OpenAI Agents SDK and the MCP Python SDK. CI installs the latest release of each, and each run prints
the exact versions with `call4agents doctor`.

## Measured in each framework

You can rerun every number in this table. The tests use fake models, fake tools and real process kills.

| Case | LangGraph | Pydantic AI | OpenAI Agents SDK | How to check |
|---|---|---|---|---|
| Crash after the email, then resume: emails sent without the kit | 2 | 2 | 2 | `call4agents quickstart` |
| The same with Call4Agents | **1** | **1** | **1** | `call4agents quickstart` |
| With Call4Agents: timeout retry after the email | **1** | – | – | `python -m tests.framework_kill_langgraph` |
| With Call4Agents: model asked again after a restart (approved 10, now says 12) | **refused** | – | – | same |
| With Call4Agents: LangChain human-in-the-loop, saved state edited to 9999 → mallory | **refused** | – | – | same |

A dash means the case was not tested in that framework.

## What is proven and what is not

**Proven by tests in this repository** (`tests/`):
- the table above;
- the big test (`python -m tests.bigtest_c4a`). 12 processes are killed at random while they charge
  300 orders through a payment API that drops and delays answers. The result is 0 double charges.
  Without the kit, the same run charges 244 of 300 orders twice or more;
- an action resumed in 3 new processes, as a method with a set argument, runs once;
- a real process killed before and after every write to the record and inside the action, then the recovery
  killed too (`python -m tests.test_crash_matrix`, 412 crashes): no double charge and no unapproved payment;
- `call4agents crashtest` finds the repeat in a small real agent on LangGraph, Pydantic AI and the OpenAI Agents
  SDK, and finds none with the guard (`python -m tests.test_crashtest --require-frameworks`); with our old approval
  bypass put back, its check fails;
- 14 simultaneous callers of one action: it runs once;
- 8 simultaneous actions on one "yes": exactly one runs;
- 3,000 of 3,000 records from 20 parallel writers;
- 5 kills during writes left the file intact;
- a crash after a payment API charged, then a resume with the idempotency key: 1 charge, and the
  original charge is returned;
- replay returns the same types, including real Pydantic and OpenAI SDK objects;
- a shared PostgreSQL record (`python -m tests.test_shared_record`), with each machine played by a separate
  process: 8 machines call one action at once and it runs once; a long action still running on one machine
  is not started again by a second one; after a crash on one machine, the next raises `EffectInDoubt`;
  a "yes" given on one machine counts on another, only for the same arguments and the same secret.

Each guard is mutation-tested: when its bug is put back, its check fails. A no-op control is run
next to every batch of mutations. Rerun them with `python -m tests.mutations.run_kit_mutations`.

**Checked beyond tests:**
- [A formal model of the protocol](FORMAL_MODEL.md), checked with TLC:
  - it covers several workers, crashes at any point, approvals, denials, reconcile and same-key resends;
  - 9 configurations pass;
  - 13 seeded bugs are each caught with their named property;
  - it found two real double payments that our tests had missed (fixed in 0.7.2 and 0.7.3).
- [Property-based tests](PROPERTIES.md) with Hypothesis: random runs with racing callers, keys, the codec and
  damaged record files. On 0.7.1 they find the double payment by themselves.
- [The guarantees](GUARANTEES.md): each promise with its conditions, the checks behind it, and what it does not
  cover.
- [An open crash-safety benchmark](../bench/README.md):
  - eight failure scenarios plus two controls, run with real process kills against a plain loop, LangGraph, the
    OpenAI Agents SDK and Pydantic AI;
  - each framework is run in its documented default and with Call4Agents; [results](../bench/RESULTS.md);
  - where a framework already passes a scenario on its own, the results say so;
  - any framework can add itself.

**Not proven:**
- real payment or email systems, and production traffic;
- systems and Python versions not listed at the top of this page;
- several real machines on a real network sharing one PostgreSQL record (the tests use separate processes
  and one local PostgreSQL server), and managed platforms such as LangGraph Cloud;
- an independent code review (see [docs/REVIEWED.md](REVIEWED.md));
- `crashtest` and `scan` on real production agents;
- frameworks other than the nine with adapters (LangGraph, Pydantic AI, the OpenAI Agents SDK, MCP, Google ADK,
  Microsoft Agent Framework, CrewAI, LlamaIndex, smolagents); the decorator itself works in any framework;
- approval tickets with real users and real approval UIs (experimental: tested with fake models only).

## Costs and limits

- A crash *during* an action is not resolved for you. You get `EffectInDoubt` unless you use `reconcile=`
  or `idempotent_for=`. Most frameworks would simply run the action again.
- A refused approval means the action does not run. Your app has to ask the person again.
- You decorate each action yourself, and call `approve` with the arguments the person saw.
- Replaying a recorded run that contains approval-gated actions needs the approvals again in the
  new run record (`c4a.approve(...)` before the replayed call).
- If the model rewrites the arguments on a retry (`10` becomes `10.00`), the call is treated as a new
  action. Pass `c4a_key=` (for example, an order id) when that can happen. A key names one action: calling it again with arguments that mean something else raises `KeyConflict`
  and nothing runs (numbers are compared by value, so 10, 10.0 and Decimal("10.00") are the same amount).
- The secret in `.c4a/secret` protects approvals from anyone who cannot read that file. It does not
  protect them from someone who can (see [docs/THREAT_MODEL.md](THREAT_MODEL.md)).
