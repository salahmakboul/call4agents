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

Results will be added here after the runs have been checked by hand.
