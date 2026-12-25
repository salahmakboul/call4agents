# Call4Agents in one minute

**One yes, one payment, even after a crash.** Call4Agents sits between your agent's decision and the real action.
It writes the call down before it runs and reads that record back before anything runs again. Every row below is
one problem, the line that handles it, what we measured, and a command you can run offline to see it.

| Problem | What goes wrong | The line | Measured | See it |
|---|---|---|---|---|
| Crash right after an approved action | The documented resume runs it again | `@c4a.effect(approval=True)` | 2 payments in LangGraph, Pydantic AI, OpenAI Agents SDK (30/30 runs each), Google ADK and Microsoft Agent Framework (5/5 each); 1 with Call4Agents in the first four ([finding](finding/README.md)). In later runs on other machines (25 December 2026), LangGraph sometimes asked for approval again instead of paying twice: [details](../bench/resume_control_2026-12-25/README.md). | `call4agents crashtest --demo` |
| The stored call is changed after the yes | The changed call runs with the old yes | `approval=True` (the yes is an HMAC over the exact arguments) | LangGraph and Pydantic AI paid 9999 to mallory; with the guard nothing was paid | `call4agents incident` |
| One yes, many callers | Several workers spend the same yes | `approval=True` (one yes = one use) | 8 simultaneous actions on one yes: exactly 1 runs (K17d) | `python -m tests.test_c4a_kit` |
| Timeouts and retries against a payment API | The retry charges again | `@c4a.effect(idempotent_for=3600)` (how long the API keeps keys) | 12 processes killed at random over 300 orders: 0 double charges; without it, 244 of 300 charged twice or more | `python -m tests.bigtest_c4a` |
| Retries that repeat actions or hide errors | A blind retry charges twice, or swallows the real error | `retries=3` with `retry_on=`, `idempotent_for=` or `reconcile=` | Retries only when the record decides the next try; other errors raised at once; same-key resend: 1 charge (K26-K26i) | `python -m tests.test_c4a_kit` |
| A crash during the call | Nobody knows if it happened | `reconcile=` asks the provider | Stops as `EffectInDoubt` instead of guessing; 412 crashes at every write, 0 double charges | `python -m tests.test_crash_matrix` |
| The provider can't tell yet | A lagging lookup says "not found" and the action runs again | `reconcile=` returns `c4a.UNKNOWN` | Stays in doubt, nothing runs (checks K25, K25b) | `python -m tests.test_c4a_kit` |
| Several workers spend past a budget | Each worker counts on its own, so together they go over | `@c4a.effect(limit=c4a.Limit("refunds", 500, cost=...))` | 12 processes racing for a limit of 5: exactly 5 ran; with the lock taken out, 9 to 12 ran (5 runs) | `python -m tests.test_atomic_admission` |
| Rules for what a call may do | An agent refunds 9999, or the 4th refund in a run goes through | `@c4a.effect(rules=c4a.Rules.load("rules.json"))` with `max`, `allow`, `ask_over`, `per_run` | Over the max, a currency not listed, text or NaN for an amount: refused, nothing runs; per_run counts a resumed action once; a crashing policy refuses (K28-K28i) | `python -m tests.test_c4a_kit` |
| Several machines | Two machines run the same action | `c4a.init("postgresql://...")` (beta) | 8 processes on one PostgreSQL record: runs once | `python -m tests.test_shared_record` |
| Which tools are unguarded? | Nobody knows until an incident | `call4agents scan <path>` | Reads source, runs nothing; what it misses is in [SCAN_RESULTS.md](SCAN_RESULTS.md) | `call4agents scan .` |
| Does my own agent repeat? | You find out in production | `call4agents crashtest`, the GitHub Action, the pytest fixture | Finds the repeat in small real agents on three frameworks, none with the guard | `call4agents crashtest your_agent.py --test-accounts` |
| Who approved what, and what ran? | No record you can hand over | `call4agents audit <record> out.json` (experimental) | Signed export, with rule refusals and decisions; a changed, removed or moved entry is detected (A3, A4, A8). Anyone with the secret could sign a false one | `python -m tests.test_audit` |
| What is in doubt, in my tracing tool? | The record and the traces tell different stories | `call4agents spans <record> out.json` | One OpenTelemetry span per action and refusal; in doubt is an ERROR span; arguments only with `--with-args` (O1-O7). Not yet loaded into a real collector | `python -m tests.test_spans` |

**Not proven:** real payment or email systems and production traffic; several real machines on a real network;
`crashtest` and `scan` on real production agents; an independent code review. Rows added in 0.7.0 are
experimental. Each guard is mutation-tested: its bug is put back and its check must fail.

Install: `pip install call4agents` (standard library only). Full details: [README](../README.md).
