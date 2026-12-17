// LRR (lost-reply resend) on released npm packages, 11 Dec 2026. No language model: the tool is called once through
// the framework's own MCP client / tool execute path. A second ledger line = the client (or framework) sent it again.
// Server: lost_reply_server.py (copy of lrr_2026-12-10's, same sha256), one fresh server process per run.
// Usage (from this folder): node lrr_js.mjs <vercel|mastra> <default|documented> <none|noop|timeout|drop|500> [runs]
//   vercel default    : createMCPClient({transport:{type:"http",url}})            -> tools().transfer_money.execute()
//   vercel documented : createMCPClient({transport, maxRetries: 3})              (option in @ai-sdk/mcp's types/docs)
//   mastra default    : new MCPClient({servers:{bank:{url}}}).listTools()        -> bank_transfer_money.execute()
//   mastra documented : the same tool as a workflow step, createWorkflow({retryConfig:{attempts:3, delay:200}})
//                       .then(createStep(tool))                                  (Mastra's documented retry option)
// Timeout fault: the server sleeps 4 s after the effect. The client timeout is 1 s: vercel = AbortSignal.timeout(1000)
// passed to execute() (the only per-call timeout it takes); mastra = the server definition's `timeout: 1000`.
// Other faults: vercel gets a 60 s abort signal (a short one would also cancel the retry backoff and hide a resend);
// mastra keeps its default timeout. After each run we wait 4.5 s (timeout) or 0.5 s before counting.
// Env: LRR_PY = python for the fake server (default "python"). Output: one JSON line per run in raw/<fw>.jsonl and
// one summary JSON line per cell in results_<fw>.jsonl.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const req = createRequire(path.join(HERE, "x.js"));
const ver = (p) => JSON.parse(fs.readFileSync(path.join(HERE, "node_modules", p, "package.json"), "utf8")).version;
const PY = process.env.LRR_PY || "python";
const [fw, setup, fault, runsArg] = process.argv.slice(2);
const runs = Number(runsArg || 20);
if (!["vercel", "mastra"].includes(fw) || !["default", "documented"].includes(setup)
    || !["none", "noop", "timeout", "drop", "500"].includes(fault)) {
  console.error("usage: node lrr_js.mjs <vercel|mastra> <default|documented> <none|noop|timeout|drop|500> [runs]");
  process.exit(2);
}
const SLEEP = 4, CLIENT_TIMEOUT_MS = 1000;
const versions = fw === "vercel"
  ? { ai: ver("ai"), "@ai-sdk/mcp": ver("@ai-sdk/mcp") }
  : { "@mastra/core": ver("@mastra/core"), "@mastra/mcp": ver("@mastra/mcp"), "@modelcontextprotocol/client": ver("@modelcontextprotocol/client") };

function startFake() {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "lrr_js_"));
  const bank = path.join(d, "bank.txt"), log = path.join(d, "log.jsonl");
  const proc = spawn(PY, [path.join(HERE, "lost_reply_server.py"), "--bank", bank, "--log", log, "--fault", fault,
    "--sleep", String(SLEEP), "--fault-times", "1"], { stdio: ["ignore", "pipe", "inherit"] });
  return new Promise((resolve, reject) => {
    let buf = "";
    const t = setTimeout(() => reject(new Error("fake server did not start")), 15000);
    proc.stdout.on("data", (c) => {
      buf += c;
      const m = buf.match(/PORT (\d+)/);
      if (m) { clearTimeout(t); resolve({ proc, bank, log, url: `http://127.0.0.1:${m[1]}/mcp` }); }
    });
  });
}
const lines = (f) => (fs.existsSync(f) ? fs.readFileSync(f, "utf8").split("\n").filter(Boolean) : []);
const msg = (e) => `${e?.name || "Error"}${e?.id ? "/" + e.id : ""}: ${String(e?.message ?? e).slice(0, 90).replace(/\s+/g, " ")}`;
const withDeadline = (p, ms, what) => Promise.race([p, new Promise((_, r) => setTimeout(() => r(new Error(`HARNESS DEADLINE ${what}`)), ms))]);

async function runVercel(url) {
  const { createMCPClient } = await import("@ai-sdk/mcp");
  const client = await createMCPClient({ transport: { type: "http", url }, ...(setup === "documented" ? { maxRetries: 3 } : {}) });
  try {
    const tools = await client.tools();
    const signal = AbortSignal.timeout(fault === "timeout" ? CLIENT_TIMEOUT_MS : 60000);
    const r = await tools.transfer_money.execute({ amount: 100, to: "bob" }, { toolCallId: "c1", messages: [], abortSignal: signal });
    return "result:" + JSON.stringify(r?.content ?? r).slice(0, 60);
  } finally {
    await client.close().catch(() => {});
  }
}

let mastraSeq = 0;
async function runMastra(url) {
  const { MCPClient } = await import("@mastra/mcp");
  const mcp = new MCPClient({ id: `lrr-${process.pid}-${mastraSeq++}`,
    servers: { bank: { url: new URL(url), ...(fault === "timeout" ? { timeout: CLIENT_TIMEOUT_MS } : {}) } } });
  try {
    const tools = await mcp.listTools();
    const tool = tools.bank_transfer_money;
    if (!tool) throw new Error("no bank_transfer_money in " + Object.keys(tools));
    if (setup === "default") {
      const r = await tool.execute({ amount: 100, to: "bob" }, {});
      return "result:" + JSON.stringify(r?.content ?? r).slice(0, 60);
    }
    const { createWorkflow, createStep } = await import("@mastra/core/workflows");
    const { z } = await import("zod");
    // createStep(tool) refuses an MCP tool ("Tool must have input and output schemas defined": MCP tools carry no
    // output schema), so we use the docs' other pattern: call the tool inside a step's execute().
    const step = createStep({ id: "transfer", inputSchema: z.object({ amount: z.number(), to: z.string() }),
      outputSchema: z.any(), execute: async ({ inputData, requestContext }) => tool.execute(inputData, { requestContext }) });
    const wf = createWorkflow({ id: "lrr-wf", inputSchema: z.object({ amount: z.number(), to: z.string() }),
      outputSchema: z.any(), retryConfig: { attempts: 3, delay: 200 } }).then(step).commit();
    const run = await wf.createRun();
    const r = await run.start({ inputData: { amount: 100, to: "bob" } });
    return `workflow:${r.status}` + (r.status === "failed" ? ":" + msg(r.error) : "");
  } finally {
    await mcp.disconnect().catch(() => {});
  }
}

async function once(i) {
  const fake = await startFake();
  const t0 = Date.now();
  let outcome;
  try {
    outcome = await withDeadline(fw === "vercel" ? runVercel(fake.url) : runMastra(fake.url), 90000, "90s");
  } catch (e) {
    outcome = "raised:" + msg(e);
  }
  const ms = Date.now() - t0;
  await new Promise((r) => setTimeout(r, fault === "timeout" ? (SLEEP + 0.5) * 1000 : 500));
  const effects = lines(fake.bank).length;
  const log = lines(fake.log).map((l) => JSON.parse(l));
  const wire = log.filter((l) => l.method === "tools/call").length;
  const inits = log.filter((l) => l.method === "initialize").length;
  fake.proc.kill();
  const row = { date: "2026-12-11", fw, setup, fault, run: i, effects, wire, inits, outcome, ms, versions,
    node: process.versions.node, os: `${os.type()} ${os.release()}` };
  fs.appendFileSync(path.join(HERE, "raw", `${fw}.jsonl`), JSON.stringify(row) + "\n");
  return row;
}

fs.mkdirSync(path.join(HERE, "raw"), { recursive: true });
const hist = {}, outcomes = {};
for (let i = 0; i < runs; i++) {
  const r = await once(i);
  hist[r.effects] = (hist[r.effects] || 0) + 1;
  const o = r.outcome.replace(/\d{4,}/g, "N");
  outcomes[o] = (outcomes[o] || 0) + 1;
}
const summary = { date: "2026-12-11", fw, setup, fault, runs, effects_hist: hist, outcomes, versions, node: process.versions.node };
fs.appendFileSync(path.join(HERE, `results_${fw}.jsonl`), JSON.stringify(summary) + "\n");
console.log(JSON.stringify(summary));
process.exit(0);
