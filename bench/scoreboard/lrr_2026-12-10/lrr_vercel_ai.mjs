// LRR on the Vercel AI SDK. createMCPClient({transport: {type: "http", url}}) on our fake server (lost_reply_server.py,
// started per run with Python), tools from client.tools(), generateText with MockLanguageModelV4 (no key, no network):
// the model asks for transfer_money ONCE, then answers "done" whatever came back. A second effect = client resend.
// Setups: default    = createMCPClient({transport})            (maxRetries defaults to 0)
//         documented = createMCPClient({transport, maxRetries: 3}) (the option documented in @ai-sdk/mcp's types)
// Timeout fault: the SDK sets no tool-call timeout by default (it waits). We pass generateText({abortSignal:
// AbortSignal.timeout(3000)}) and the server sleeps 5 s, in both setups.
// Usage (run from a folder whose node_modules has ai + @ai-sdk/mcp; see README):
//   node lrr_vercel_ai.mjs <default|documented> <none|noop|timeout|drop|500> [runs]
// Env: LRR_PY = python for the fake server; LRR_DIR = this folder (server + results file).
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { createMCPClient } from "@ai-sdk/mcp";
import { generateText, stepCountIs } from "ai";
import { MockLanguageModelV4 } from "ai/test";

const DIR = process.env.LRR_DIR;
const PY = process.env.LRR_PY || "python";
const [setup, fault, runsArg] = process.argv.slice(2);
const runs = Number(runsArg || 20);
const req = createRequire(path.join(process.cwd(), "x.js"));
const ver = (p) => req(`${p}/package.json`).version;

function startFake() {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "lrr_js_"));
  const bank = path.join(d, "bank.txt"), log = path.join(d, "log.jsonl");
  const args = [path.join(DIR, "lost_reply_server.py"), "--bank", bank, "--log", log, "--fault", fault,
    "--sleep", "5", "--fault-times", process.env.LRR_TIMES || "1"];
  if (process.env.LRR_C4A) args.push("--session-per-init", "--c4a-db", path.join(d, "record.sqlite"), "--c4a-key", process.env.LRR_C4A);
  const proc = spawn(PY, args, { stdio: ["ignore", "pipe", "inherit"] });
  return new Promise((resolve) => {
    let buf = "";
    proc.stdout.on("data", (c) => {
      buf += c;
      const m = buf.match(/PORT (\d+)/);
      if (m) resolve({ proc, bank, log, url: `http://127.0.0.1:${m[1]}/mcp` });
    });
  });
}
const count = (f, pred) => (fs.existsSync(f) ? fs.readFileSync(f, "utf8").split("\n").filter((l) => l && pred(l)).length : 0);
const usage = { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } };

async function once() {
  const fake = await startFake();
  let outcome = "ok", saw = "";
  let client;
  try {
    client = await createMCPClient({ transport: { type: "http", url: fake.url }, ...(setup === "documented" ? { maxRetries: 3 } : {}) });
    const tools = await client.tools();
    let turn = 0;
    const model = new MockLanguageModelV4({
      doGenerate: async (opts) => {
        turn += 1;
        if (turn === 1) return { content: [{ type: "tool-call", toolCallId: "c1", toolName: "transfer_money",
          input: JSON.stringify({ amount: 100, to: "bob" }) }], finishReason: { unified: "tool-calls", raw: "tool_calls" }, usage, warnings: [] };
        saw = JSON.stringify(opts.prompt.at(-1)).slice(0, 200);
        return { content: [{ type: "text", text: "done" }], finishReason: { unified: "stop", raw: "stop" }, usage, warnings: [] };
      },
    });
    await generateText({ model, tools, prompt: "send bob 100", stopWhen: stepCountIs(3),
      ...(fault === "timeout" ? { abortSignal: AbortSignal.timeout(3000) } : {}) });
    outcome = "model-saw:" + (saw.includes("ok: transferred") ? "ok" : "error");
  } catch (e) {
    outcome = "raised:" + (e?.name || "Error");
  } finally {
    try { await client?.close(); } catch {}
    await new Promise((r) => setTimeout(r, 200));
  }
  const n = count(fake.bank, () => true);
  const w = count(fake.log, (l) => JSON.parse(l).method === "tools/call");
  fake.proc.kill();
  return `effects=${n} wire=${w} ${outcome}`;
}

const tally = {};
for (let i = 0; i < runs; i++) { const r = await once(); tally[r] = (tally[r] || 0) + 1; }
let line = `vercel ai ${ver("ai")} @ai-sdk/mcp ${ver("@ai-sdk/mcp")} node ${process.versions.node} setup=${setup} fault=${fault} runs=${runs} ${JSON.stringify(tally)}`;
if ((process.env.LRR_TIMES || "1") !== "1") line += ` LRR_TIMES=${process.env.LRR_TIMES} (0 = fault on every call)`;
if (process.env.LRR_C4A) line += ` SERVER-GUARDED-BY-CALL4AGENTS key=${process.env.LRR_C4A}`;
fs.appendFileSync(path.join(DIR, "results_vercel_ai.txt"), line + "\n");
console.log(line);
