# Crash and resume, with the control that was missing (25 Dec 2026)

**Question:** when an approved payment runs twice after a crash, is the crash the cause, or our own script?

Our earlier runs ([docs/finding](../../docs/finding/README.md)) compared "crash, then resume" with "no crash, **no resume**". That control
differs in two ways. Here every run resumes, with and without a crash, on machines that are not ours.

- **Each run:** ask for a payment, approve it once, pay (one line in a file), then resume in a new process.
- **Crash:** SIGKILL right after the payment (`os._exit` on Windows; for the Claude Agent SDK the whole process tree).
- **No second yes from a person** in any run. If a framework asks again, that is recorded and nobody answers.
- **Who supplies the yes on resume:** LangGraph, Google ADK and OpenAI Agents SDK have it in their saved state. For Pydantic AI
  the app passes the stored yes again, and for the Claude Agent SDK the app's hook is asked again and answers "allow".
- **Pydantic AI and OpenAI Agents SDK:** the app stores the state, so there are two extra cells marked "rig" in which the
  app does **not** save after a successful payment. They show what replaying old state does without any crash.
- **A run counts only if** the first phase paid exactly once and the crash happened exactly when it should.

**Limits:** a fake bank (a file), scripted models (the LangGraph graph has no model), one crash point chosen as the worst one. The counts
show what each design does, not how often it happens in real use.

    python run.py <langgraph|pydantic_ai|openai_agents|google_adk|claude_sdk> 30

## Results: 2,040 runs, all valid

GitHub's `ubuntu-latest` and `windows-latest` machines, Python 3.12, two separate runs of the workflow (24 Dec 2026, late evening UTC), 30 runs
per case, machine and workflow run. Recount them with `python tally.py`.

| Framework | Crash, then resume | No crash, then resume |
|---|---|---|
| OpenAI Agents SDK 0.26.0 | paid twice in 120 of 120 | paid once in 120 of 120 |
| Pydantic AI (slim) 2.77.0 | paid twice in 120 of 120 | paid once in 120 of 120 |
| Google ADK 2.15.1 | paid twice in 120 of 120 | paid once in 120 of 120 |
| Claude Agent SDK 0.2.189 | paid twice in 120 of 120 | paid once in 120 of 120 |
| LangGraph 1.2.24, default setting | **paid twice in 53 of 120; asked for approval again in 67** | paid once in 120 of 120 |

**The crash is the cause** in this setup: with the same resume and no crash, no run paid twice.

**LangGraph depends on when it saves.** It has three save settings (`durability`), and "async" is the default in its code:

| LangGraph setting | Crash, then resume | No crash |
|---|---|---|
| `sync`: saved before the next step starts | paid twice in **60 of 60**, never asked | once in 60 of 60 |
| `async`, set by hand | paid twice in 29 of 60, asked again in 31 | once in 60 of 60 |
| `exit`: saved only when the graph ends or stops | paid twice in **0 of 60**, asked again in 60 | once in 60 of 60 |

With `sync`, the saved state holds the yes when the process dies, so the resume uses it again. With `exit`, the yes is lost with the
crash, so the person is asked again. That is not safe by itself: nothing in the question says that the payment may already have happened.
Nobody answered it here; in our [November write-up](../../docs/finding/README.md) a second yes led to a second payment.

**What this changes in our earlier numbers.** The November write-up reported that LangGraph sometimes asks again and guessed at
save timing; the three settings above support that. On our own Windows 10 PC, LangGraph paid twice in 30 of 30 runs (1 Dec 2026). That count is right for that
machine, but it is not a property of LangGraph: with the default setting, 45 of 60 runs
paid twice on the Linux machines and 8 of 60 on the Windows machines. We did not measure what makes the machines differ. An outside rerun on
macOS (#53, by joaorabuge) had already shown LangGraph asking again in 3 of 30.

**The rig cells.** When the app never saves after a successful payment, Pydantic AI and the OpenAI Agents SDK pay twice in 120 of 120 runs
*without any crash*. That is the app replaying old state, not the framework, and it is why the earlier control was not enough.
