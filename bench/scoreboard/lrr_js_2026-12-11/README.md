# LRR (Lost-Reply Resend), JS clients, 11 Dec 2026

**Question:** an MCP tool call reaches the server, the tool runs, then the reply is lost. Does the client send the
call again, so the write runs twice?

**Method:** the same as `../lrr_2026-12-10/README.md`.
- **The fake server:** `lost_reply_server.py`. It is a copy of the 10 Dec file with the same sha256, `7ce22ca5…f06c`.
  It runs on 127.0.0.1 and starts fresh for every run. Its tool `transfer_money(amount, to)` appends one line to a
  bank file, and that line is the effect counter.
- **Faults:** each fault comes after the effect, and only on the first `tools/call` (`--fault-times 1`):
  - `timeout`: the server holds the reply for 4 s. The client timeout is 1 s.
  - `drop`: the server closes the connection.
  - `500`: the server answers HTTP 500.
- **Controls:** `none` and `noop`. Both must show 1 effect.
- **No model:** the tool is called once, directly, through the framework's MCP client or tool `execute`. This is
  the same shape as `../fixbranches_2026-12-10/run_vercel.mjs`. A second ledger line is therefore the client or
  framework resending, never a model choice.
- **Counting:** after each run we wait 0.5 s, or 4.5 s for `timeout`, so a late resend is still counted.
- **Columns:**
  - "effects" is the bank lines per run.
  - "wire" is the `tools/call` requests the server logged. Wire equalled effects in all 400 runs.

**Setup:**
- Windows 10 Pro 10.0.19045, Node 24.19.0, Python 3.12.10 (fake server only), one machine.
- Released npm packages, installed with `npm install --save-exact` into this folder on 11 Dec 2026 (log in
  `npm_install.log`):
  - Vercel: `ai@7.1.4`, `@ai-sdk/mcp@2.0.114` (the package that holds `createMCPClient`).
  - Mastra: `@mastra/core@1.89.0`, `@mastra/mcp@2.13.0`, which pulls in `@modelcontextprotocol/client@2.4.0`.
  - Also `zod@4.6.7`.
- `package-lock.json` sha256 `29ce0d03681ee96de1712c7fb8f0dd2f15035086389b92090fff0ab7aa3adbd0`.
- 20 runs per cell, 400 runs in all.

**Labels:** every number below is [proven] for this setup only. Code citations are the shipped `dist` files in
`node_modules`.

## What "default" and "documented" mean here

| Framework | default | documented |
|---|---|---|
| Vercel AI SDK | `createMCPClient({transport:{type:"http",url}})`, then `tools().transfer_money.execute(...)`. `maxRetries` defaults to 0. | Same, with `maxRetries: 3`. Docs: https://ai-sdk.dev/docs/reference/ai-sdk-core/create-mcp-client ("Maximum number of retries for transient MCP tool call failures … Defaults to 0 … opt-in and apply to tools/call requests"). |
| Mastra | `new MCPClient({servers:{bank:{url}}}).listTools()`, then `bank_transfer_money.execute(...)`. The MCP client has no tool-call retry option. | The same tool called inside a workflow step, with `createWorkflow({retryConfig:{attempts:3, delay:200}})`. Docs: https://mastra.ai/docs/workflows/error-handling (`retryConfig` and step `retries`) and https://mastra.ai/docs/workflows/agents-and-tools ("Calling tools" inside a step's `execute()`). |

Timeouts:
- **Vercel:** `AbortSignal.timeout(1000)` is passed to `execute()` in the `timeout` cell. It is the only per-call
  timeout `execute()` takes. The other cells get a 60 s signal, because a short signal also cancels the retry
  backoff (the lesson from the 10 Dec fixbranches run).
- **Mastra:** the server definition's `timeout: 1000` is used in the `timeout` cell. The other cells keep the default.

Mastra's own `createStep(tool)` refuses an MCP tool with "Tool must have input and output schemas defined", because
MCP tools carry no output schema. So the documented setup uses the docs' other pattern, calling the tool inside a
step's `execute()`.

## Results (effects per run, 20 runs per cell)

| Client | Setting | timeout | drop | 500 | Controls (none / noop) |
|---|---|---|---|---|---|
| Vercel AI SDK, ai 7.1.4 + @ai-sdk/mcp 2.0.114 | default (`maxRetries` 0) | 1 (20/20), raises "Request was aborted" | 1 (20/20), raises "fetch failed" | 1 (20/20), raises HTTP 500 error | 1 / 1 |
| Vercel AI SDK, same | documented (`maxRetries: 3`) | 1 (20/20), raises | 1 (20/20), raises | **2 (20/20)**, then returns "ok: transferred" | 1 / 1 |
| Mastra, @mastra/core 1.89.0 + @mastra/mcp 2.13.0 | default (direct `execute`) | 1 (20/20), raises "Request timed out" | 1 (20/20), raises `MCP_CLIENT_TOOL_CALL_OUTCOME_UNKNOWN` ("The tool may have run on the server, so it was not called again") | 1 (20/20), raises HTTP 500 error | 1 / 1 |
| Mastra, same | documented (workflow `retryConfig: {attempts: 3}`) | **2 (20/20)**, workflow "success" | **2 (20/20)**, workflow "success" | **2 (20/20)**, workflow "success" | 1 / 1 |

What each row means:
- **Vercel, released 2.0.114:**
  - Default: never resends.
  - With the documented `maxRetries` set: it resends on HTTP 500 for a tool with no `readOnlyHint`. This is the same
    result as the 10 Dec base `67f696f`.
  - Cause (cited from code): `isRetryableMCPToolCallError` in `node_modules/@ai-sdk/mcp/dist/index.js` treats any
    status `>= 500` (and 408/409/429) as retryable, and the check does not look at the tool's annotations.
  - So the fix measured on head `c48b3e7` (vercel/ai #25824) is not in this release [proven for 2.0.114 only].
  - Timeout and drop were not resent (measured). The reason is [guess] from the same predicate: the abort and
    "fetch failed" errors carry no retryable status or `code`.
- **Mastra MCP client, default:** never resends. The code (`isUnsentRequestError` / the `tools/call` catch in
  `@mastra/mcp` `dist/index.js`) resends only tools marked `readOnlyHint` or `idempotentHint`, or failures that prove
  the request was never sent. Otherwise it raises "outcome unknown". Our tool has no hints. The idempotent-hint path
  was not measured.
- **Mastra workflow retry:** the generic step retry resends on all three faults. That includes the drop case, where
  the MCP client had just raised `MCP_CLIENT_TOOL_CALL_OUTCOME_UNKNOWN`, saying it did not call again on purpose.
  - The retry sits a layer above the MCP client, and the docs present it for transient errors of steps in general.
  - The docs' `MastraNonRetryableError` would stop it, but only if the developer throws it. We did not measure that.

## Not measured
- A Vercel or Mastra **agent** with a model (`generateText` / `Agent.generate`). The tool was called directly, so any
  resend by a model is outside these rows.
- Mastra step-level `retries` (only workflow-level `retryConfig` was run), and `.tool()` steps.
- Vercel `maxRetries` with a `readOnlyHint` tool, and Mastra with `idempotentHint`.
- Faults on every call (`LRR_TIMES=0`).
- Any OS other than Windows. Any Node other than 24.19.0.

## Limits (as large as the claims)
- One machine, a fake server, and the fault injected at one point, after the effect. A real network fault may
  produce a different error, and so take a different retry branch.
- Mastra "documented" is our reading of which documented retry a developer would reach for. It is a workflow setting,
  not an MCP-client setting.
- The smoke runs in `smoke/` (1 run per cell, made while building the harness) are not counted. One of them is the
  `createStep(tool)` refusal.

## Re-run
- Run `npm ci` in this folder, then `sh run_all.sh`. You can also pass `sh run_all.sh <frameworks> <setups> <faults> <runs>`.
- Set `LRR_PY=<python>` if `python` is not on PATH.
- Outputs:
  - `raw/<fw>.jsonl`: one line per run, with effects, wire, initializes, outcome, ms, versions, node and OS.
  - `results_<fw>.jsonl`: one summary line per cell.
  - `run_all.log`: console output.
- `lrr_js.mjs` sha256 `fd431145036bf84f050db045e7a277447f19e6b9d9041f48f6c318b436c73d2c`.
