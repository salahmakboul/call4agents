# Script and shot list (final) - Call4Agents video, 1 Dec 2026

Sound-off first: no voice. Story is carried by the big on-screen text and a caption bar (the caption bar lines are
exactly the `.srt` lines). Sound = synthesised music bed + effects (see ASSETS.md).
Every sentence below is in `src/make_video.py`, function `words()`. `[N]` = the 6-fw cut shows the first value, the
5-fw cut the second. Line numbers refer to `c4a-company/launch_2dec/SIGNOFF.md` (S) and `SIGNOFF_TEXTS.md` (T).

## Master (1920x1080, 77.5 s)

| Time | Shot | On screen (big text / labels) | Caption bar (= .srt) | Sound |
|---|---|---|---|---|
| 0.0-4.5 | HOOK, paper | tag "A TEST · stub model · fake bank · real process kill"; "We crashed an AI agent right after an approved payment." then red "On resume, it paid twice." | "A test, not a real incident: a stub model, a fake bank (a file), a real process kill." | pop, stamp |
| 4.5-21.0 | PROBLEM, ink. Left: 5 steps with icons. Right: "fake bank · payments.txt" ledger | tag "NO GUARD · framework default"; 1 "Agent asks: pay 10 to alice / stub model with scripted answers"; 2 "A person says yes / the framework's approval step"; 3 "Tool pays 10 to alice / fake bank: a line in payments.txt" -> ledger row 1; 4 "Process hard-killed / right after the payment, no cleanup" (shake + red flash); 5 "Resumed as the docs describe / the approved call runs again" -> row 2, both rows red, stamp PAID TWICE, "documented at-least-once behaviour" | six lines, one per beat: "1. The agent asks to pay 10 to alice. Its model is a stub with scripted answers." / "2. A person approves the payment." / "3. The tool pays. The bank is fake: each payment is a line in a file." / "4. We hard-kill the process right after the payment, before the framework saves anything." / "5. We resume it the way the framework's docs describe. The approved call runs again." / "Paid twice. Not a bug report: this is documented at-least-once behaviour." | pop, coin, kill hit (music continues), coin, stamp |
| 21.0-38.0 | PROOF, ink. Signed headline + one row per framework, one red square per saved crash run | "We crashed an agent on [6/5] frameworks / right after an approved payment. / On resume, every one paid twice."; rows LangGraph 30 of 30, Pydantic AI 30 of 30, OpenAI Agents SDK 30 of 30, Google ADK 10 of 10, Microsoft Agent Framework 10 of 10, [Claude Agent SDK 30 of 30 - 6-fw only]; "Crash runs: [140/110] of [140/110] paid twice · no crash: [140/110] of [140/110] paid once"; setup line in full (below) | "We ran the same test on [6/5] agent frameworks." / "[140/110] of [140/110] crash runs paid twice. Without a crash, [140/110] of [140/110] paid once." / "Versions newest on PyPI on 30 Nov 2026. Stub models, a fake bank, one Windows machine." | ticks per row, stamp |
| 38.0-42.5 | GUARD SETUP, ink, code card "your_agent.py" | "Same run. Call4Agents on the payment tool."; code: `import call4agents as c4a` / `pay = c4a.effect(pay, name="pay", approval=True)` / `c4a.approve("pay", amount=10, to="alice")` / `# the person's yes, bound to these arguments` | "Same agent, same crash. Now Call4Agents wraps the payment tool and records the person's yes." | pop, ticks; music turns to major |
| 42.5-53.5 | GUARDED RUN, same layout, faster | tag "WITH CALL4AGENTS 0.7.3"; steps 1-4 as before; 5 "Resumed the same way / Call4Agents: it may already have run" (amber); ledger: 1 green row, "in doubt: it may already have run", "not paid again", "The resume stopped; a person decides.", stamp PAID ONCE | "Ask, yes, pay, hard-kill: the same steps as before." / "On resume, Call4Agents sees the payment may already have run. It does not pay again." / "The resume stopped; a person decides. One payment." | pop, coin, kill hit, in-doubt tone, stamp, chime |
| 53.5-61.5 | GUARD COUNT, ink, one green square per guarded crash run | "With Call4Agents 0.7.3 on the same tool:" / "[180/150] of [180/150]" / "crash runs made 1 payment." / "The resume stopped; a person decides." / "It does not finish the payment by itself. Controls: [30/25] of [30/25] paid once." | "With Call4Agents 0.7.3 on the same tool: 1 payment in [180/150] of [180/150] crash runs." / "It does not finish the payment by itself. Controls with no crash: [30/25] of [30/25] paid once." | stamp, ticks, chime |
| 61.5-72.5 | CTA, paper, terminal card | "Crash-test your own agent."; `$ pip install call4agents`, `$ call4agents crashtest --demo`, `$ call4agents crashtest your_agent.py --test-accounts`; "crash test is experimental · use test accounts, never real ones"; "github.com/salahmakboul/call4agents" | "Try it on your own agent: install it, then run the crash test demo." / "Point it at your agent script, with test accounts, never real ones. Open source on GitHub." | ticks, pop |
| 72.5-77.5 | END, paper (no caption bar) | logo + "call4agents"; "One yes. One payment. Even after a crash."; URL; footnote "Numbers: saved run records, measured 30 Nov 2026 · Call4Agents 0.7.3 · stub models, fake bank, one Windows machine" | .srt only: "Call4Agents. One yes. One payment. Even after a crash." | pop, chime, fade out |

Setup line on the proof screen (S 47-49, with the 1 Dec date from T 65-66/100-104):
"[140/110] of [140/110] crash runs, 30 Nov 2026 versions (newest on PyPI that day), stub models, a fake bank (a file),
one Windows machine, each resumed the way its docs describe. Controls with no crash: 1 payment in [140/110] of [140/110]."

## Short (1080x1080, 29.3 s; for X and Bluesky)

| Time | Shot | On screen | Caption bar (= .srt) |
|---|---|---|---|
| 0.0-3.4 | HOOK, paper | tag "A TEST · stub model · fake bank · real process kill"; "We crashed an AI agent / right after an / approved payment." red "On resume, / it paid twice." | "A test: stub model, fake bank, real process kill." |
| 3.4-11.7 | PROBLEM, ink, steps + ledger | "Asks: pay 10 to alice", "A person says yes", "Pays (fake bank)" (row 1), "Process hard-killed" (shake/flash), "Resumed as docs describe" (row 2, both red), stamp PAID TWICE | "The agent asks to pay. A person says yes. It pays." / "We hard-kill it, then resume it as the docs describe. It pays again." |
| 11.7-18.7 | PROOF, ink, one red square per crash run | "On [6/5] agent frameworks:" "[140/110] of [140/110]" "crash runs paid twice."; framework names; "No crash: [140/110] of [140/110] paid once."; "stub models · fake bank (a file) · one Windows machine" | "Versions newest on PyPI on 30 Nov 2026. Documented at-least-once behaviour, not a bug report." |
| 18.7-24.7 | GUARD, ink, green squares | "With Call4Agents 0.7.3:" "[180/150] of [180/150]" "crash runs made 1 payment." "The resume stopped; a person decides." | "Same tool, same crash: 1 payment in [180/150] of [180/150]. The resume stopped; a person decides." |
| 24.7-29.3 | CTA, paper | logo, "call4agents", `$ pip install call4agents`, `$ call4agents crashtest --demo`, URL, "One yes. One payment. Even after a crash." | "Crash-test your own agent, with test accounts." |

## Every number on screen and where it is signed

| Number on screen | Cut | Counted from (data.py) | Signed in |
|---|---|---|---|
| 6 frameworks | 6fw | folders with crash runs that paid twice | S 149 ("6 frameworks ... 2 Dec only"), S 242 |
| 5 frameworks | 5fw | same, Claude folders left out | S 151 (any day) |
| 140 of 140 crash runs paid twice | 6fw | `*/crash_NN.json` kind crash, payments == 2 | S 149, S 237; 1 Dec rerun: T 59-64 |
| 140 of 140 controls paid once | 6fw | kind control, payments == 1 | S 149, S 238; T 59-64 |
| 110 of 110 / 110 of 110 | 5fw | same without claude_agent_sdk | S 151, S 237-238; T 61 |
| per row 30 of 30 (LangGraph, Pydantic AI, OpenAI Agents SDK), 10 of 10 (Google ADK, Agent Framework) | both | per folder | S 152 (any day) |
| Claude Agent SDK 30 of 30 | 6fw | claude_agent_sdk | S 150 (2 Dec only) |
| 180 of 180 crash runs made 1 payment, resume in doubt | 6fw | `*_guarded/` kind crash (crash_back1 excluded), payments == 1, guard calls all EffectInDoubt | S 153, S 96-99, S 239 |
| 150 of 150 | 5fw | same without Claude | S 154, S 100 |
| controls 30 of 30 / 25 of 25 | 6fw / 5fw | `*_guarded/` kind control, payments == 1 | S 153 / S 154, S 100 |
| 0.7.3 (Call4Agents version of the runs) | both | `result.call4agents.version` of every guarded run must be 0.7.3 | S 96, S 155; T 103 |
| 30 Nov 2026 (versions newest on PyPI that day; measured) | both | every run file `date` must be 2026-11-30 | T 65-66, T 100-104 (option A applied 1 Dec) |
| 10 -> alice (one payment of 10 to alice) | both | example only (not counted): the payee saved in the 5 non-Claude rows' records | S 78-79 (payee saved for 5 frameworks; never "paid alice twice" for the Claude row - the video never ties alice to a named framework) |
| stub models, fake bank (a file), one Windows machine | both | - | S 48, S 155 |

Wording sources: "documented at-least-once behaviour, not a bug report" S 56-57; "The resume stopped; a person decides"
and "It does not finish the payment by itself" S 96-99; "hard-killed ... (no cleanup code runs), before the
framework saves anything" T 30 and T 220; "One yes. One payment. Even after a crash." brand/BRAND.md (fixed line).

## Commands shown (checked on call4agents 0.8.0 from PyPI, scratch venv, 1 Dec)
- `pip install call4agents` -> 0.8.0 installed (`pip show`: Version 0.8.0).
- `call4agents crashtest --demo` -> runs, exit 0 (prints "call4agents crashtest (experimental)").
- `call4agents crashtest your_agent.py --test-accounts` -> usage line of 0.8.0: `call4agents crashtest --demo | <agent script> --test-accounts [...]`.
- The code card (`c4a.effect(pay, name="pay", approval=True)`, `c4a.approve("pay", amount=10, to="alice")`) is the
  call the runs used (`runs_2026-12-01/scripts_guarded/c4a_guard.py`); also checked on 0.8.0: before the yes
  `ApprovalRequired`, after it 1 payment, a repeat call does not pay again.
