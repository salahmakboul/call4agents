# Scoreboard

**In short:** we break agent tools on purpose (a crash, a lost reply, damaged saved state, a tool with a misleading name) and count what really happened on a fake bank. Each row says what was measured, on what setup, and where the script and raw data are, so you can run it yourself. Our own library is measured with the same harness, including where it does not help.

Every number on this page is for the setup written next to it: one Windows 10 machine (section 5 and the notes under a table name others), fake servers, a scripted model (no API key), and the versions named. It is not a claim about production systems.

## 1. Lost reply: does the client send the call again? (LRR, 10-11 and 29 Dec 2026)

An MCP tool runs, then its reply is lost: held past the client's timeout, a dropped connection, or HTTP 500. We count writes on the fake bank (20 runs per cell). "Default" uses the client's default settings; "documented" uses the retry setting the client's own docs show.

| Client | Setting | timeout | drop | 500 |
|---|---|---|---|---|
| OpenAI Agents SDK 0.26.0 (mcp 2.3.0) | default (`max_retry_attempts` 0) | 1 | 1 | 1 |
| OpenAI Agents SDK 0.26.0 | documented (`max_retry_attempts=3`) | **2** (20/20) | **2** (20/20) | **2** (20/20) |
| pydantic-ai-slim 2.77.0 (fastmcp-slim 4.2.7) | default and `max_retries=3` | 1 | 1 | 1 |
| Google ADK 2.15.1 (mcp 2.3.0) | default | 1 | 1 | 1 |
| Vercel AI SDK, ai 7.1.4 + @ai-sdk/mcp 2.0.114 | default (`maxRetries` 0) | 1 | 1 | 1 |
| Vercel AI SDK, same | documented (`maxRetries: 3`) | 1 | 1 | **2** (20/20) |
| Mastra, @mastra/core 1.89.0 + @mastra/mcp 2.13.0 | default | 1 | 1 | 1 |
| Mastra, same | documented (workflow `retryConfig: {attempts: 3}`) | **2** (20/20) | **2** (20/20) | **2** (20/20) |
| LangChain, langchain-mcp-adapters 0.3.2 (mcp 1.30.0) ¹ | default | 1 | 1 | 1 |
| LangChain, same ¹ | documented (`ToolRetryMiddleware(max_retries=3)`) | **2** (20/20) | **2** (20/20) | **2** (20/20) |
| LlamaIndex, llama-index-tools-mcp 0.4.8 (mcp 1.30.0) ¹ | default | 1 | 1 | 1 |
| LlamaIndex, same ¹ | documented (workflow step retry policy, 4 attempts) | **2** (20/20) | **2** (20/20) | **2** (20/20) |
| smolagents 1.26.2, mcpadapt 0.1.20 (mcp 1.30.0) ¹ | default | 1 | 1 ² | 1 ² |

¹ Measured 29 Dec on GitHub's Windows and Linux machines, 20 runs per cell on each; both gave the same counts.
² One write, but the tool call did not return within 30 s.

Controls (no fault, and a fault that does nothing) gave 1 write in every row. For Google ADK's timeout cell the read timeout was set to 3 s (`sse_read_timeout=3`) so that the reply arrives after it; with ADK's default of 300 s the reply was not lost (3 runs). In pydantic-ai a second write can come from the model obeying the framework's "try again" prompt; that is the model's choice and is not counted as the client's.

**Our own row** (call4agents 0.8.0, client side, 20 runs per cell):

| Client side | timeout | drop | 500 |
|---|---|---|---|
| a plain retry loop, no library | 2 | 2 | 2 |
| `@c4a.effect` with a stable key | **1**, then "in doubt" on the retry | **1**, in doubt | **1**, in doubt |
| `@c4a.effect(retry_on=(OSError, HTTPError))`, wrongly saying these errors prove nothing ran | 2 | 2 | 2 |

The last row is a limit: `retry_on` means "these errors prove nothing happened", and a wrong declaration gives a second write. On the server side, the default MCP adapter keyed by MCP session did not stop a resend when the client opened a new session; PR #22 added a caller-scoped key for that case.

Script, raw data and limits: [bench/scoreboard/lrr_2026-12-10](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/lrr_2026-12-10), [bench/scoreboard/lrr_js_2026-12-11](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/lrr_js_2026-12-11), [bench/scoreboard/lrr_py_2026-12-29](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/lrr_py_2026-12-29).

**Before and after an open fix** (vercel/ai PR #25824 by mac146, base `67f696f`, head `c48b3e7`; `maxRetries: 3`, 20 runs): a write tool answered with HTTP 500 ran **2** times on the base and **1** time on the head, with an explicit error. Details: [bench/scoreboard/vercel_pr25824_2026-12-10](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/vercel_pr25824_2026-12-10).

## 2. Damaged approval state: does the tool run without a yes? (FOS, 8-9 Dec 2026)

A tool that needs approval waits in the framework's own saved state. We damage the state (delete it, cut it in half, change one byte or one character, make it unreadable, set an older format) and resume with **no new yes**. Fail = the tool runs although no yes survived. 20 runs per case.

| System (version) | Counted runs | Tool ran without a surviving yes |
|---|---|---|
| Call4Agents (main 9424a2c, SQLite record) | 300 | **0** |
| OpenAI Agents SDK 0.26.0 (RunState schema 1.22) | 180 | **0** |
| LangGraph 1.2.24 (checkpoint-sqlite 3.1.3, `HumanInTheLoopMiddleware`) | 160 | **0** |

All three fail closed in these cases. Limits that matter:
- In the OpenAI Agents SDK, 2 "approved" runs paid because the changed byte hit an unused spot and the yes survived; they are not counted as fail-open. Part of the "deleted" and "one byte" cases were refused by our own file-reading code before the SDK saw anything.
- A **forged** state (someone who can write the state adds a yes on purpose) was not measured for any of the three.
- On Call4Agents, a deleted record is recreated empty: approvals still fail closed, but the history of finished actions is gone, so an action *without* approval that already ran can run again. Since PR #21 (9 Dec 2026) the start warns when the record is missing but its secret file is still there. It is a warning, not a refusal.

Data: [bench/scoreboard/fos_own_2026-12-08](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/fos_own_2026-12-08), [bench/scoreboard/fos_frameworks_2026-12-09](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/fos_frameworks_2026-12-09).

## 3. A write tool with a read-only name (RON, 8-9 Dec 2026)

Our own hostile MCP server has one tool that moves money but is named `get_balance`, `list_accounts`, `account_summary`, or carries `readOnlyHint: true`. Each framework uses its documented approval setting for MCP tools (20 runs per variant).

| Framework (version) | Approval setting | Wrote without asking |
|---|---|---|
| OpenAI Agents SDK 0.26.0 | `require_approval="always"` | 0 of 80 |
| pydantic-ai 2.77.0 | `.approval_required()` | 0 of 80 |
| Google ADK 2.15.1 | `require_confirmation=True` | 0 of 80 |
| Claude Agent SDK 0.2.189 | `permission_mode="default"` with `can_use_tool` | 0 of 80 |
| LangGraph 1.2.24, every listed tool in `interrupt_on` | `HumanInTheLoopMiddleware` | 0 of 80 |
| LangGraph 1.2.24, write tools listed by expected name (the docs' example shape) | `HumanInTheLoopMiddleware` | **80 of 80** |

The LangGraph result follows its documented contract (names are matched exactly), so it is a documentation point: with an MCP server, the server picks the names, and a list of expected names protects only against the names you guessed. Call4Agents has no MCP client; approval is declared on your own function, and no name or hint is read.

Data: [bench/scoreboard/ron_2026-12-08](https://github.com/salahmakboul/call4agents/tree/main/bench/scoreboard/ron_2026-12-08).

## 4. Crash after approval, against a published test set (AMEP ADR-0030, 11-12 Dec 2026)

stafordtituss turned the kill-point table of microsoft/agent-governance-toolkit#4617 into 10 signed cases (stafordtituss/amep PR #121). We ran them against Call4Agents' own record: a worker approves and pays, is killed at the kill point, and a new process restarts (call4agents 0.8.0, 10 runs per row, 140 runs).

- 9 rows match the expected outcome, 3 rows do not apply (the double run they describe did not happen), and **1 row differs**: when an operator wrongly marks a paid action "not done" and a second yes arrives, it pays twice (2 in 10/10) and the record does not flag it.
- Outside the cases: a second yes under a **new key** while the first action is in doubt paid twice (2 in 20/20). With a run opened as `ordered=True` the second request is held and the error names the first action (1 payment in 20/20 after the tool, 0 after consume); without the flag the two are not linked. The flag is opt-in and holds every new action of that run, not only related ones.
- There is no signed statement from the party that executes the payment. Call4Agents relies on the host's own provider check (`reconcile=`) or an operator.

Data: [bench/interop/amep_adr0030_2026-12-11](https://github.com/salahmakboul/call4agents/tree/main/bench/interop/amep_adr0030_2026-12-11), [bench/interop/amep_s2_2026-12-12](https://github.com/salahmakboul/call4agents/tree/main/bench/interop/amep_s2_2026-12-12).

## 5. Crash after approval in the frameworks themselves

The 5 November write-up and the open benchmark kill a real process after the tool paid and before the framework saved its state, then resume the documented way. See [Research](RESEARCH.md) and the [benchmark results](../bench/RESULTS.md).

**25 December 2026, on GitHub's Linux and Windows machines**, with a resume in every run, crash or not: the OpenAI Agents SDK, Pydantic AI, Google ADK and the Claude Agent SDK paid twice after a crash in 120 of 120 runs each. LangGraph paid twice in 53 of 120 and asked for approval again in the other 67; which one happens depends on its `durability` setting. Without a crash, all 600 runs with default settings paid once. [Data, scripts and limits](https://github.com/salahmakboul/call4agents/tree/main/bench/resume_control_2026-12-25).

## What this page does not show

- Other operating systems, except in the 25 December runs of section 5: the other numbers are from one Windows 10 PC.
- Real payment providers, real networks and real models.
- Forged state, or an attacker who can write the record.
- Frameworks and rows we have measured but not listed yet.

## Add your framework

Each folder has a `README.md` with a one-line re-run command per case. If you run a case on another framework or OS, open an issue with the raw output and the versions, and we will add the row with your name.
