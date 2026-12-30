# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""Experimental. A hook for coding agents (Claude Code): the same outside action does not run again without a question.

A coding agent can repeat a finished action when another session gets the same task, or when a compaction drops what was
done: the comment is posted twice, the deploy starts twice. This hook keeps a small record outside the conversation:

  PreToolUse          an outside action (a comment, a deploy, an HTTP POST, a tool that sends or pays) is claimed.
                      Never seen: the hook says nothing and the normal permission rules apply.
                      Seen before, or started with no result: the hook answers "ask", with the reason.
  PostToolUse         the action is marked done.
  PostToolUseFailure  marked failed (a retry is fine), or in doubt if the error is a timeout, a lost connection or an
                      interrupt: the action may have happened.

It never answers "allow". Reads, builds and tests are not recorded. The record holds a hash and a short label, never the
command itself, because commands can contain secrets. If the hook itself fails it says so on stderr and makes no decision.
Run: call4agents hook  (JSON on stdin)   |   call4agents hook --config  (prints the settings to add)"""
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

# "said": the same text again is a repeat. "code": a repeat only while the files are the same (a new version may deploy).
SAID = [("gh comment / create", r"gh\s+(pr|issue|release|gist|repo)\s+(comment|create|review|merge|close)\b"),
        ("gh api write", r"gh\s+api\s+graphql\b(?=.*\bmutation\b)|gh\s+api\s+(?!graphql\b)(?=.*(\s-X\s*(POST|PUT|PATCH|DELETE)|\s--method\s+(POST|PUT|PATCH|DELETE)|\s-[fF]\s|\s--(raw-)?field\b))(?!.*-X\s*GET)"),
        ("curl write", r"curl\b(?=.*(\s-X\s*(POST|PUT|PATCH|DELETE)|\s--request\s+(POST|PUT|PATCH|DELETE)|\s-d\b|\s--data|\s--json\b|\s-F\s|\s--form))(?!.*-X\s*GET)"),
        ("stripe write", r"stripe\s+\S+\s+(create|confirm|capture|cancel)\b"),
        ("send mail", r"(sendmail|mail|mutt)\s+-?\S")]
CODE = [("gh workflow run", r"gh\s+workflow\s+run\b"),
        ("publish", r"(npm|pnpm|yarn|cargo|poetry|uv)\s+publish\b|twine\s+upload\b|gem\s+push\b"),
        ("deploy", r"(vercel|netlify|fly|flyctl|firebase|railway|wrangler|serverless|sam|cdk|gcloud\s+\S+)\s+(\S+\s+)?deploy\b|vercel\b.*--prod\b"),
        ("infrastructure change", r"(terraform|tofu|pulumi)\s+(apply|destroy|up)\b|kubectl\s+(apply|delete|create)\b|helm\s+(install|upgrade)\b"),
        ("database migration", r"(alembic\s+upgrade|prisma\s+migrate\s+deploy|manage\.py\s+migrate|rails\s+db:migrate|flyway\s+migrate)\b")]
MCP_WRITE = re.compile(r"(^|_)(send|post|publish|pay|refund|transfer|charge|book|order|submit|reply|comment|invite|create|"
                       r"merge|deploy|trigger|purchase|forward)(_|$)", re.I)
LOCAL = re.compile(r"(^|_)(tabs?|draft|session|guide)(_|$)|claude-in-chrome", re.I)        # nothing leaves the machine
LOST = re.compile(r"tim(ed|e)[ -]?out|connection (reset|closed|aborted)|reset by peer|empty reply|broken pipe|gateway|"
                  r"exit code (28|52|56|124|137|143)\b|interrupted|\b50[234]\b", re.I)
START = r"(?:^|[;&|(\n]\s*|\b(?:sudo|npx|bunx|time|env)\s+|\b\w+=\S*\s+)"


def _segments(command):
    """The parts of a shell line, split on ; && || | and new lines, outside quotes."""
    out, cur, quote, i = [], "", None, 0
    while i < len(command):
        c = command[i]
        if quote:
            quote = None if c == quote and command[i - 1:i] != "\\" else quote
            cur += c
        elif c in "'\"":
            quote, cur = c, cur + c
        elif c in ";|&\n":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    return [" ".join(s.split()) for s in out + [cur] if s.strip()]


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n\s*\2\b", re.S)


def _with_files(seg, cwd):
    """The text of an action plus a hash of each file it names: the same command with a new body is a new action."""
    extra = []
    for word in re.findall(r"[^\s'\"=@]+", seg):
        p = Path(cwd, word)
        try:
            if p.is_file() and p.stat().st_size < 5_000_000:
                extra.append(hashlib.sha256(p.read_bytes()).hexdigest())
        except (OSError, ValueError):
            pass
    return seg + "".join(extra)


def actions(tool, tool_input):
    """[(label, kind, text)] for every outside action in this call; [] for a read, a build or a test."""
    if tool.startswith("mcp__"):
        name = tool.split("__")[-1]
        return [(name, "said", tool + json.dumps(tool_input, sort_keys=True))] if MCP_WRITE.search(name.replace("-", "_")) and not LOCAL.search(tool) else []
    if tool not in ("Bash", "PowerShell"):
        return []
    command, bodies = str(tool_input.get("command", "")), []
    command = HEREDOC.sub(lambda m: bodies.append(m.group(3)) or " <<" + hashlib.sha256(m.group(3).encode()).hexdigest() + "\n", command)
    found = []
    for seg in _segments(command):
        for kind, rules in (("said", SAID), ("code", CODE)):
            for label, rx in rules:
                if re.search(START + "(?:" + rx + ")", seg, re.S) and "--help" not in seg and "--dry-run" not in seg:
                    # a variable gets its value elsewhere in the line, so the whole line is the action
                    found.append((label, kind, command if "$" in seg else seg))
                    break
    return found


def _code_state(cwd):
    def git(*a):
        return subprocess.run(("git", *a), cwd=cwd, capture_output=True, timeout=5).stdout
    try:
        return hashlib.sha256(git("rev-parse", "HEAD") + git("diff", "HEAD") + git("status", "--porcelain")).hexdigest()
    except Exception:  # noqa: BLE001 - no git: the text alone decides
        return ""


def _open():
    p = Path(os.environ.get("C4A_HOOK_DB") or Path.home() / ".call4agents" / "hook.sqlite")
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(p), timeout=10, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS action (key TEXT PRIMARY KEY, label TEXT, state TEXT, at REAL, session TEXT, call TEXT)")
    return db


def _keys(event):
    cwd, code, out = event.get("cwd") or os.getcwd(), None, []
    for label, kind, text in actions(event.get("tool_name", ""), event.get("tool_input") or {}):
        if kind == "code" and code is None:
            code = _code_state(cwd)
        raw = json.dumps([cwd, _with_files(text, cwd), code if kind == "code" else ""])
        out.append((hashlib.sha256(raw.encode()).hexdigest(), label))
    return out


def handle(event, now=None):
    """The JSON answer for one hook event, or None (no decision)."""
    now, name, keys = now or time.time(), event.get("hook_event_name"), _keys(event)
    if not keys:
        return None
    db = _open()
    try:
        if name == "PreToolUse":
            repeats = []
            db.execute("BEGIN IMMEDIATE")            # two copies of one session: only one can claim
            for key, label in keys:
                row = db.execute("SELECT state, at, session, call FROM action WHERE key=?", (key,)).fetchone()
                if row and row[0] == "started" and row[3] and row[3] == event.get("tool_use_id"):
                    continue                         # the hook fired twice for one call
                if row and row[0] != "failed":
                    repeats.append((label, *row[:3]))
                else:
                    db.execute("REPLACE INTO action VALUES (?,?,?,?,?,?)",
                               (key, label, "started", now, event.get("session_id"), event.get("tool_use_id")))
            db.execute("ROLLBACK" if repeats else "COMMIT")     # a refused line claims nothing
            if not repeats:
                return None
            label, state, at, session = repeats[0]
            when = time.strftime("%d %b %H:%M", time.localtime(at))
            where = "in this session" if session == event.get("session_id") else "in another session"
            what = (f"already ran {where} on {when}" if state == "done" else
                    f"was started {where} on {when} and no clear result was recorded, so it may have happened")
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny" if os.environ.get("C4A_HOOK_MODE") == "deny" else "ask",
                "permissionDecisionReason": f"call4agents: this exact action ({label}) {what}. Check the outside "
                                            f"system before you run it again."}}
        error = str(event.get("error", ""))
        state = ("done" if name == "PostToolUse" else
                 "doubt" if event.get("is_interrupt") or LOST.search(error) else "failed")
        for key, label in keys:
            db.execute("REPLACE INTO action VALUES (?,?,?,?,?,?)",
                       (key, label, state, now, event.get("session_id"), event.get("tool_use_id")))
    finally:
        db.close()
    return None


def config():
    hook = [{"matcher": "Bash|PowerShell|mcp__.*", "hooks": [{"type": "command", "command": "call4agents hook", "timeout": 15}]}]
    return {"hooks": {"PreToolUse": hook, "PostToolUse": hook, "PostToolUseFailure": hook}}


def main(argv=None):
    if "--config" in (sys.argv[2:] if argv is None else argv):
        print(json.dumps(config(), indent=2))
        return 0
    try:
        answer = handle(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Exception as e:  # noqa: BLE001 - a broken hook must not decide anything
        print(f"call4agents hook: no decision ({type(e).__name__}: {e})", file=sys.stderr)
        return 0
    if answer:
        print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
