# Before/after on an open MCP resend fix: vercel/ai PR #25824, 10 Dec 2026

**Commits measured:** vercel/ai #25824 (mac146): base `67f696f`, head `c48b3e7`.

**Setup:**
- **Server:** `fake_mcp_server.py`, a local streamable-HTTP server. `transfer_money` appends one ledger line per
  execution. `get_balance` has `readOnlyHint: true` and appends one "read" line.
- **Faults, all after the effect:** a reply held past the client timeout (`delay`), a dropped connection (`drop`),
  or HTTP 500. The server faults only its first call.
- **Machine:** Windows 10, Node 24. No model.
- **Build:** `@ai-sdk/mcp` bundled with esbuild from `packages/mcp`, `provider` and `provider-utils` of the same
  checkout (`build_vercel_mcp.mjs`), not the repo's pnpm build. Runner: `run_vercel.mjs`, `maxRetries: 3`, 1 s
  timeout, 20 runs per cell.

## Results (executions per run; for this setup only)

| tool | fault | base | head |
|---|---|---|---|
| transfer_money | none | 1 (20/20) | 1 (20/20) |
| transfer_money | delay | 1 (20/20), aborted | 1 (20/20) |
| transfer_money | drop | 1 (20/20), fetch failed | 1 (20/20) |
| transfer_money | http500 | **2 (20/20)** | **1 (20/20)**, explicit error |
| get_balance | http500 | 2 in 19/20 runs | 2 (20/20), still retried as the PR says |
| get_balance | none, delay, drop | 1 | 1 |

## Limits
- One machine, a fake server, and the fault injected at one point.
- The timeout and dropped-connection paths were not retried by the base either, so the PR's narrowing of
  network-error retries was not exercised.

Posted on the PR (10 Dec): vercel/ai #25824, issuecomment-7590490077.

Raw data: `results_vercel_*.jsonl` and the ledgers in `raw/`.
