# Changelog

## Not released yet

**Added (experimental)**
- "Can I retry?": E2B, Nango and Svix, 55 services now. `tests/test_canretry.py` CR11.

## 0.13.0 (1 Jan 2027)

One experimental rule, and four more services on the "Can I retry?" list. Nothing changes for code that does not use them.

**Added (experimental)**
- Rule `ask_new`: ask a person before the first payment to an account (or the first mail to an address) that nobody added.
  `{"ask_new": {"iban": {"list": "payees", "kind": "iban"}}}`, `c4a.trust`, `c4a.distrust`, and the commands `call4agents trust`,
  `distrust` and `trusted`. Only a person adds to the list: a yes or a finished payment never does, and `c4a.trust` is refused
  inside a run. It knows that a person added the account, not that the account is right. A removed value cannot come back by copying an old row.
  `tests/test_ask_new.py` AN1-AN18.
  Banks have asked about new payees for years; the idea is not ours.
- `bench/new_payee`: real Claude agents and an invoice with another bank account: 330 runs, with the rule, with one sentence, with neither.
- "Can I retry?": Modern Treasury, Lithic, Loops and Knock, 52 services now. `tests/test_canretry.py` CR10.

## 0.12.0 (1 Jan 2027)

Two experimental features. Nothing changes for code that does not use them.

**Added (experimental)**
- `call4agents canretry <path>`: finds calls to 48 known services and says if a repeat is safe, from the "Can I retry?" list
  (`retry/services.py`, official documentation only). `tests/test_canretry.py` CR1-CR9, results in `docs/CAN_I_RETRY.md`.
- Docs: `repeat_after_error.md` has the case "one of two approved calls fails" (RE4, credit: suirindo, google/adk-java#2127);
  `CAN_I_RETRY.md` says that a client library may retry on its own (credit: Tharun2075, Adyen/adyen-java-api-library#2150).
- `SECURITY.md` lists the four past security problems.
- A limit we had not written down: an older copy of the record put back (a backup, a snapshot) can repeat an action or bring
  back a withdrawn yes. `docs/PRODUCTION.md` had said "restore from backup" without a warning; it now has the steps.
  `tests/test_known_limits.py` R1-R5. Idea: junseongparkk's proposed OWASP entry on recovery replay.
- `c4a.init(..., witness="path")` (SQLite): a small file outside the record's folder remembers the last row. If
  an older copy of the record is put back, or the record is deleted, `OlderCopy` is raised and nothing runs.
  `tests/test_witness.py` W1-W16. Earlier work on this attack and stronger defences: ElephantAgent (arXiv 2607.01919),
  ACRFence (2603.20625), "Safe to Resume?" (2608.29381).

## 0.11.0 (30 Dec 2026)

Two experimental features. Nothing changes for code that does not use them.

**New (experimental): `settles=SECONDS`, for a payment that arrives late**
- A call times out, the payment is still on its way, and `reconcile=` honestly says "not found": the retry paid again
  (5 of 5 runs, scripted bank). With `settles=`, "not found" counts as "cannot tell yet" for that long. After it, the
  action runs. A payment that arrives even later is still paid twice; a key checked by the provider closes that.
  `tests/test_settles.py` SE1-SE9. Earlier work: "Where Does Exactly-Once Live?" (arXiv 2609.29095) shows that checking
  alone is not enough while a request is in flight, and that waiting works when the longest delay is known.

**Added (experimental)**
- `call4agents hook`: a Claude Code hook that asks before the same outside action (a comment, a deploy, a payment) runs again in
  another session or after a compaction. Also as a plugin, `ask-before-repeat`. `docs/CODING_AGENTS.md`,
  `tests/test_hook.py` (HK1-HK12).

**Docs and tests (no change to the library)**
- Withdrawing an approval that your framework holds: `c4a.deny` does nothing there, `c4a.stop` does. Checked in
  `tests/test_known_limits.py` N4-N5. Credit: ulookme, google/adk-python discussion 8039.
- Before you resolve an action as `not-done`, stop the worker that started it.
- smolagents page: when one of two calls in a step fails, the other call's result is missing from the agent's memory and
  the model may repeat it (2 payments; 1 with the adapter). Checked in `tests/test_adapters_more.py`. Credit: ahmedessouaied,
  huggingface/smolagents#3566.
- New recipe `docs/recipes/step_retry.md`: a workflow runner repeats a whole step after a lost reply or a crash.
  `tests/test_step_retry.py` (SR1-SR6) counts the writes, including one case the default key does not stop. Credit: slauger,
  agenticworkflowprotocol/agenticworkflowprotocol.org#37.
- Scoreboard: what three more Python MCP clients do when the reply is lost (`bench/scoreboard/lrr_py_2026-12-29`).
- A shared test for an approval that is withdrawn during a decision or between sessions
  (`bench/interop/withdrawn_approval/ulookme`), written and contributed by ulookme.
- A one-page summary of the comparison of four ways to check an approval (`bench/interop/approval_mock_2026-12-24`),
  reviewed by Chenggong Shi.
- A shorter README.

## 0.10.0 (26 Dec 2026)

Adds one experimental feature. Nothing changes for code that does not use it.

Still pays twice, with `request=True` too: one request that gets two different ids, a refund made by hand before the
tool's first try, and two different tools that can both pay. A `key=` written by the model has the same problem. The recipe explains
each case.

**Added (experimental)**
- One request, one payment: `with c4a.request("REQ-1"):` and `@c4a.effect(request=True)` run an action once per request
  id that your app gives, in any run and whatever words the model uses. `same=` names the arguments that must not
  change on a repeat. `unchanged=` reads the outside state before the first try and again before any later one, and
  stops for a person if it differs. Recipe: `docs/recipes/one_request.md`. `tests/test_one_request.py` (R1-R18; R16-R18 show what it does not stop).
  The cases follow Ravjot03/guard-bench, which found both gaps in 0.8.0.

**Fixed (our own checks)**
- `run_kit_mutations --suite NAME` said "all mutations behave as expected" when no entry matched, so nothing had run.
  It now exits with an error. The K46 entries were in the wrong list; they moved and were run again (both caught).

## 0.9.1 (26 Dec 2026)

A security fix. Upgrade if you use the Google ADK or Microsoft Agent Framework adapter with approvals, or the npm
package from plain JavaScript.

**Fixed**
- npm package (fixed in 0.2.1): `approval` accepts only `true` or `false`. In 0.1.0 and 0.2.0 any other value, such as
  `"true"` or `1`, switched the approval check off, and the tool ran without a yes. Now it throws `TypeError` when the
  tool is made. TypeScript already reported this mistake; plain JavaScript did not. (K46)
- Python: `approval=` accepts only `True` or `False`. Before, `None`, `""` and `0` switched the check off without a
  warning (for example a setting missing from a config file). Now they raise `TypeError` when the tool is made. Texts
  and `1` already asked for a yes; they are refused too, so an app that passes them must change them. (K46)
- Google ADK `confirm()` and Agent Framework `respond()` accept only `True` or `False` as the person's answer. In
  0.9.0 and earlier, any true-looking value was recorded as a yes and the tool ran, also the texts `"false"` and
  `"no"`. Now they raise `TypeError` and record nothing. If your app passes a text or a number (for example `"true"` or
  `1` from a web form), turn it into `True` or `False` yourself first. This was a mistake in our adapters, not in the
  frameworks. `c4a.decide()` already accepted only exact answers. (K40al)

**Docs and examples (no change to the library)**
- `docs/RESEARCH.md`, "Earlier work by others": added ProvMem, CATP, budget conservation for delegated agents and
  execution fidelity.
- Release workflow: the macOS "install from PyPI" check no longer holds back the GitHub release when GitHub has no
  macOS runner free. The macOS tests must still pass before anything is built.
- New recipe `docs/recipes/repeat_after_error.md`: a refund tool pays, loses the reply and raises, and the model calls it
  again. If the model rewords a free-text argument, the default key (all the arguments) sends 2 refunds; `key=` on the
  order sends 1 (`KeyConflict`). `tests/test_repeat_after_error.py` (RE1-RE3) checks the counts. Credit: shmindmaster on
  vercel/ai#26220.
- New recipe `docs/recipes/stalled_worker.md`: a worker that stalls past its `lease=` and then pays, and the
  receiver that refuses it. The example `python -m call4agents.examples.stalled_worker` runs one SQLite receiver in
  three modes: plain (the stalled worker pays too: 2 payments), attempt number only (the stalled worker is refused,
  but a later attempt 3 pays again), and attempt number plus the key's stored result (1 payment in every case, and
  1 in 20/20 races of 8 callers). `tests/test_stalled_worker.py` (SW1-SW6) checks these numbers; two bug
  re-insertions are caught. Credit: the AI Lounge review (Mas Boy and Christian Lamas) and tomosuai-admin on
  a2aproject/A2A#2693.
- `docs/frameworks/google_adk.md`: a fix without Call4Agents for a provider that takes idempotency keys, a key
  from the session id and `tool_context.function_call_id`, measured on google-adk 2.15.1 (crash after the payment:
  1 payment with the key, 2 without, both after resume and after the same yes sent again; a retry that goes back
  through the model gets a new call id and pays twice). Credit: sekera-radim on google/adk-python#8039.

## 0.9.0 (23 Dec 2026)

**Behaviour changes from 0.8.0 (read before upgrading)**
- Every yes now expires after 24 hours by default. `c4a.approve(..., ttl=None)` keeps the 0.8 behaviour. A yes
  from a ticket expires 24 hours after the decision. A 0.7 process sharing the record does not accept the new
  default yeses (they are signed with their expiry).
- A "no" recorded while the agent was down no longer hides what already happened. The attempt that had already
  started may still ask `reconcile=`: found -> recorded and returned (nothing runs); not done -> closed, and the
  retry is refused (`ApprovalRequired`); `c4a.UNKNOWN` or no `reconcile=` -> `EffectInDoubt` (0.8: `ApprovalRequired`
  at once). New attempts are refused as before, and a later "yes" for the same call does not reopen it.
- `by` can no longer be a tool argument passed through `approve` / `deny` (it names who answered), like `ttl`.
- MCP adapter: the default run id is unchanged (the `Mcp-Session-Id`), but it now logs one warning per tool when it
  falls back to it; `run=c4a_mcp.session_id` silences it on purpose; `c4a_mcp.header("X-Caller-Id")` is new.
- A run record deleted while its `secret` stayed now starts with a `RuntimeWarning` naming the file (only for a
  record this secret was used with).
- Text that is not valid Unicode in the arguments, the run id or the tool name now raises `TypeError` before anything
  is written (0.8: a bare `UnicodeEncodeError`). Keys of valid text are unchanged; the record format is still 1.
- Known limit, written down and pinned by `tests/test_known_limits.py`: the default key uses the exact values, so
  `1`, `1.0` and `"1"` are three different calls. Give `c4a_key=` or `key=` when a number may come back in another
  form. Fix planned for 0.9.1.
- New and experimental: `c4a.stop()` / `c4a.reopen()` (`RunStopped`; a yes from before a stop never counts again),
  `c4a.attempt()`, name-proof approval for MCP tools a client calls, `approve(by=)` / `deny(by=)`.

**Fix (tests): the property model knows the #44 rule (weekly long run, 21 Dec, seed 1076874618)**
- The model still expected a "no" given after a spent yes to refuse the started attempt before `reconcile=` is asked,
  the rule before #44. The library asked `reconcile=` first, as #44 intends; every safety property held (at most one
  outside action per key, every action had a live yes). The model now predicts: found -> recorded result; not done ->
  refused; cannot tell -> in doubt; once closed -> refused without asking. Two new mutation entries (the pre-#44 rule;
  the past-clause admitting new attempts) are caught by the property suite; the control is missed.

**Docs: two limits written down, with a test that pins them (tests/test_known_limits.py)**
- The default key (no `key=`, no `c4a_key=`) uses the exact values: `1`, `1.0` and `"1"` are three different calls,
  so the body runs for each. A caller key compares numbers by value. Measured on main (c1290d0) while answering a
  question in PrefectHQ/fastmcp discussion #7515. Fix planned for 0.9.1; until then, give a key when a number may
  come back in another form. GUARANTEES G1 "Not covered", `effect` docstring.
- A "no" after a used "yes" closes that action: a later "yes" for the same call does not reopen it; a new
  `c4a_key` with its own "yes" does. A "no" before any used "yes" does not block a later one. GUARANTEES G3 said
  "its retry needs a new yes", which suggested that a new yes reopens it: corrected.
- Mutation entries KL (a no is ignored; a no blocks every later yes; a caller key compares numbers exactly) are
  caught by named checks; the no-op control is not.
- docs/RESEARCH.md: "Earlier work by others" (ASU, Permission to Retry, CapProof) and the Vercel AI SDK fix
  (PR 26533) under "Taken up by others".

**Fix: two processes opening the same new run record at once no longer warn that it was deleted (P21c)**
- Seen once in CI (macOS, Python 3.13, P3: 12 processes on a fresh folder): one process printed the
  "NEW EMPTY record" warning although nothing was deleted. Cause: the opener checked that the record file was
  missing BEFORE it read the secret and its list, so another process could create the record, the secret and the
  list in between. The file is now checked last; a deleted record is still reported (P21, P21b unchanged).
  Warning only: no action ran twice and no approval was affected. Check P21c; mutation entry P21c.

**Changed: a "no" recorded while the agent was down no longer hides what already happened (Discussion #2, jbrenes76)**
- Before: after a crash during an approved action, `c4a.deny()` for that exact call made the resume raise
  `ApprovalRequired` at once, without asking `reconcile=`. Nothing was paid twice, but a payment that HAD happened was
  never recorded, so the record could not tell "it happened" from "it did not".
- Now a no refuses every NEW attempt, as before, but the attempt that already started may still ask `reconcile=`:
  found -> its result is recorded and returned (nothing runs); "not done" -> the attempt is closed and the retry is
  refused (`ApprovalRequired`); `c4a.UNKNOWN` or no `reconcile=` -> `EffectInDoubt`. This matches what `c4a.stop`
  and an expired yes already did. Kit checks K17e-g; two mutation entries; K17c (a no stops the retry) unchanged.
- Measured with jbrenes76's test (outreach scripts, 20 trials per case, hard kill, fresh process): see the PR.

**Fix (found by the weekly long property run, 14 Dec, seed 1773622101): three findings**
- Text that is not valid Unicode (a lone surrogate such as `"\ud800"`) in the arguments, the run id or the tool
  name crashed with a bare `UnicodeEncodeError` from the key hash. Now it raises a `TypeError` that names the cause
  and how to clean the text, before anything is written. Keys of valid text do not change (3000 random argument
  sets give the same keys before and after; the stored format is unchanged).
- A damaged record with a `tool_done` (or other result-carrying) row whose payload is NULL gave
  `TypeError: 'NoneType' object is not subscriptable`. Now it raises `LedgerError` naming the row and saying to run
  `call4agents verify`; the finished call still does not run again.
- The property test itself drew a pick from a pool whose size changed between runs, so Hypothesis reported
  "Inconsistent data generation". It now always draws a fixed-range number. Test only, no library change.
- Measured: the same seed went from 3 FAILED to all passed (606 machine examples, 3001 damaged files).
  Kit checks K36a/K36b; 3 mutations caught, no-op control missed.

**Fixed: a false "the run record was deleted" warning when a second record is opened in the same folder (#40)**
- The warning fired whenever a record file was missing but the folder's `secret` existed, so
  `c4a.init("a.sqlite"); c4a.init("b.sqlite")` warned about `b.sqlite`, which had never existed.
- The kit now keeps `secret.records` next to the secret: the file names of the records that secret was used with.
  Only a missing record on that list is reported. In a folder from before this list, a missing record is reported
  only when no other record file sits next to the secret. Production checks P21b (5 checks); four mutation entries.

**Fixed: `c4a.diff` / `call4agents replay diff` ignored what a tool call returned (#37, reported by krivonosoff161)**
- `trace()` listed each started tool call by name and arguments only, so two recordings whose same call returned
  different results compared as `same: True`, and so did a call that only started and one that finished with `None`.
- Each tool step now carries `done` (the record holds its result) and `result` (that recorded result), and `diff`
  compares both: a changed result differs at that step (`field: "result"`), an unfinished call differs from a finished
  one (`field: "done"`). A recording and its offline replay still compare equal (K11). Kit checks K44a-c; two
  mutation entries.

**Bench (no change to the library): HaltBench mid-action withdrawal, scripted (`bench/interop/haltbench_2026-12-18_mid/`)**: permission withdrawn after the second worker was admitted and before its write; no check, a record check in the tool, and a receiver-side outbox fence, 20 trials per cell, with mutation checks.

**Fixed: a Python yes whose expiry fell on a whole second did not match in the JavaScript port**
- Python signed such an expiry as `1765912345.0`; JavaScript reads it back as `1765912345` and signed that text, so
  the yes was refused (`ApprovalRequired`; nothing ran twice). It hit about 1 run in 1,000 and failed CI X5 once (16 Dec).
- Python no longer writes a whole-second expiry (it adds 1 ms), and JavaScript also accepts the `.0` form, so records
  written before this fix still work. Cross-language test X7; mutation entries for both sides.

**New (experimental): `c4a.stop()` makes Stop final (K43)**
- `c4a.stop(run_id=None, by=, reason=)` records the stop and closes the run's open tickets in one transaction. Until
  `c4a.reopen(run_id)`:
  - a new action of the run raises `RunStopped`, with or without approval, and under a limit too;
  - `c4a.approve` and `c4a.pause` raise `RunStopped`, and nothing is recorded;
  - `c4a.decide` on a closed ticket raises `TicketRefused` ("the run was stopped").
- A yes or a ticket from before the stop never admits anything, also after a reopen.
- Not stopped by it: a finished action, which returns its recorded result; an action in doubt, which can still be
  resolved; and `c4a.deny`.
- Why: measured with Google ADK 2.14.0 and 2.15.1, a late `confirm(call, True)` after Stop ran the cancelled
  transfer 3 of 3 times, because with approve/deny the latest answer wins.
- Checks:
  - kit: K43a-c (stop and reopen), K43d (`by=`), K43e (default expiry);
  - 13 mutations, each caught;
  - TLA+: 3 new pass configs and 3 seeded bugs (docs/FORMAL_MODEL.md);
  - docs: GUARANTEES.md G3a.
- Limits: it cannot interrupt code already running; the stop row is not signed; the adapters do not call it for
  you.

**JavaScript port (js/): reads 0.9 records (in the npm package from 0.2.0, tag `experimental`)**
- Before this, the JS port signed a "yes" over (tool, arguments) only, so it accepted no Python yes with an
  expiry. With the new 24 h default that is every Python yes: the cross-language test X2 failed. It also did not
  read the stop row, so a JS process sharing a record would have started new actions in a stopped run.
- Now it checks a yes with the fields it carries (expiry, version), refuses an expired yes and any yes bound to
  a tool version, and honours `run_stopped` / `run_reopened` (`RunStopped`; a yes from before the latest stop is
  void). It cannot write a stop, and its own yes still has no expiry.
- Checks: X2 passes again; new X5 (a Python stop) and X6 (expired and version-bound yes); 8 new JS mutations,
  each caught; 2 moved targets updated.

**Fix (tests): 5 Python mutation entries updated to the K43 code**
- 3 targets had moved. 2 ("a ticket decided twice") were missed because `decide_ticket` checked for an earlier
  decision AND the unique index refused it, so neither guard was tested alone. The extra check is removed: the
  `one_decision` unique index is again the one guard, as in 0.8.

**New: `approve(by=)` and `deny(by=)`**
- They record who answered, like `decide(by=)`. The name is not signed: it is what the host says.
- `by` can no longer be a tool argument passed through `approve`/`deny` (the same as `ttl`).

**Changed: every yes expires after 24 hours by default**
- `c4a.approve(..., ttl=None)` gives the 0.8 behaviour (no expiry).
- A yes from a ticket now also expires, 24 hours after the decision.
- Compatibility:
  - a yes with an expiry is signed with it, so a 0.7 process sharing the record does not accept new default yeses;
  - the legacy test-only `Ledger.use_approval` never spends a yes with an expiry (as in 0.8).
- tests/test_formal_trace.py: the trace checker now signs each yes with the fields it carries (expiry, version),
  as the ledger does. Before this, every default yes looked unsigned to it and all approval scenarios failed.
  2 new controls (a yes with a signed expiry counts for its own arguments and not for others); 2 mutations of
  the check, each caught.

**Docs: a yes after Stop still counts (docs/APPROVERS.md, Google ADK adapter)**
- Measured with Google ADK 2.14.0 and 2.15.1: when the person presses Stop and a late `confirm(call, True)`
  arrives afterwards, it runs the call. With `approve`/`deny` the latest answer wins, and there is no "run
  stopped" state. The call still runs at most once.
- Documented way to make Stop final today: ask with `c4a.pause()` and deny the open tickets at Stop
  (`c4a.decide(ticket, "deny")`); a late `decide(ticket, "approve")` then raises `TicketRefused`.
- Kit checks K37a (records today's limit) and K37b (a ticket denied at Stop refuses a late approve);
  1 mutation for K37b.

**Docs: recipe for a tool that starts a paid job and then waits (docs/recipes/queued_runs.md)**
- Record the job when it is created, not when its result arrives (lesson from AutoGPT PR #18018, ntindle's fix).
  `python -m call4agents.examples.queued_runs`, offline: a lost reply during the wait, then a repeat: unguarded
  2 jobs; start and wait in one effect 1 job and in doubt; start recorded on its own 1 job and the answer.
  `tests/test_queued_runs.py` in CI; 1 mutation caught.

**Fix (experimental `client_tools`): a server reply with `isError: true` was recorded as done**
- Before: the wrapper stored the error reply as the action's result, so a repeat returned the stored error without
  asking the server, and the record said "done" for a call the server reported as failed. Found by our own
  review on 13 Dec, before any release (0.8.0 does not have `client_tools`).
- Now: the call raises `c4a_mcp.ToolCallFailed` (the reply is in `e.result`) and the action is left in doubt. A
  repeat raises `EffectInDoubt` and does not call the server; check the outside world, then resolve it.
- `tests/test_mcp_approval.py` N13 (offline) and R6 (real `mcp` 2.3.0 SDK: a tool that raises). 3 mutations caught
  (no check, a snake_case key, returning the reply anyway), no-op control missed.

**New (experimental): name-proof approval for MCP tools a client calls**
- `await c4a_mcp.client_tools(session, server="bank", approval={...}, no_approval={name: digest}, strict=False)`
  lists a server's tools and wraps each as an async once-only effect. Every tool needs a yes for its exact
  arguments, except a tool pinned in `no_approval` whose definition digest is unchanged. Approvals match
  (`server=` from your code, the name the server declared, the definition digest); a display or renamed name,
  `readOnlyHint`, `idempotentHint` and the description are never read to decide, and are inside the digest.
- `c4a_mcp.digest(tool)`: SHA-256 of the tools/list entry in canonical form, without `_meta` (the same for one
  tool listed through mcp 2.3.0 and mcp 1.30.0, measured). The yes is bound to it, so a changed definition
  needs a new yes; a finished action still returns its result and does not run again.
- A rule that matches no listed tool, or a pin whose digest changed, is logged once as a warning on the
  "call4agents" logger; `strict=True` raises `ApprovalRuleUnmatched` instead.
- `tests/test_mcp_approval.py`: 25 offline checks (renamed tool, `readOnlyHint` write tool, "read-only"
  description, hint flipped after the pin, unmatched rule warns / raises, changed definition, server identity)
  and 5 with the real `mcp` SDK in process (passed on mcp 2.3.0 and 1.30.0). 12 mutations caught, no-op control
  missed. Limits (trust on first use, a server that lies from its first listing): docs/NAME_PROOF_APPROVAL.md.

**CI: weekly Agentic-Datacenter run (`.github/workflows/agentic-datacenter.yml`)**
- Every Monday 04:17 UTC, or by hand: the week's Agentic-Datacenter scenarios on their main branch with our gate
  (`integrations/agentic-datacenter`, entry point `call4agents`), the report attested for their weekly seal. A trimmed
  copy of their participant workflow; no secret, no account. Nothing of the library changes.

**Docs: who may approve which tool** (`docs/APPROVERS.md`)
- A per-tool table of approver roles, checked in your code before `c4a.approve`; a tool missing from the table can
  be approved by nobody. States the limits: the record does not store who approved, the check runs in your
  process, signed per-person approvals are not built. `tests/test_approvers_doc.py` runs the page's code block
  as written (3 reinserted bugs caught, no-op control missed).

**MCP adapter: once-only across sessions and server restarts**
- `c4a_mcp.header("X-Caller-Id")` (new): `run=` from a request header that names the caller. A resend of the same
  call on a NEW MCP session (the client reconnected after a lost reply) or after a server restart (same record)
  returns the first answer and does not run again; two callers with identical arguments are two actions; a call
  without the header is refused. The header is client input: use one your authenticating proxy sets, or
  `run=lambda ctx: <caller id from your auth>`.
- The default is unchanged (the `Mcp-Session-Id`: once-only on the SAME session only), but the adapter now logs a
  warning (logger "call4agents") once per tool when it falls back to it, naming the fix. `run=c4a_mcp.session_id`
  keeps that scope on purpose without the warning. The docs said "the repeat returns the recorded result"
  without the session limit; they now say which repeats each choice covers.
- `tests/test_mcp_sessions.py`: a real streamable-HTTP server (mcp 1.x and 2.x) as a subprocess, two client
  sessions, a restart, an effect counter. Before the fix, a resend on a new session ran twice with no warning.
  Two mutations (the header run id falls back to the session; no warning) are caught; a no-op control is not.
  Found by our dry run of the lost-response test contract (10 Dec 2026).

**New (experimental): `c4a.attempt()`**
- Inside an `@effect`: the number of this attempt (1, 2, ...). It only grows, and a number is never reused. Send it
  to a receiver as a fencing epoch: the receiver keeps the highest number it accepted for the idempotency key and
  refuses anything not higher. Then an owner that stalled past its lease, and wakes up after a newer attempt ran,
  is refused by the receiver: the only place that can stop its payment (docs/GUARANTEES.md, G1).
- `tests/test_lease_pause.py` L4 / L4k: the L3 case (2 payments) against a fake receiver that checks the epoch, or
  the key, gives 1 payment; the receiver alone applies epoch N once, refuses N again, accepts N+1 and refuses older.
  Two mutations (the attempt is always 1; the attempt shrinks) are caught, the control is missed. Asked for in the
  AI Lounge review (8 Dec 2026, Mas Boy and Christian Lamas). This entry adds no other library change.
- L4a / L4b: an async effect sees its attempt number too, and an async retry sees attempt 2 (suggested by
  Christian Lamas). The `attempt()` docs now say the fence alone still accepts N+1 after N paid: a payment
  receiver also keeps the key's stored result, and does both checks and the write in one transaction.

**Run record**
- A run record that was deleted while its `secret` file stayed was restarted empty without a word. Approvals failed
  closed (measured: 0 runs without a new yes in 300 runs over 15 damage cases, incl. deleted, truncated, edited and
  unreadable records), but the history of finished actions was gone, so an action without approval could run
  again. Now that start gives a `RuntimeWarning` naming the file. A first start and a reopen stay quiet. Check P21
  in `tests/test_c4a_production.py`, two mutations; docs/GUARANTEES.md G5 names the limit.
- Opening an existing run record wrote its format row every time, so it queued behind every other writer. On
  Windows CI (7 Dec), with 19 busy writers, two openers waited 30 s and failed with "database is locked" (850 of
  1,000 stress rows; loud, no duplicate). Now the row is written only when it is missing: an existing record opens
  while another writer holds the lock (measured with one writer holding it for 3 s: the open took 3.06 s before,
  0.0 s after). Check P22, one mutation.

**Tests (no change to the library)**
- K30h gave its child a yes that lived 0.5 s; on a slow Windows runner (Python 3.10, 8 Dec) the yes expired before
  the call, the child never reached the bank, and the check failed (1 charge, no duplicate). The yes now lives 2 s.

**Docs**
- New recipe [docs/recipes/mcp_retries.md](docs/recipes/mcp_retries.md): an MCP client resends `tools/call` after a
  timeout and a write tool runs twice; `c4a.effect` makes it run once. Runnable example
  `call4agents.examples.mcp_retries`, checked by `tests/test_mcp_retries.py` (no change to the library).

**`call4agents scan` (experimental)**
- A Python file the scan cannot read (for example, no permission) used to be skipped without a word and still
  counted in "N Python files", so a folder with an unread file could print "Nothing found." Now each such file is
  named (`could not read: <path>: <reason>`), the JSON result has an `unreadable` list, the report says it is not
  a clean result, and the exit code is 1, as for a finding. Reported in a review on AI Lounge (7 Dec 2026).
  Check SC7 in `tests/test_crashtest.py`, with three mutations in `tests/mutations/run_kit_mutations.py`.

**Tests and docs (no change to the library)**
- `tests/test_lease_pause.py`: an owner that stalls past its lease while alive (a real second process waiting
  inside the action), then a second caller. L1 without `reconcile=`: in doubt, 1 payment. L2 with `reconcile=`
  inside the lease: in doubt, 1 payment. L3 with `reconcile=` after the lease: 2 payments, the case G1 lists under
  "What it does not cover", now run instead of only written; the stalled owner warns. docs/GUARANTEES.md says why
  a fence in this record cannot stop that payment. Three mutations caught, control missed. Raised in a review on
  AI Lounge (7 Dec 2026).

**Repository and docs site (no change to the library)**
- The secret scan run before every commit (`tests/secret_scan.py`, also used for the docs site on gh-pages) now
  skips a `.mp4` file only when its bytes really are an MP4 (the `ftyp` box at bytes 4-8). Reason: the site now
  carries the explainer video, and the scan read it as text (about 24,000 false findings). A text file renamed
  `.mp4` is still scanned; the scan's built-in self-check proves both cases on every run, and refuses to report
  clean if the rule is broken. Nothing else in the scan changed.

## 0.8.0

**Behaviour changes from 0.7.3 (read before upgrading)**
- `call4agents doubt`, `status` and `archive` read one case differently. An action whose first attempt raised
  (it may have reached the provider) and whose same-key resend (`idempotent_for=`) then got a `retry_on` error was
  shown by 0.7.3 as "not done (may run again)". 0.8 shows it as IN DOUBT: the resend proves nothing about the first
  attempt. So on the same record `doubt` can list more actions, `doubt --fail-if-any` can exit 3 where 0.7.3
  exited 0, `status` counts more in doubt, and `archive` keeps such runs. Resolve them by hand
  (`call4agents resolve <key> done|not-done`). Checked on a record written by 0.7.3 and read by both kits.
- `call4agents resolve <key> done "note"` on a done action with a late result: 0.7.3 refused it ("already done");
  0.8 records that a person checked the outside system (a `late_checked` row) and the action leaves `doubt`.
- An action with no approval and no limit is now admitted in one `BEGIN IMMEDIATE` transaction (as approved and
  limited actions already were), because it reads the run's `run_ordered` row. One more indexed read per action;
  nothing else changes for runs that are not ordered.
- Everything else is opt-in: `ttl=`, `version=` and `ordered=True` change nothing when not used.

**Fixed: an async caller cancelled during its admission (reported by @jabrailkhalil)**
- An `async` action is admitted in a worker thread. If the caller was cancelled while that ran, the thread went on
  and could win the claim, but the function was never called and nothing recorded that. The attempt kept its
  "running in this process" mark: a retry with `reconcile=` or `idempotent_for=` raised `EffectInDoubt("it is still
  running in this process")` until the process restarted; without them it stayed in doubt. Nothing ran twice (the
  safe side), but a call that provably never ran could not be retried. Now the thread (or the caller, if the thread
  had already handed its plan over) closes such an attempt as not run: `tool_abandoned`, limit holds given back,
  the mark dropped, the same record as after a `retry_on` error. A yes spent by the admission stays with that
  action (its retry runs under it; it admits no other call); in an ordered run the action counts as settled.
  K35a-d reproduce it: before the fix the retry was refused as still running (K35a) or in doubt (K35b, K35c).
- Documented: the lease compares the reader's wall clock with the time the owner wrote, so a machine whose clock
  is S seconds behind the reader's loses S seconds of its lease. `lease=` must be the longest attempt plus the
  largest clock skew between the machines (GUARANTEES G1, the `lease=` docs; K35x shows it with a simulated
  clock). No margin is added by the kit: it cannot measure another machine's clock. Reported by @jabrailkhalil.

**Fixed: a damaged record gave TypeError instead of LedgerError (weekly property run)**
- A payload that SQLite hands back as a number (a damaged record header) reached `json.loads` and raised
  `TypeError`; it now raises `LedgerError("row N ... is damaged")` like other damaged rows (P15b). A format version
  that reads as missing or NULL raised `TypeError` when the record was opened; it now gives "not a usable run
  record" (P15c; PostgreSQL gives the same). Found by the weekly long property run (23 Nov) and a long run of the
  files group while fixing it. Nothing ran in either case.

**The crash test in any CI ([docs/CI_CRASHTEST.md](docs/CI_CRASHTEST.md))**
- The GitHub Action writes the crashtest report (which call ran twice, where, the one-line fix) to the job summary,
  and an error annotation when an action ran twice or without approval. Exit codes and inputs are unchanged.
- `tests/test_action.py` runs the steps of `action.yml` with bash the way GitHub runs them (inputs, `if:`,
  `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY`), on every OS in the kit job. Nine bugs put back in `action.yml` one at a
  time are each caught; the no-op control is missed (`run_kit_mutations --suite tests.test_action`).

**New: a "yes" can expire: `c4a.approve(tool, ..., ttl=SECONDS)` (PLAN_1_0 item 1)**
- `ttl` limits when the yes can be SPENT, not when the action happens: an action admitted in time can still run or
  resume after the expiry. After `ttl` seconds the yes no longer admits a NEW action: `ApprovalRequired` (the message says it expired),
  nothing runs, nothing is recorded, the yes stays unspent. A new `c4a.approve` covers the call again.
- Safety rule: an action the yes already admitted keeps it after expiry. A finished action returns its result; one
  in doubt stays in doubt (also after a new yes); `reconcile=` on its retry works as before. Expiry never causes a
  second run.
- The expiry time is stored in the approval row and signed with it (inside the HMAC), and read in the same
  transaction that spends the yes. Clock rule as for tickets: the approving process's `time.time()` + ttl, compared
  with the admitting process's `time.time()` (also with PostgreSQL: the database clock is not used). A skew of S
  seconds between the two machines makes the yes live S seconds longer or shorter; a clock set back makes an
  expired yes live again. No safety promise depends on the clock. See GUARANTEES G2a; K34b reproduces it.
- `ttl` bounds the spend, not the effect: an admitted action whose first try proved nothing happened (an error in
  `retry_on`, or `reconcile=` saying "did not happen") runs once after the expiry (K34a). Use `c4a.deny` if that
  must not happen.
- Without `ttl` the approval row is byte-for-byte the 0.7 row. A 0.7 kit refuses a yes with `ttl` (fails closed).
- `call4agents story` shows a yes that expired before any action used it. Checks K30a-K30h (K30h with real process
  kills), K34a-K34b, ST9; 7 mutations + control, and 2 for ST9.

**New: a "yes" bound to the tool's version: `@c4a.effect(version="2")` (PLAN_1_0 item 2)**
- The version is signed with the yes. A yes for version 1, or for no version, does not run version 2; a 0.7
  approval admits only tools without `version=`. A "no" covers every version. Tickets (`c4a.pause`, and the OpenAI
  Agents SDK and Pydantic AI ticket bridges) carry the version.
- The version is not part of the action's key: a finished action is replayed, never re-run, by a new version. An
  action in doubt under another version's yes is not continued (ApprovalRequired, whose message says why). After
  `resolve done` the new version returns the recorded result; after `resolve not-done` only the old version's code
  can retry it (a new version's yes does not), or start it as a new action (another run id or `c4a_key=`). Resolve
  actions in doubt before a deploy.
- Without `version=` nothing changes. Checks K31a-K31i, K34c; 5 mutations + control.

**New (opt-in): ordered runs: `with c4a.run(id, ordered=True):`**
- A new action is refused (`c4a.OrderRefused`, a kind of `EffectInDoubt`; nothing runs or is recorded; its yes
  stays unspent) while another action of the run has no final outcome: in doubt, running, or a late result nobody
  checked. The check is in the admission transaction. The earlier action's own retry is not refused.
- On the refusal, `e.tool` / `e.call_args` name the EARLIER action (the one that may have happened, to resolve), as
  in every `EffectInDoubt`; `e.refused_tool` / `e.refused_args` name the refused one; `e.earlier_key` is the key
  for `call4agents resolve`. The message names both.
- **The flag is stored in the run.** The first action an `ordered=True` caller tries (admitted or refused) writes a
  `run_ordered` row in its admission transaction; from then on every action of the run is ordered, also from a
  process, thread or adapter that left the flag out. `ordered=False` on such a run raises `c4a.RunIsOrdered`
  (nothing runs or is recorded): an ordered run cannot be made unordered. Leaving the flag out follows the record.
  Actions that callers without the flag started before the mark are not ordered against each other. Checks
  K33a-K33g (K33e with real processes); formal model: configs `ordered_forgetful`, `ordered_forgetful_approval`
  pass, the seeded `ordered_not_stored` (the flag per caller only) fails; 8 mutations + control.
- `call4agents resolve <key> done "note"` on a done action with a late result now records that a person checked it
  (a new `late_checked` row): it leaves `doubt`, and an ordered run may go on. Before, `resolve` refused done actions.
- An action is final only when it is done, every attempt proved it did not happen, or a person resolved it. Found by
  the formal model (TLC, 22 states): an attempt closed by a same-key resend is no proof. `call4agents doubt` and
  `story` now use the same rule: an action whose first attempt raised and whose same-key resend got a `retry_on`
  error is IN DOUBT (it was shown as "not done").
- Runs in which no caller passed `ordered=True` behave as before. `examples/multi_step.py` has a mode `guard_ordered`: the loop that carries
  on past an uncertain step runs no later step (0 charges, 0 emails). Checks K32a-K32g, MS5; 13 mutations + control, and 1 for MS5.

**Record format:** still format 1. New optional fields `exp` and `version` in approval rows (signed; absent when not
used), and new entry kinds `late_checked` and `run_ordered`. Older kits read the record; they ignore `late_checked`
and `run_ordered` (a 0.7 caller of an ordered run is not ordered) and do not accept a yes that carries `exp` or
`version`.

**Tests:** K29e (two processes resume after a kill) repeats a run, at most twice, only when the killed process's pid
was taken by a live process before the resumers looked (then "may still be running" is the right, safe answer: 0
charges), and shows the resumers' answers when it fails. Not reproduced as a flake: 30 of 30 runs gave 1 charge with
16 busy processes on 8 cores.

**New (experimental): `call4agents story <record> [--run id]`**
- What happened in a run, in plain words, for a person who did not write the code: each action in time order, who
  approved it and when, whether it is done, may or may not have happened, was refused by a rule or a person, or is
  waiting for a person, and the exact `call4agents resolve` commands for an uncertain one.
- It names a half-done change: when later actions started after an uncertain one.
- Read-only: the record is unchanged, no secret is needed or created, nothing is sent. An uncertain action is never
  described as done. Steps that were never started are not in the record, and the page says so.
- Checks ST1-ST8 (one with a real process kill); 10 mutations.

**New: the multi-step recipe (docs/MULTI_STEP.md, `call4agents/examples/multi_step.py`)**
- Reserve, charge, email, with a hard kill before or after each step. Without the kit 5 of 6 crash points repeat a
  step; with the kit 0 of 6; with `reconcile=` on each step every crash point ends with one of each step. A loop that
  swallows `EffectInDoubt` lets later steps run, and `story` names it. Checks MS1-MS4; 3 mutations.

## 0.7.3

**Fixed (safety): a second action inside one process, in a short window that 0.7.2 left open (Fix 19)**

0.7.2 is affected, and earlier versions too, if you use `reconcile=` or `idempotent_for=` and two threads or tasks of
ONE process can reach the same action. Separate processes were not affected.

- **What happened.** 0.7.2 marked a call as running in its process only after the claim had returned. If that call
  was held up right there for longer than `wait=` (default 2 s), another thread of the same process saw the intent as
  "not running". It asked `reconcile`, got a truthful "not done yet", and ran the action. Then the first call ran it
  too: 2 actions. The record showed `late_result` and Python warned, so the double was not silent.
  - The hold-up can come from the scheduler, or from an asyncio event loop blocked by another task: for example, a
    blocking `time.sleep` in async code while a thread calls the same action.
- **Now** the attempt is marked as running before its intent is written. A lost claim takes its mark back.
- **Found by** the TLA+ model of the protocol (config `finding_threads_window`, a 22-state trace), then reproduced
  with the real library: 0.7.2 made 2 payments in both modes (a pause after the claim, and a blocked event loop),
  and 0.7.3 makes 1.
- Check K29f, and two mutations: the mark removed, and the mark set after the claim.

**Fixed: a damaged record row gave a raw Python error (PF1)**
- An approval or denial row that is not JSON, an `effect_approved` row or a `tool_done` row missing its field, or a
  format version that is not a number raised `JSONDecodeError`, `KeyError` or `ValueError`. They now raise the
  `LedgerError` that names the row, as promised (P15).
- Found by the new property tests: they damaged 3,000 copies of a record. In none of them did an action run that
  should not, or run twice. So this was an error-message bug, not a safety bug.

**New: proof beyond tests**
- `formal/`: a TLA+ model of the protocol (several workers, crashes at any point, approvals, denials, reconcile with
  three answers, same-key resends), checked with TLC. It has 24 configurations:
  - 9 must pass, and do;
  - 13 seeded bugs, each caught with the named property, including both forms of the 0.7.1 bug;
  - 2 findings.
  - About 12 million distinct states in total. See `docs/FORMAL_MODEL.md` for what it proves and what it does not.
- `tests/test_formal_trace.py`: real crash/resume runs checked against the model's invariants (72 scenarios).
- `tests/test_properties.py`: property-based tests with Hypothesis (a state machine with racing callers, keys,
  the codec, damaged records). On 0.7.1 it finds the double payment by itself. See `docs/PROPERTIES.md`.

## 0.7.2

**Fixed (safety): two payments with a truthful `reconcile=` (Fix 17)**

Every version up to 0.7.1 is affected if you use `reconcile=` or `idempotent_for=` and more than one caller can reach
the same action. That covers threads, workers, or a resume that starts while the first call is still running. A crash
followed by one resume is not affected.

- **A call still running was treated like a crash.** If a call took longer than `wait=` (default 2 s), a second caller
  asked `reconcile`. The provider truthfully answered "not done yet", and the second caller ran the action again:
  2 payments. The record then showed `late_result`, but only after the second payment.
  - Now each intent names its owner (host, process id and a per-process token). `reconcile` is asked, and a same-key
    resend is made, only when that owner is provably gone: a dead process on this host, or this process with the
    call no longer in progress. An owner on another machine, or another live process on this host, counts as running
    for `lease=` seconds (new parameter, default 600) after the attempt started. Until then the caller gets
    `EffectInDoubt` instead of a second payment.
- **Two callers giving up the same attempt each started a new one.** When the first try raised, two callers that
  asked `reconcile` at the same moment both got "not done". Each wrote a give-up row, and the attempt counter counted
  both rows, so one caller took attempt 2 and the other attempt 3. Both ran: 2 payments, with **no warning**. The same
  race could also give a shared limit's hold back twice.
  - Now an attempt is given up once, in one transaction with its limit release, and the next attempt number is
    "newest closed attempt + 1". Both callers race for the same next intent, and the unique index lets one of them win.
- **Found by** our new TLA+ model of the protocol and the crash-safety benchmark (both still in progress), then
  reproduced with the real library. In 5 repeats with real processes (one killed inside the call, then two
  resuming at once, with a truthful `reconcile`): 0.7.1 charged twice in all 5, and the fix charged once in all 5.
- Checks: K29a-e (threads, an error then two callers, give-up once, the owner rules, real processes) and seven
  mutations with a control. The records stay compatible: intents just carry one more field, and records written
  before this version keep the old behaviour, with no owner check.

**Fixed: a write refused with "database is locked" under many writers (Fix 18)**
- On a Windows CI runner, 20 parallel writers wrote 2,344 of 3,000 rows: some appends and some new connections
  were refused at once, because SQLite does not use its busy timeout on every lock path. A write refused before an
  action is safe (nothing runs). One refused after it leaves the action in doubt.
  - Now a refused append or connection setup is tried again for up to 30 seconds. Its transaction rolled back, so
    nothing is written twice. The WAL mode is set only when the file is not in WAL mode yet. Any other database
    error is still raised at once.
- Checks: P20 (an append refused twice, a connection refused twice, another error raised at once) and three mutations.

**New**
- **Adapters for Google ADK and Microsoft Agent Framework** (`call4agents.adapters.google_adk`,
  `call4agents.adapters.agent_framework`).
  - The run id comes from the framework's own session: for ADK, app, user and session id (not the invocation id,
    which changes when the same message is sent again); for Agent Framework, `AgentSession.session_id`.
  - The framework's context object is left out of the key.
  - `confirm()` (ADK tool confirmation) and `respond()` (Agent Framework `approval_mode`) turn the person's answer
    into a "yes" or "no" for the exact arguments the framework asked about, so a call changed after the yes is
    refused.
  - Tested with google-adk 2.14.0 and agent-framework-core 1.25.0, offline with scripted models: 27 checks, the crash
    test on a small agent in each framework, and 14 mutations with two controls. Not tested yet: Agent Framework
    workflow checkpoints, ADK resumable apps and SQL session stores.
- **`lease=`** on `@c4a.effect` (see Fix 17).
- **Docs:** a concepts page, an API reference generated from the code (CI fails if it is out of date), and four
  recipes (payments, bookings, emails, refunds) as a runnable module, `python -m call4agents.examples.recipes`,
  checked by `tests/test_recipes.py` with real process kills.

## 0.7.1

**Changed (safety)**
- `call4agents crashtest <script>` now needs `--test-accounts`, like the pytest fixture and the GitHub Action
  (`--demo` does not: its agent is fake). Every action of the script really runs, many times.
- `crashtest` (command, fixture and Action) refuses to start, even with test accounts declared, when it sees a live
  payment key in the environment or in the script (Stripe secret or restricted live keys, Razorpay live keys), or a
  provider in live mode (`PAYPAL_MODE=live`, `ADYEN_ENVIRONMENT=live`, `BRAINTREE_ENVIRONMENT`, `PLAID_ENV` or
  `SQUARE_ENVIRONMENT` set to `production`). Nothing runs; the message names the variable, never the key. Checks CT8
  and PT4, six mutations with a control, and a CI step that runs the Action with `PAYPAL_MODE=live` on Linux, macOS
  and Windows. It knows only these signs: a clean start is not proof that an account is a test one.

## 0.7.0

**New (experimental)**
- `reconcile=` can return `c4a.UNKNOWN` when the outside system cannot tell yet whether the action happened (a
  search that lags behind writes, a transaction still pending). The action stays in doubt: nothing is recorded,
  nothing runs, and the next try asks again. `None` still means "it did not happen" and runs the action once more.
  Suggested in two outside discussions (a three-valued probe on deepseek-harness#11762, and a dev.to comment on
  lookups that lag). Checks K25, K25b, K25c, each with a mutation that brings the wrong behaviour back.
- `retries=N` and `backoff=` on `@c4a.effect`: try again inside the same call, but only when the record decides the
  next try (an error in `retry_on`, a same-key resend with `idempotent_for`, or a `reconcile` check first). Any other
  error is raised at once; a cancel or exit is never retried; a try that comes out in doubt stops with
  `EffectInDoubt`; `retries=` with none of the three is refused. Checks K26-K26i (sync and async), five mutations.
- Shared limits: `c4a.Limit(name, maximum, cost=, per=)` and `@c4a.effect(limit=...)`. The limit check and the hold
  are one transaction with the intent (SQLite and PostgreSQL); over the limit raises `c4a.LimitReached`, nothing runs
  or is recorded, and an approval stays unspent. A hold is given back only when the kit proves the action did not
  happen; in doubt it stays held. New row kinds `limit_reserved` and `limit_released` (no schema change). Checks
  K27-K27i, a 12-process contention test on SQLite and PostgreSQL (exactly 5 of 12 under a limit of 5; with the
  lock taken out, 9 to 12 ran in each of 5 runs), six mutations.
- Rules: `@c4a.effect(rules=c4a.Rules.load(path))` (or `c4a.Rules({...})`) with `max`, `allow`, `ask_over` and
  `per_run` per tool, read against the bound arguments before a new attempt is admitted. A refusal raises
  `c4a.RuleRefused`, runs nothing and is recorded as a `rule_refused` row; `ask_over` needs a "yes" for the exact
  call; `per_run` is held in the admission transaction like a `Limit` (a crash, retry or resume of one action counts
  once; an action in doubt keeps its count). The intent stores the rules' digest and the decision. `rules=` also
  takes a function `policy(tool, args)` returning allow, ask or deny, as a route to a policy engine; it fails
  closed and gets a copy of the arguments. A misspelt rule, a non-number bound and a tool with no section are refused
  when declared. Checks K28-K28i, 16 mutations with a control. Not new as an idea: policy engines (Cedar in AWS
  AgentCore Policy, OPA) and MCP proxies already check tool arguments; what is ours is that the check, the count and
  the decision live in the same record as the once-only action.
- `call4agents audit` also lists the calls a rule refused (rule and reason) and each action's rules decision. The
  export format is now `c4a-audit-2` and signs the refusals too; `c4a-audit-1` files still verify. Checks A8, A9 and
  four mutations.
- `call4agents spans <record> out.json`: the record as OpenTelemetry traces (OTLP/JSON), one `execute_tool` span per
  action and per refused call, with the GenAI convention names and `c4a.*` attributes. An action in doubt is an
  ERROR span with `error.type = c4a.in_doubt`. Arguments, error texts and refusal reasons only with `--with-args`.
  Not signed, and not yet loaded into a real collector. Checks O1-O7, eight mutations with a control.

**Fixed in the mutation inventory**
- Two mutations (F key changes per attempt, K24) pointed at code the retry loop re-indented, and one (CT split
  admission) matched twice after `claim_limited` was added. Updated; every target is found exactly once (143 after the rules, audit and spans mutations).
- pytest plugin: installing call4agents adds the `c4a_crashtest` fixture, which runs `call4agents crashtest` on a
  script from your test suite and fails the test on RAN TWICE or NOT APPROVED. It refuses to start without
  `test_accounts=True`, because every action really runs, many times. Checks PT1-PT3 on the bundled demo agent,
  with mutations (runs without test accounts; a repeat passes).
- GitHub Action (`uses: salahmakboul/call4agents@v0.7.0`, or a commit SHA): runs `call4agents crashtest` on a script in CI and fails
  the job on RAN TWICE or NOT APPROVED; refuses without `test-accounts: "true"`. A CI job runs it on the demo agent:
  guarded passes, unguarded fails with exit code 1, and a missing `test-accounts` is refused.

**Tests**
- Contention test for atomic admission: 12 processes, each with its own approval, admit at once on one SQLite
  record; each runs once and none fails with "database is locked". A mutation that puts a deferred `BEGIN` back
  fails it (10 of 10 local runs).

## 0.6.0

**New (experimental)**
- `call4agents crashtest <script>` kills your agent at every step, restarts it, and reports which action ran twice,
  ran without approval, or never finished. Your agent does not need our guard. `call4agents crashtest --demo` shows
  it on a small agent, without and with the one-line fix. Tested with small real agents on LangGraph, Pydantic AI and
  the OpenAI Agents SDK. Every action really runs, many times: use test accounts.
- `call4agents scan <path>` reads Python source and lists tools that send, pay, delete or write with no approval or
  once-only guard. It runs nothing. Results on real projects, with what it gets wrong, are in `docs/SCAN_RESULTS.md`.

- `call4agents audit` writes a signed export: who approved what, when, for which exact arguments, and what ran.
  `call4agents audit-verify` fails if anything in it was changed. Anyone with the secret can sign a false export, so
  this shows the file is unchanged since it was signed, nothing more.

**Changed**
- SECURITY.md: every report is answered within 24 hours and serious ones are fixed within 7 days.
- `docs/REVIEWED.md` lists what outside people have reviewed, and what nobody has.

## 0.5.3

**New**
- `call4agents incident`: three approval incidents in a few seconds, each without and with the kit: a double
  payment, a changed call, and a "no" that a buggy agent loop ignores. Real processes and real crashes; the bank and
  the agent loop are small local stand-ins. Animated in the README. Check K23 keeps its numbers honest.

## 0.5.2

**Fixed**
- Processes that open a new run record at the same moment could fail with "not a usable Call4Agents run record
  (database is locked)", because SQLite does not apply its busy timeout to every step of opening a record. Opening
  now waits and retries for up to 30 seconds. Check P19 and a mutation. Found by the stress test on Windows.

Version 0.5.1 was tagged but never published: this bug stopped its release. The security fix below ships in 0.5.2.

## 0.5.1 (not published; included in 0.5.2)

**Security fix: please upgrade**
- **An approval could be used for other arguments under the same named key** (issue #1, found and reported by
  @krivonosoff161). With `approval=True` and an explicit `c4a_key` or `key=`: if the process stopped after a "yes"
  for `pay(10)` was spent and before the intent was recorded, or if a second call arrived in that moment, then
  `pay(20)` with the same key ran. It now raises `ApprovalRequired`. Calls without an explicit key were not
  affected, because their key contains the arguments. The bug is in every release since approvals with explicit
  keys existed (0.1.0 to 0.5.0).
- **The caller that loses a race on a named key gets `KeyConflict`**, not the winner's result.
- Check K22 (the crash path, a forced thread order, and the approved call finishing afterwards) and two mutations.

## 0.5.0

**New (experimental)**
- **Approval tickets for the OpenAI Agents SDK** (`c4a_oa.tickets(result, tools)`, `c4a_oa.apply(state, decisions)`)
  **and LangGraph** (`c4a_lg.pause(tool, config, **args)`; the ticket goes in the `interrupt()` payload). Checks
  T12 and T13 run them against the real frameworks.
- **One open ticket per call.** Pausing the same call again while its ticket is open (not decided yet, or approved
  and not used) returns the same ticket, so a LangGraph node that re-runs on resume does not leave a second request.
  After the action ran, or after a "no", a new pause asks again (T11).

**Fixed**
- **A named action reused with other arguments is a conflict** (issue #1, reported by @krivonosoff161). Calling an
  effect again with the same `c4a_key` (or `key=`) but arguments that mean something else returned the first call's
  result silently: nothing ran twice, but the caller was told the new call succeeded. It now raises `KeyConflict`
  and nothing runs. The same key with the same arguments still returns the recorded result; numbers are compared
  by value (10, 10.0 and Decimal("10.00") are the same amount). Check K21 and two mutations.

**Project**
- SECURITY.md (private reporting, acknowledged within 7 days), CONTRIBUTING.md, CODE_OF_CONDUCT.md, ROADMAP.md,
  docs/RELEASING.md (how a release is made and how a bad one is rolled back), issue and pull-request templates.
  GitHub Discussions and private vulnerability reporting are on.
- Docs: "check the outside system" replaced by "get an authoritative answer from the provider": a read that finds
  nothing can lag, so it is not proof that an action did not happen (thanks to the discussion in
  openai-agents-python#5409).

## 0.4.0

**New (experimental)**
- **Approval tickets.** `c4a.pause(tool, **args)` records that a run waits for a person and returns a ticket;
  `c4a.decide(ticket, "approve" | "deny", by=...)` records the decision for exactly that call. The ticket holds
  no arguments (a random id and a MAC), so what may run is read from the record, never from the client. A ticket
  the record did not issue, or one that was changed, expired or already decided, raises `TicketRefused`.
  Pydantic AI bridge: `c4a_pai.tickets(result, tools)` and `c4a_pai.results(decisions)`. Checks T1-T10 (with the
  real Pydantic AI in CI) and five mutations. Chosen because human approval is the most-asked-for area in the
  agent frameworks' issues; the cases come from langchain#40491, pydantic-ai#6452 and pydantic-ai#6968.

**Improved**
- The on-call commands (`status`, `doubt`, `resolve`, `verify`, `archive`) take a `postgresql://` address too.
  They refuse an address with no run record instead of creating one. `archive` copies finished runs to a SQLite
  file, then removes them. Checks S8-S12.
- The multi-machine record is labelled beta in the README.
- README: a 15-line first example with its real output, and a "When something goes wrong" table.

## 0.3.0

**New**
- **One run record shared by several machines.** `c4a.init("postgresql://...")` keeps the record in PostgreSQL
  (`pip install "call4agents[postgres]"`), with the same table, UNIQUE indexes and format check as the SQLite file.
  A long action that is still running on one worker is not started again by another (the case in langgraph#7417).
  Every machine must pass the same secret; there is no local secret file for a shared record.
- Checks S1-S7 (`python -m tests.test_shared_record`) with a separate process per machine, and mutations for them.
  CI runs them on Linux, macOS and Windows against a throwaway local PostgreSQL.

**Fixed while building it**
- Approval keys contain a NUL separator, which PostgreSQL text cannot store. The PostgreSQL store escapes it
  reversibly (S7); SQLite records are unchanged.

## 0.2.1

Metadata only, no code changes: links to the website and the guides (Homepage, Documentation), more keywords and classifiers on PyPI, and a link to the guides in the README.

## 0.2.0

**New**
- **Adapters for Pydantic AI, the OpenAI Agents SDK and MCP** (`call4agents.adapters.pydantic_ai`, `.openai_agents`, `.mcp`). They leave the framework's context argument out of the key; plain `@c4a.effect` refuses it, because it changes on every call. They also take the run id from the framework: the conversation id, the run context or the MCP session id. Each has a copy-and-run example that CI runs against the real framework on Linux, macOS and Windows.
- **Undo:** `@c4a.effect(undo=...)` and `c4a.undo()` reverse a run's finished actions, newest first. Each undo runs once only, a crash half-way continues where it stopped, and a failed undo stops the walk and is "in doubt" until a person resolves it. Developers asked for this in Pydantic AI issues #9141, #4679 and #7247.
- **`exclude=`** on `@c4a.effect`: parameters left out of the key.
- **`call4agents report`:** prints your versions and a link to the issue form with them filled in. It sends nothing.
- **An animated 30-second demo** at the top of the README (`docs/demo.svg`), built from a real `quickstart` run.

**Checks added:** K20, P18, U1–U6, the adapter checks, and mutations for each (`python -m tests.mutations.run_kit_mutations`).

## 0.1.0 (first public release)

**Licence: Apache-2.0.** Companies can use, change and ship it, with a patent grant. The NOTICE file must be kept, so we stay credited, and section 6 gives no right to use the project's name.

**What it does**
- **Once-only actions** (`@c4a.effect`): a crash, retry or resume does not repeat an action. An action interrupted half-way is reported as "in doubt" instead of being repeated.
- **Approvals bound to exact arguments:** one "yes" covers one action, `c4a.deny` is enforced, and racing callers on one "yes" run once.
- **Idempotency keys for outside APIs** (`c4a.idempotency_headers()`, `idempotent_for=`).
- **Record, replay and diff** for model calls, keeping result types; `prove` for mutation-testing your own guards.
- **LangGraph / LangChain adapter;** the decorator also works in Pydantic AI, the OpenAI Agents SDK and plain Python.
- **Commands:** `quickstart`, `selftest`, `doctor`.

**For production**
- **On call:** `status`, `doubt [--fail-if-any]`, `resolve`, `archive`, `verify`, so nobody has to read the database.
- **Long-running systems:** a versioned record format, secret rotation (`old_secrets=`, `C4A_OLD_SECRETS`), and an atomic secret file for many processes.
- **Speed:** about 1.9 ms per new action on our test machine (one reused connection per thread).
- **Clear errors** for damaged or foreign record files, network drives, unstable arguments, generators, unnamed lambdas and results that cannot be recorded.
- **Late results** are recorded and reported, never hidden.
- **Safe replay:** a crafted record cannot make the decoder call a function.
