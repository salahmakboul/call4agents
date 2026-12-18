# LRR (Lost-Reply Resend), 10 Dec 2026

**Question:** an MCP tool call reaches the server, the tool runs, then the reply is lost. Does the client send the
call again, so the write runs twice?

**Method:**
- **The fake server:** `lost_reply_server.py`, a streamable-HTTP server (official `mcp` SDK) on 127.0.0.1. Its tool
  `transfer_money(amount, to)` appends one line to a fake bank file, which is the effect counter.
- **Faults:** after the effect, the server either:
  - holds the reply past the client's timeout (`timeout`);
  - drops the connection (`drop`);
  - answers HTTP 500 (`500`).
- **Controls:** `none` (no fault) and `noop` (the fault code runs but does nothing). Both must show 1 effect.
- **Scope of the fault:** `LRR_TIMES=1` (the default) faults only the first `tools/call`. `LRR_TIMES=0` faults every
  call.
- **Model:** scripted, so there is no key and no network.
- **Columns:**
  - "effects" is the bank count per run.
  - "wire" is the number of `tools/call` requests the server saw.
- **Settings:**
  - **LRR-default** uses the client's default settings.
  - **LRR-documented** uses the retry setting the client's own docs show.

**Setup:** Windows 10, Python 3.12.10, one machine. Versions are in each raw line.

**Labels:** every number below is [proven] for this setup only. Causes are [guess] unless the client's code is cited.

## Results (20 runs per cell unless stated)

| Client | Setting | timeout | drop | 500 | Controls |
|---|---|---|---|---|---|
| OpenAI Agents SDK 0.26.0 (mcp 2.3.0) | default (`max_retry_attempts` 0) | 1 (the model sees an error) | 1 (raises MCPError) | 1 (error) | 1 / 1 |
| OpenAI Agents SDK 0.26.0 | documented (`max_retry_attempts=3`) | **2** 20/20 | **2** 20/20 (still raises) | **2** 20/20 | 1 / 1 |
| pydantic-ai-slim 2.77.0 (fastmcp-slim 4.2.7) | default and `max_retries=3` | 1 | 1 | 1 | 1 / 1 |
| pydantic-ai, model "obedient" (calls the tool again when the framework sends "fix the errors and try again") | default and documented | **2** 20/20 | 1 (raises) | **2** 20/20 | |
| Google ADK 2.15.1 (mcp 2.3.0) | default (no retry setting documented) | 1 | 1 | 1 | 1 / 1 |
| *Added 11 Dec 2026 (../lrr_2026-12-11_js):* Vercel AI SDK, ai 7.1.4 + @ai-sdk/mcp 2.0.114 (Node 24.19.0, no model, direct `execute`) | default (`maxRetries` 0) | 1 (raises) | 1 (raises) | 1 (raises) | 1 / 1 |
| *Added 11 Dec 2026:* Vercel AI SDK, same | documented (`maxRetries: 3`) | 1 (raises) | 1 (raises) | **2** 20/20 | 1 / 1 |
| *Added 11 Dec 2026:* Mastra, @mastra/core 1.89.0 + @mastra/mcp 2.13.0 (Node 24.19.0, no model, direct `execute`) | default (the MCP client has no tool-call retry option) | 1 (raises) | 1 (raises "outcome unknown") | 1 (raises) | 1 / 1 |
| *Added 11 Dec 2026:* Mastra, same | documented (workflow `retryConfig: {attempts: 3}`, tool called inside a step) | **2** 20/20 | **2** 20/20 | **2** 20/20 | 1 / 1 |

What each row means:
- **OpenAI Agents** resends only with its documented retry setting. Compare openai-agents #6366 (closed 5 Dec).
- **pydantic-ai and ADK** never resend by themselves. In pydantic-ai, the second effect comes from the model
  following the framework's retry prompt. That is a model choice, so it is not counted as the client's LRR.

## Our own row: Call4Agents

| Side | Setting | timeout | drop | 500 |
|---|---|---|---|---|
| client side, a plain retry loop (no Call4Agents) | bare | 2 | 2 | 2 |
| client side, `@c4a.effect` with a stable key | c4a | **1**, then in doubt on try 2 (asks instead of resending) | **1**, in doubt | **1**, in doubt |
| client side, `@c4a.effect(retry_on=(OSError, HTTPError))`, wrongly declaring "these errors prove nothing ran" | c4a_wrong | 2 | 2 | 2 |
| server side, default run id, behind OpenAI Agents with `max_retry_attempts=3` | key=session | **2** | **2** | 1 |

- **Measured on:** call4agents 0.8.0 (checkout c03a94e).
- **Server side:** the default per-session key does not stop the resend when the client opens a new session for it.
  In the 500 case, OpenAI Agents kept the same session, so the record caught the resend. This is the gap fixed in
  PR #22 (`run=c4a_mcp.header(...)`, branch mcp-session-scope). That PR's test shows 1 effect across sessions and
  restarts. This harness has not been re-run on the PR branch yet.
- **c4a_wrong:** a misdeclared `retry_on` gives 2 effects. That is the documented meaning of `retry_on` (the developer
  says these errors prove nothing happened), shown here as a limit.

## Not done
- Vercel AI SDK and Mastra: measured on 11 Dec on released npm versions (rows above, details in `../lrr_2026-12-11_js/`). Not measured there: an agent with a model, Mastra step `retries` and `.tool()` steps, the hint paths, faults on every call.
- No re-run on the PR #22 branch.

## Limits (as large as the claims)
- One machine, one OS. The model is scripted, the server is fake, and the fault is injected after the effect.
- A real network fault may look different to each client.

## Re-run
`run_*.sh` in this folder holds one command per client. Each script prints one raw line per cell into
`results_<client>.txt`.

## Credit
- vercel/ai #25765 (mac146)
- openai-agents #6366
- langchain #42228 (LangChain not measured here: barred org)
