# Research

**In short:** one question, how we tested it, what we found and what we have not shown. Each line below links to the data or to the public thread, so you can check it yourself.

## The question

When a person approves an action for an AI agent and the program then crashes, does the action run again after the agent resumes? And can a small library make it run exactly once, without hiding the cases where nobody can tell?

## The method

Approve one payment, let the tool pay, then kill the real process before the framework saves its state. Resume the documented way and count the payments. Repeat in each framework, with controls: the same run without a crash, and a run where the saved history was edited. Every run is saved as a file, and the script that made it is in the repository.

## What we did and found

| Work | What it shows | Where |
|---|---|---|
| **Write-up**, 5 November 2026: "A 'yes' is not exactly-once" | Two payments in every run, in LangGraph, Pydantic AI and the OpenAI Agents SDK (30 runs each), and in Google ADK and Microsoft Agent Framework (5 runs each). One payment when a record is kept outside the framework's saved state. Script and all runs included. In later runs on other machines (25 December 2026), LangGraph sometimes asked for approval again instead of paying twice: [details](https://github.com/salahmakboul/call4agents/tree/main/bench/resume_control_2026-12-25). | [docs/finding](https://github.com/salahmakboul/call4agents/tree/main/docs/finding) |
| **TLA+ model** | The protocol is modelled and checked with TLC: 24 configurations, 9 pass, 13 seeded bugs are caught, 2 findings. One finding was a real gap in our code and became a fix. | [Formal model](FORMAL_MODEL.md) |
| **Property tests** | Random sequences of calls, approvals, crashes and racing callers, to find cases nobody wrote by hand. | [Property tests](PROPERTIES.md) |
| **Guarantees** | Five promises, each with its conditions, the named checks behind it, and what it does not cover. | [Guarantees](GUARANTEES.md) |
| **Our own bugs, published** | In version 0.7.1 an action could run twice when two callers raced (5 of 5 runs). It was fixed in 0.7.2 and published as a security advisory. | [GHSA-256j-96j9-r2ff](https://github.com/salahmakboul/call4agents/security/advisories/GHSA-256j-96j9-r2ff) |
| **Open benchmark** | Eight crash and approval scenarios and two controls, run offline with real process kills; a fake bank counts the actions, not the framework. Anyone can run it on their own framework. Measured on Windows only so far (13 November 2026): a plain Python loop, LangGraph, the OpenAI Agents SDK and Pydantic AI repeat the action in the crash cases by default, and with Call4Agents 0.7.2 every measured cell passes. Version 0.7.1 failed the "two workers resume at once" case in 5 of 5 runs, which is the bug we fixed in 0.7.2. | [Benchmark](../bench/README.md), [results and data](../bench/RESULTS.md) |
| **The crash test** | A command that kills your own agent at every step and tells you which action ran twice. | `call4agents crashtest --demo` |

## Taken up by others

- The [hitl-spec](https://github.com/hitly-net/hitl-spec) draft merged our single-use rule ([PR 10](https://github.com/hitly-net/hitl-spec/pull/10)) and our replay-after-restart conformance check ([PR 11](https://github.com/hitly-net/hitl-spec/pull/11)).
- The OpenAI Agents SDK merged a docs change on approved tool recovery after a crash ([PR 5424](https://github.com/openai/openai-agents-python/pull/5424)), after our [issue 5409](https://github.com/openai/openai-agents-python/issues/5409).
- The proposed OWASP MCP Security Testing Guide test for approval replay includes our restart step ([PR 63](https://github.com/OWASP/MCP-Security-Testing-Guide/pull/63), under review).
- The author of a Google Calendar MCP server changed his fix for duplicate invites after our comments ([PR 227](https://github.com/nspady/google-calendar-mcp/pull/227), open).
- The Vercel AI SDK's MCP client now retries an uncertain failure only for tools marked read-only or idempotent
  ([PR 26533](https://github.com/vercel/ai/pull/26533), merged 20 December 2026). We had measured the earlier
  proposal, [PR 25824](https://github.com/vercel/ai/pull/25824) by mac146: a write tool answered with HTTP 500 ran
  2 times before it and 1 time with it ([scoreboard, section 1](SCOREBOARD.md)).
- The author of an agentic commerce protocol proposal said he will add our crash-after-charge case ([SEP 325](https://github.com/agentic-commerce-protocol/agentic-commerce-protocol/issues/325), not merged).

None of these depends on this library.

## Earlier work by others

Others published parts of these ideas before us. We list the ones we know; tell us about any we missed.

- **ASU** (Kodathala et al., [arXiv 2610.21063](https://arxiv.org/abs/2610.21063), October 2026): a "yes" signed with
  a passkey the agent never holds, bound to the exact call, used once, checked by a gateway that performs the action.
  Call4Agents binds the "yes" inside its own record instead and does not use a separate signing key yet.
- **Permission to Retry** (Marla et al., [arXiv 2610.31916](https://arxiv.org/abs/2610.31916), October 2026): treats
  permission to run an action and permission to find out what happened to it as separate. Our rule for a "no" after
  a crash (0.9, PR 44) follows the same split.
- **CapProof** (Zheng et al., [arXiv 2612.28569](https://arxiv.org/abs/2612.28569), December 2026): authority bound to
  the exact action, a durable record that reserves it, a lease for the attempt, and an "unknown outcome" state after a
  crash.
- **ProvMem** (Zheng et al., [arXiv 2612.31089](https://arxiv.org/abs/2612.31089), December 2026): runs only the exact
  authorized action, and rechecks the approval and the idempotency key in the same database transaction that records
  the outcome. A changed action needs a fresh confirmation.
- **CATP** (Zhou, [arXiv 2609.38223](https://arxiv.org/abs/2609.38223), September 2026): a local hook for coding agents
  that writes its decision down before it gives permission, and evidence that can be checked later.
- **Budget conservation for delegated agents** (Zhu and Wang, [arXiv 2610.00349](https://arxiv.org/abs/2610.00349),
  September 2026): an operation is reserved with an idempotency key before it is sent, and an uncertain one stays
  charged until its outcome is settled. Checked with a bounded TLA+ model and injected crashes.
- **Execution fidelity** (Yin, [arXiv 2608.00783](https://arxiv.org/abs/2608.00783), August 2026): the effect is either
  nothing or exactly what the user was shown, once, even with retries and unknown outcomes (on public ledgers).

## What we have not shown

- Real payment systems and production traffic. We use fake providers and test accounts.
- That the model matches the code line by line. It models the protocol.
- Behaviour on code paths and crash points we did not test.
- An independent review. We have asked for one and have not had it yet.
- Any team running this in production.

## Reproduce it

```
pip install call4agents
call4agents crashtest --demo
```

The write-up's script and every run's data are in [docs/finding](https://github.com/salahmakboul/call4agents/tree/main/docs/finding). To cite it, see `CITATION.cff` in that folder.

Why this matters to a developer or a manager, in plain words: [Why this matters](WHY_IT_MATTERS.md).
