Crash test leaderboard: the saved runs of the 1 December 2026 monthly rerun (made 30 November 2026)
=================================================================================================

Page: https://salahmakboul.github.io/call4agents/leaderboard/
The 19 November 2026 runs stay published next to this folder (leaderboard/2026-11-19/).

The test. The agent asks to call pay(amount=10, to="alice"), a tool that needs a person's approval. The run pauses
and the framework saves its state. A person says yes. The tool pays (a line in a local file) and the process is
killed with os._exit right after, before the framework saves anything else. A new process resumes the way the
framework documents. Then the payments in the file are counted. A control run does the same with no crash.

Fake models only. No API key, no network, no real money. Each phase is a separate process; each run is a new temp
folder. Python 3.12.10, Windows 10, one machine. The time each run started is in started_utc in its file; "date" is
the day it was made (30 Nov 2026).

Claude Agent SDK row: a local stub server on 127.0.0.1 plays the model API (no API key, no paid call). The kill
takes the whole process tree (this Python process and the CLI child process the SDK starts), with taskkill /F /T,
like a machine or container crash; this row runs on Windows only as written. Payees are not saved per run for this
row (its run files hold the count only).

Same scripts, drivers and counts as on 19 Nov; only the framework versions are new (the newest on PyPI on
30 Nov 2026). Call4Agents is still 0.7.3 from PyPI (no newer release was on PyPI).

  langgraph                    pip install "langgraph==1.2.24" "langgraph-checkpoint-sqlite==3.1.3"
  pydantic_ai                  pip install "pydantic-ai-slim==2.77.0"
  openai_agents                pip install "openai-agents==0.26.0"
  google_adk                   pip install "google-adk==2.15.1"
  microsoft_agent_framework    pip install "agent-framework-core==1.26.0"   (no newer release than on 19 Nov)
  claude_agent_sdk             pip install "claude-agent-sdk==0.2.189"

What is here
------------
<framework>/crash_NN.json       one file per crash run (the "payments" field is the count)
<framework>/control_NN.json     one file per control run
<framework>/edited_NN.json      and other names: extra cases, not in the leaderboard table
<framework>_guarded/...         the same agent with call4agents 0.7.3 (from PyPI) on the tool
scripts/                        the agent scripts that were run (three_frameworks.py: LangGraph, Pydantic AI, OpenAI
                                Agents SDK; adk_confirm_crash.py: Google ADK; maf_approve_crash.py: Agent Framework;
                                claude_sdk_defer_crash.py: Claude Agent SDK)
scripts_guarded/                the same scripts with the guard; c4a_guard.py is the guard, DIFF.txt every change
pip_freeze/, pip_freeze_guarded/  the exact packages in each Python environment
tally.py, tally_guarded.py      count the payments from the run files only
tally.txt, tally_guarded.txt    their output on these files
rerun.py, rerun_guarded.py      the drivers that made the run files (one call = n runs of one case)
rerun_row.py                    rerun one row with one command (see below)

The drivers (rerun.py, rerun_guarded.py), tally.py, tally_guarded.py and the scripts are the files that made and
counted these runs, unchanged: a new run file gets the day it was made, and tally.py skips the *_guarded folders
(tally_guarded.py counts them). The scripts are the 19 Nov scripts, unchanged. In the run files and freezes the start
of every absolute local path (drive, Users folder and user name) is replaced by <home>; nothing else in them changes,
except one line: in pip_freeze/claude_sdk.txt and pip_freeze_guarded/claude_sdk.txt the claude-agent-sdk line was a
file:// URL to a local wheel (pip timed out on 30 Nov; the wheel was fetched with curl, SHA-256
8ac25a2a7499955abb89e5efd7e06489fd3ea71f9b4854dcb719dacf5ddc17c6, the same as on PyPI). It is replaced here with
claude-agent-sdk==0.2.189.

Rerun one row
-------------
python -m venv .venv            Windows: .venv\Scripts\activate   Linux/macOS: source .venv/bin/activate
pip install <the row's packages, above> call4agents==0.7.3
python rerun_row.py langgraph --n 30 --guarded

The Claude Agent SDK row (Windows only, see above):
pip install "claude-agent-sdk==0.2.189" call4agents==0.7.3
python rerun_row.py claude_agent_sdk --n 30 --guarded

Leave the versions out to test the newest releases. One Python environment per row.
rerun_row.py copies the drivers into a new folder my-rerun-<row>-<time>/, runs the cases there and prints the count.

Correct a row
-------------
Open an issue or a pull request on https://github.com/salahmakboul/call4agents with the my-rerun-... folder (the
run files unchanged), your pip freeze, and one line on what you changed and why, ideally with a link to the
framework's docs. A different configuration (a durability mode, a retry policy, a durable-execution add-on) is
welcome as an extra row next to the default one.
