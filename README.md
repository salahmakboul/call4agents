# Call4Agents

**Your AI agent already did that. Call4Agents stops it from doing it twice.**

[![tests](https://github.com/salahmakboul/call4agents/actions/workflows/tests.yml/badge.svg)](https://github.com/salahmakboul/call4agents/actions/workflows/tests.yml) [![PyPI](https://img.shields.io/pypi/v/call4agents)](https://pypi.org/project/call4agents/) [![Python](https://img.shields.io/pypi/pyversions/call4agents)](https://pypi.org/project/call4agents/) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

An agent sends a payment, then the program crashes. On restart it pays again. Call4Agents keeps a record of every outside
action, so a finished action is not repeated, and an unclear one stops and asks.

![A small agent is killed at every step and restarted. Without the guard its refund runs twice; with one line added it does not.](docs/crashtest.gif)

## Quick start

```bash
pip install call4agents
```

```python
import call4agents as c4a

c4a.init(".c4a/first.sqlite")

@c4a.effect(approval=True)
def pay(amount, to):
    print(f"paying {amount} to {to}")
    return "paid"

with c4a.run("order-42"):
    c4a.approve(pay, amount=10, to="alice")   # the person said yes to this exact call
    print(pay(10, "alice"))                    # runs
    print(pay(10, "alice"))                    # a retry: recorded result, no second payment
    pay(9999, "mallory")                       # not approved: raises, nothing is paid
```

```
paying 10 to alice
paid
paid
call4agents.ApprovalRequired: __main__.pay needs approval for exactly {"amount":9999,"to":"mallory"}
```

Run it a second time: `pay` prints nothing, because the record already holds the result.

No dependencies. Python 3.10 to 3.13 on Linux, macOS and Windows. Early: the API can still change before 1.0
([what will stay stable](docs/PLAN_1_0.md)).

**Try it offline, with no API key:** `call4agents incident` shows a double payment, a changed call and an ignored "no", each
with and without the guard. `call4agents quickstart` does a real crash and resume in
LangGraph, Pydantic AI and the OpenAI Agents SDK, if they are installed.

## What it does

- **Once-only actions.** A crash, a retry or a resume does not send the same email or payment again.
- **Approvals for one exact call.** A "yes" to `pay(10, "alice")` cannot run `pay(9999, "mallory")`. It is used once, and it can expire.
- **No guessing.** If nobody can know whether an action happened, it raises `EffectInDoubt`, or asks the service for you.
- **Rules and limits.** Maximum amounts, shared budgets, and a question before money goes to an account nobody approved.
- **Undo, replay and audit.** Reverse a run, run it again offline without model calls, or export who approved what.

## Use it with your framework

| Framework | Guide |
|---|---|
| LangGraph, Pydantic AI, OpenAI Agents SDK, MCP servers | [Guide](docs/GUIDE.md#how-to-use-it) |
| Google ADK | [docs/frameworks/google_adk.md](docs/frameworks/google_adk.md) |
| Microsoft Agent Framework | [docs/frameworks/agent_framework.md](docs/frameworks/agent_framework.md) |
| CrewAI | [docs/frameworks/crewai.md](docs/frameworks/crewai.md) |
| LlamaIndex | [docs/frameworks/llamaindex.md](docs/frameworks/llamaindex.md) |
| smolagents | [docs/frameworks/smolagents.md](docs/frameworks/smolagents.md) |
| Plain Python | `@c4a.effect` on the function, `c4a.run(id)` around the work |
| Claude Code | `/plugin install ask-before-repeat --marketplace salahmakboul/call4agents` ([what it catches](docs/CODING_AGENTS.md), experimental) |
| Node.js and TypeScript | `npm install call4agents@experimental` ([js/README.md](js/README.md), a port of the core) |

More guides with code you can run: [salahmakboul.github.io/call4agents/guides](https://salahmakboul.github.io/call4agents/guides/).

## Does your agent have this problem?

```bash
call4agents crashtest your_agent.py --test-accounts   # kills it at every step, restarts it, counts what ran twice
call4agents canretry .                                # finds calls to 52 known services that pass no retry key
```

`crashtest` really runs every action many times, so use test accounts only. There is also a
[pytest fixture and a GitHub Action](docs/CI_CRASHTEST.md). Both commands are experimental.

## How it works

1. **Before** an action runs, an *intent* is written to a local SQLite file: the run, the tool and its exact arguments.
   Only one caller can write it.
2. **After** the action returns, its *result* is written. The same call later gets this result back, and nothing runs.
3. **If the process stops between the two,** nobody knows if the action happened. Call4Agents stops there. You can let it ask the
   service (`reconcile=`) or send the same idempotency key again (`idempotent_for=`).

Several machines can share one PostgreSQL record (beta). Details: [Guide](docs/GUIDE.md#how-it-works).

## What we measured

| Crash right after an approved payment, then resume | Payments |
|---|---|
| LangGraph, Pydantic AI, OpenAI Agents SDK, documented setup | 2 |
| The same with Call4Agents | **1** |
| 300 orders, 12 processes killed at random, without the guard | 244 orders charged twice or more |
| The same with Call4Agents | **0 double charges** |

These tests use fake models and a fake bank. In later runs LangGraph sometimes asked for approval again instead of paying twice
([details](bench/resume_control_2026-12-25/README.md)). [All measurements, the formal model and what is not proven](docs/EVIDENCE.md).

## Before you use it

- **When you need it:** your agent pays, sends, books, deletes or writes, and something can restart or retry it.
- **When you don't:** it only reads, or every action already goes to a service that checks a key you saved before the call
  ([which services do that](https://salahmakboul.github.io/call4agents/retry/)).
- It has not been tested with real payment systems or production traffic, and nobody outside has audited it ([what was reviewed](docs/REVIEWED.md)).
- You mark each action yourself. An action you did not mark is not protected.
- After a crash *during* an action it stops and asks, also when the action never happened.

## Documentation

| | |
|---|---|
| **Use** | [Guide](docs/GUIDE.md) · [API](docs/API.md) · [Concepts](docs/CONCEPTS.md) · [Recipes](docs/RECIPES.md) · [Idempotency keys](docs/IDEMPOTENCY.md) |
| **Run** | [Production](docs/PRODUCTION.md) · [Errors and what to do](docs/GUIDE.md#when-something-goes-wrong) · [Who may approve](docs/APPROVERS.md) |
| **Trust** | [Guarantees](docs/GUARANTEES.md) · [Threat model](docs/THREAT_MODEL.md) · [Evidence](docs/EVIDENCE.md) · [Formal model](docs/FORMAL_MODEL.md) · [Benchmark](bench/README.md) |
| **Read** | [One minute](docs/ONE_MINUTE.md) · [Why it matters](docs/WHY_IT_MATTERS.md) · [A "yes" is not exactly-once](docs/finding/) · [Research](docs/RESEARCH.md) |
| **Project** | [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Releases](docs/RELEASING.md) |

Questions and ideas: [Discussions](https://github.com/salahmakboul/call4agents/discussions). Something broken: [open an issue](https://github.com/salahmakboul/call4agents/issues/new/choose).

## Taken up by other projects, and thanks

None of these projects depends on this library. Each line says only what the link shows.

- **hitl-spec** (a spec for human-in-the-loop responses):
  - [PR #10](https://github.com/hitly-net/hitl-spec/pull/10), merged 2 Nov 2026, adds single-use responses that survive a restart.
  - [PR #11](https://github.com/hitly-net/hitl-spec/pull/11), merged 2 Nov 2026, adds our replay-after-restart conformance check.
- **Agentic Commerce Protocol**, [issue #325](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/issues/325): our "charged, then crashed before the order was saved" case and our clock test cases are discussed there. Scelto ran the clock cases against their own store and posted results from before and after their fix.
- **OWASP MCP Security Testing Guide**, [PR #63](https://github.com/OWASP/MCP-Security-Testing-Guide/pull/63) (open, not merged yet): its approval-replay test includes a restart step credited to us.
- **Pydantic AI**, [docs PR #16029](https://github.com/pydantic/pydantic-ai/pull/16029), merged 7 Dec 2026: documents that an approved tool call can run again on resume, after our [issue #10926](https://github.com/pydantic/pydantic-ai/issues/10926).
- **Microsoft FreeHand** now saves tool calls and results during a turn ([#685](https://github.com/microsoft/FreeHand/pull/685)); we had
  reproduced the reported crash ([#473](https://github.com/microsoft/FreeHand/issues/473)) and proposed a similar change.

Thanks to the people who reported bugs or sent code:
- @krivonosoff161: issue #1 and PR #3, atomic admission.
- @jabrailkhalil: cancellation during admission, and the clock margin on leases.
- @joaorabuge: 120 LangGraph crash-test runs on macOS ([PR #53](https://github.com/salahmakboul/call4agents/pull/53)), which showed that LangGraph sometimes asks for approval again.
- @ulookme (SAWM & Basira): a [shared test](bench/interop/withdrawn_approval/ulookme) for an approval that is withdrawn during a decision or between sessions ([PR #72](https://github.com/salahmakboul/call4agents/pull/72)).

The details are in [CHANGELOG.md](CHANGELOG.md). If you use Call4Agents or the crash test and want to be listed, open an issue.

## Licence

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Copyright 2026 Salah Eddine Makboul.
"Call4Agents" is the project's name. The licence does not grant the right to use it for other products (Apache-2.0, section 6).
