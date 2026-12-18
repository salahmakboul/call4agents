// Effects per run for @ai-sdk/mcp createMCPClient({ maxRetries: 3 }) against fake_mcp_server.py, 10 Dec 2026.
// Shape: the issue's own reproduction (vercel/ai #25765): tools() then execute() once, no model, HTTP transport.
// Usage: node run_vercel.mjs <path to built @ai-sdk/mcp index.mjs> <label> <fault> <tool> <N> [timeoutMs]
//   fault: none | delay | drop | http500   tool: transfer_money | get_balance
// The fake server is started per cell by this script (python fake_mcp_server.py) on 127.0.0.1.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";

const [pkg, label, fault, tool, nStr, tmo] = process.argv.slice(2);
const N = Number(nStr);
const timeoutMs = Number(tmo ?? 1000);
const here = path.dirname(fileURLToPath(import.meta.url));
const { createMCPClient } = await import(pathToFileURL(pkg).href);

const bank = path.join(here, "raw", `bank_vercel_${label}_${fault}_${tool}.txt`);
fs.mkdirSync(path.dirname(bank), { recursive: true });
fs.writeFileSync(bank, "");
const port = 18800 + Math.floor(Math.random() * 900);
const srv = spawn("python", [path.join(here, "fake_mcp_server.py"), String(port), fault, bank, "3"], { stdio: ["ignore", "pipe", "inherit"] });
await new Promise((r) => srv.stdout.once("data", r));

const counts = [];
const outcomes = {};
for (let i = 0; i < N; i++) {
  const runId = `${label}-${fault}-${tool}-${i}`;
  const client = await createMCPClient({ transport: { type: "http", url: `http://127.0.0.1:${port}/mcp` }, maxRetries: 3 });
  const tools = await client.tools();
  const args = tool === "transfer_money" ? { run_id: runId, amount: 100 } : { run_id: runId };
  let outcome;
  try {
    // The caller's timeout: an AbortSignal is the only timeout execute() accepts. It is short (timeoutMs) only in
    // the delay mode. In the other modes it is 60 s: a 1 s abort also cancels the retry backoff wait and would
    // hide a resend (seen in the first smoke run: "Delay was aborted", 1 effect).
    const signal = AbortSignal.timeout(fault === "delay" ? timeoutMs : 60000);
    await tools[tool].execute(args, { toolCallId: `call_${i}`, messages: [], abortSignal: signal });
    outcome = "result";
  } catch (e) {
    outcome = "raised:" + String(e?.message ?? e).slice(0, 70).replace(/\s+/g, " ");
  }
  await client.close().catch(() => {});
  if (fault === "delay") await new Promise((r) => setTimeout(r, 3300)); // let the late answer finish; no new call may arrive
  else await new Promise((r) => setTimeout(r, 300));
  const effects = fs.readFileSync(bank, "utf8").split("\n").filter((l) => l.startsWith(runId + "\t")).length;
  counts.push(effects);
  outcomes[outcome] = (outcomes[outcome] ?? 0) + 1;
}
srv.kill();
const hist = {};
for (const c of counts) hist[c] = (hist[c] ?? 0) + 1;
console.log(JSON.stringify({ framework: "vercel-ai @ai-sdk/mcp", label, fault, tool, N, maxRetries: 3, timeoutMs, effects_hist: hist, total_effects: counts.reduce((a, b) => a + b, 0), outcomes }));
