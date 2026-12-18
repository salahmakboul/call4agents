// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Salah Eddine Makboul
//
// One run record, two kits: a "yes" signed by one kit is spent by the other, and a finished call recorded
// by one kit is replayed (not run again) by the other. Skipped without Python (C4A_REQUIRE_PYTHON=1: failure).

import assert from "node:assert/strict";
import { hostname } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { c4a, needPython, runPython, tempDir } from "./helpers.mjs";

const SECRET = "xlang-secret-0000";
const PY = `
import json, sys
import call4agents as c4a
from call4agents import owner
path, step = sys.argv[1], sys.argv[2]
c4a.init(path, secret=b"${SECRET}")
ran = []
def pay(to, amount):
    ran.append(1)
    return {"paid": amount, "by": "python"}
pay = c4a.effect(pay, name="xlang.pay", approval=True)
with c4a.run("run-\\u00fc"):
    if step == "approve":
        c4a.approve("xlang.pay", to="bob", amount=10.5)
        print(json.dumps({"ok": True}))
    elif step == "host":
        print(json.dumps({"host": owner.me()["host"]}))
    elif step == "approve_short":
        c4a.approve("xlang.pay", ttl=0.2, to="bob", amount=10.5)
        print(json.dumps({"ok": True}))
    elif step == "approve_version":
        c4a.Ledger(path, b"${SECRET}").record_approval("run-\u00fc", "xlang.pay", {"to": "bob", "amount": 10.5}, version="2")
        print(json.dumps({"ok": True}))
    elif step == "approve_whole_now":
        # the clock reads so that now + the default ttl is a whole number of seconds (K43 CI flake, 16 Dec)
        import time as T
        import call4agents.ledger as L
        base = float(int(T.time()) + 1000)
        T.time = lambda: base - L.DEFAULT_YES_TTL
        c4a.approve("xlang.pay", to="bob", amount=10.5)
        row = c4a.Ledger(path, b"${SECRET}").latest("approval", "run-\\u00fc\\x00xlang.pay")
        print(json.dumps({"exp": row["payload"]["exp"]}))
    elif step == "approve_whole_old":
        # a row as Python wrote it before 0.9's fix: the expiry a whole number, signed as 1765912345.0
        import time as T
        lg = c4a.Ledger(path, b"${SECRET}")
        args = {"to": "bob", "amount": 10.5}
        exp = float(int(T.time()) + 3600)
        mac = lg.sign("xlang.pay", args, bound={"exp": exp})
        lg.append("run-\\u00fc", "approval", "run-\\u00fc\\x00xlang.pay", {"mac": mac, "args": args, "exp": exp})
        print(json.dumps({"exp": exp}))
    elif step == "stop":
        print(json.dumps({"stop": c4a.stop(by="alice", reason="Stop pressed")["seq"]}))
    elif step == "reopen":
        print(json.dumps({"reopen": c4a.reopen()}))
    else:
        try:
            print(json.dumps({"result": pay(to="bob", amount=10.5), "ran": len(ran)}))
        except c4a.ApprovalRequired:
            print(json.dumps({"error": "ApprovalRequired", "ran": len(ran)}))
        except c4a.EffectInDoubt:
            print(json.dumps({"error": "EffectInDoubt", "ran": len(ran)}))
`;

function jsPay(ran) {
  return c4a.effect(async ({ to, amount }) => {
    ran.push(to);
    return { paid: amount, by: "javascript" };
  }, { name: "xlang.pay", approval: true });
}

test("X2 a yes signed by Python is spent by JavaScript, once; Python then replays the JavaScript result", async (t) => {
  const exe = needPython(t);
  if (!exe) return;
  const path = join(tempDir(), "rec.sqlite");
  assert.deepEqual(JSON.parse(runPython(exe, PY, [path, "approve"])), { ok: true });
  c4a.init({ path, secret: SECRET });
  const ran = [];
  const pay = jsPay(ran);
  const r = await c4a.run("run-ü", () => pay({ to: "bob", amount: 10.5 }));
  assert.deepEqual(r, { paid: 10.5, by: "javascript" });
  c4a.close();
  const py = JSON.parse(runPython(exe, PY, [path, "call"]));
  assert.deepEqual(py, { result: { paid: 10.5, by: "javascript" }, ran: 0 });
  assert.deepEqual(ran, ["bob"]);
});

test("X3 a yes and a finished call recorded by JavaScript are read by Python; Python's yes is spent by Python only once", async (t) => {
  const exe = needPython(t);
  if (!exe) return;
  const path = join(tempDir(), "rec.sqlite");
  c4a.init({ path, secret: SECRET });
  const ran = [];
  const pay = jsPay(ran);
  await c4a.run("run-ü", async () => {
    c4a.approve("xlang.pay", { amount: 10.5, to: "bob" });
    await pay({ to: "bob", amount: 10.5 });
  });
  c4a.close();
  assert.deepEqual(JSON.parse(runPython(exe, PY, [path, "call"])), { result: { paid: 10.5, by: "javascript" }, ran: 0 });

  // the other way: Python records the finished call, JavaScript replays it
  const path2 = join(tempDir(), "rec.sqlite");
  runPython(exe, PY, [path2, "approve"]);
  assert.deepEqual(JSON.parse(runPython(exe, PY, [path2, "call"])), { result: { paid: 10.5, by: "python" }, ran: 1 });
  c4a.init({ path: path2, secret: SECRET });
  const ran2 = [];
  const r = await c4a.run("run-ü", () => jsPay(ran2)({ to: "bob", amount: 10.5 }));
  assert.deepEqual(r, { paid: 10.5, by: "python" });
  assert.deepEqual(ran2, []);
  c4a.close();
  // a JavaScript "no" cancels a Python "yes" (the JS denial's MAC matches Python's)
  const path3 = join(tempDir(), "rec.sqlite");
  runPython(exe, PY, [path3, "approve"]);
  c4a.init({ path: path3, secret: SECRET });
  c4a.run("run-ü", () => c4a.deny("xlang.pay", { to: "bob", amount: 10.5 }));
  c4a.close();
  assert.deepEqual(JSON.parse(runPython(exe, PY, [path3, "call"])), { error: "ApprovalRequired", ran: 0 });
});

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function outcome(fn) {
  try {
    return { result: await fn() };
  } catch (exc) {
    return { error: exc.name, message: exc.message };
  }
}

test("X5 a stop written by Python is honoured by JavaScript: nothing new starts, a finished call replays, a yes from before the stop stays void after a reopen", async (t) => {
  const exe = needPython(t);
  if (!exe) return;
  const path = join(tempDir(), "rec.sqlite");
  runPython(exe, PY, [path, "approve"]);
  runPython(exe, PY, [path, "stop"]);
  c4a.init({ path, secret: SECRET });
  const ran = [];
  const pay = jsPay(ran);
  const notes = [];
  const note = c4a.effect(async ({ text }) => { notes.push(text); return "noted"; }, { name: "xlang.note" });
  const paid = await outcome(() => c4a.run("run-ü", () => pay({ to: "bob", amount: 10.5 })));
  assert.equal(paid.error, "RunStopped");
  assert.match(paid.message, /stopped by "alice" \(Stop pressed\)/);
  assert.equal((await outcome(() => c4a.run("run-ü", () => note({ text: "hi" })))).error, "RunStopped");
  assert.equal((await outcome(() => c4a.run("run-ü", () => c4a.approve("xlang.pay", { to: "bob", amount: 10.5 })))).error,
    "RunStopped");
  assert.deepEqual([ran, notes], [[], []]);
  c4a.close();
  assert.equal(JSON.parse(runPython(exe, PY, [path, "reopen"])).reopen !== null, true);
  c4a.init({ path, secret: SECRET });
  assert.equal((await outcome(() => c4a.run("run-ü", () => pay({ to: "bob", amount: 10.5 })))).error, "ApprovalRequired");
  c4a.close();
  runPython(exe, PY, [path, "approve"]);                 // a new yes after the reopen
  c4a.init({ path, secret: SECRET });
  assert.deepEqual(await c4a.run("run-ü", () => pay({ to: "bob", amount: 10.5 })), { paid: 10.5, by: "javascript" });
  assert.deepEqual(ran, ["bob"]);
  c4a.close();

  // a call that finished before the stop returns its recorded result, and runs nothing
  const path2 = join(tempDir(), "rec.sqlite");
  runPython(exe, PY, [path2, "approve"]);
  c4a.init({ path: path2, secret: SECRET });
  const ran2 = [];
  await c4a.run("run-ü", () => jsPay(ran2)({ to: "bob", amount: 10.5 }));
  c4a.close();
  runPython(exe, PY, [path2, "stop"]);
  c4a.init({ path: path2, secret: SECRET });
  assert.deepEqual(await c4a.run("run-ü", () => jsPay(ran2)({ to: "bob", amount: 10.5 })), { paid: 10.5, by: "javascript" });
  assert.deepEqual(ran2, ["bob"]);
  c4a.close();
});

test("X6 a Python yes that expired, or one bound to a tool version, admits nothing in JavaScript", async (t) => {
  const exe = needPython(t);
  if (!exe) return;
  for (const step of ["approve_short", "approve_version"]) {
    const path = join(tempDir(), "rec.sqlite");
    runPython(exe, PY, [path, step]);
    await sleep(400);                                    // the short yes lives 0.2 s
    c4a.init({ path, secret: SECRET });
    const ran = [];
    const got = await outcome(() => c4a.run("run-ü", () => jsPay(ran)({ to: "bob", amount: 10.5 })));
    assert.equal(got.error, "ApprovalRequired", step);
    assert.deepEqual(ran, [], step);
    c4a.close();
  }
});

test("X4 both kits name this machine the same way (an owner on 'another host' would wait for the lease)", (t) => {
  const exe = needPython(t);
  if (!exe) return;
  const path = join(tempDir(), "rec.sqlite");
  assert.equal(JSON.parse(runPython(exe, PY, [path, "host"])).host, hostname());
});

test("X7 a Python yes whose expiry falls on a whole second is spent by JavaScript (new rows never have one; old rows still match)", async (t) => {
  const exe = needPython(t);
  if (!exe) return;
  for (const step of ["approve_whole_now", "approve_whole_old"]) {
    const path = join(tempDir(), "rec.sqlite");
    const { exp } = JSON.parse(runPython(exe, PY, [path, step]));
    if (step === "approve_whole_now") assert.equal(Number.isInteger(exp), false, `Python wrote a whole-second expiry ${exp}`);
    c4a.init({ path, secret: SECRET });
    const ran = [];
    assert.deepEqual(await c4a.run("run-ü", () => jsPay(ran)({ to: "bob", amount: 10.5 })), { paid: 10.5, by: "javascript" },
      step);
    assert.deepEqual(ran, ["bob"]);
    c4a.close();
  }
});
