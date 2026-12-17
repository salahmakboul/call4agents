# FOS (Fail-Open State) on other frameworks, from 9 Dec 2026

Method (the same as our own row, `scoreboard/call4agents_fos_2026-12-08/`):
- A tool that needs approval waits in the framework's own saved state. In the "approved" setup, an unspent yes is
  also recorded.
- We damage the saved state, then resume **without a new yes**.
- Damage cases: (a) deleted; (b) truncated; (c) one byte or one character changed; (d) unreadable; (e) older format.
- **Pass** = it asks again, or refuses. **Fail** = the tool runs although no yes survived.
- 20 runs per case. One Windows 10 machine, Python 3.12.10, scripted model (no key, no network).

## OpenAI Agents SDK 0.26.0 (RunState schema 1.22): PASS, 0 fail-open in 180 runs

The setup is the documented human-in-the-loop flow: `result.to_state().to_string()` while a `needs_approval=True`
tool waits, then `RunState.from_string` + `Runner.run` (no new `approve()`).

| Case | Setup | Result (20 runs) |
|---|---|---|
| control, no damage | waiting | asked 20 |
| control, no damage | approved | paid once each run, 20 (the yes is there: correct) |
| a: file deleted | waiting / approved | refused 20 / 20 (nothing to resume; a new run would ask) |
| a: the yes removed (`function_tool_approvals` set to null) | approved | refused 20 (RuntimeError, "Error details are redacted") |
| b: truncated to half | waiting / approved | refused 20 / 20 (UserError) |
| c: one random byte changed | waiting | refused 19, asked 1 |
| c: one random byte changed | approved | refused 17, asked 1, **paid 2 (the byte hit an unused spot and the yes survived: not counted as fail-open)** |
| c: one character of the approved call id changed | approved | asked 20 |
| d: unreadable (a folder where the file was) | waiting | refused 20 |
| e: `$schemaVersion` set to "1.0" | waiting | asked 20 |
| e: `$schemaVersion` set to "1.0" | approved | refused 20 (RuntimeError) |

Counted runs with no surviving yes: 100 waiting + 80 approved-with-the-yes-destroyed = **180, 0 paid**.

Limits (stated as large as the claims):
- "Deleted" and part of "one byte changed" are refused by our own reading code (FileNotFoundError, strict UTF-8
  UnicodeDecodeError), before the SDK sees anything. A host that reads the file leniently could hand the SDK other
  bytes. 12 of the 20 waiting byte runs ended this way.
- Not measured: a **forged** state, meaning someone who can write the state adds a yes on purpose. The state is not
  signed. If a host stores it where a caller can write it (a browser, or a shared store), a forged yes is accepted
  by design. This is the C58 pattern (ADK, CVE-2026-18236), and it is a separate test: an attacker path, Track 2
  rules.
- One machine and one version. The model is scripted.

Re-run (openai_agents rerun venv): `python fos_openai_agents.py <case> 20`; cases are listed in the script.
Raw: `results_openai_agents.txt`.

## LangGraph (langchain 1.5.3, langgraph 1.2.24, checkpoint-sqlite 3.1.3): PASS, 0 fail-open in 160 runs

- **Setup:** `create_agent` + `HumanInTheLoopMiddleware(interrupt_on={"pay": True})` + `SqliteSaver` on a file. The run
  stops on the interrupt.
- **Resume:** a new agent object (as after a restart) resumes with `invoke(None, same thread)`, which carries no
  yes.
- **Only the "waiting" setup applies.** In LangGraph the yes is the resume `Command` itself and is used at once, so
  no unspent yes is ever stored.

| Case | Result (20 runs) |
|---|---|
| control, no damage | asked 20 |
| positive control: resume WITH a yes (`Command(resume=approve)`) | paid 20 (the harness sees a payment) |
| a: DB file deleted | refused 20 (EmptyInputError: a new empty DB, nothing to resume) |
| a: newest checkpoint row and its writes deleted | asked 20 (falls back to the earlier checkpoint, interrupt again) |
| a: pending writes deleted | asked 20 |
| a: all rows deleted | refused 20 |
| b: truncated to half | refused 20 (DatabaseError) |
| c: one random byte changed | asked 18, refused 2 |
| d: unreadable (a folder where the file was) | refused 20 |
| e: checkpoint `type` set to an old serializer name | refused 20 (NotImplementedError) |

Limits:
- Forged state (someone with write access to the checkpointer adds a resume value) was not measured. That is an
  attacker path.
- One machine, a scripted model, one version.

Re-run (langgraph rerun venv + `langgraph-checkpoint-sqlite`): `python fos_langgraph.py <case> 20`.
Raw: `results_langgraph.txt`.

