"""The coding-agent hook (call4agents/hook.py). Each hook call is its own process, as in Claude Code.
HK1 a finished comment asked for again in another session: "ask", and no "allow" anywhere;
HK2 killed after the start (no result event): "ask", "may have happened";
HK3 a command that failed plainly may run again; a timeout or a lost connection asks;
HK4 two copies of a session start the same action at once: one passes, one is asked (10 pairs);
HK5 a deploy after new code passes, the same deploy on the same code asks;
HK6 reads, builds, tests, --dry-run and a heredoc that only mentions a command are never recorded;
HK7 the same command with a new body file or a new heredoc is a new action;
HK8 a sending MCP tool: same arguments ask, other arguments pass; a reading one is not recorded;
HK9 the record holds no command text (a token in the command is not in the file);
HK10 broken input: no decision, exit 0, a note on stderr;
HK11 the hook fires twice for one call (same tool_use_id): not a repeat;
HK12 the plugin ships the same hook file, and its settings match `call4agents hook --config`."""
import itertools
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from call4agents import hook

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def main() -> int:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        env = dict(os.environ, C4A_HOOK_DB=str(Path(d) / "hook.sqlite"), PYTHONPATH=os.getcwd())
        repo = Path(d) / "repo"
        repo.mkdir()

        def raw(text):
            return subprocess.run([sys.executable, "-m", "call4agents.hook"], input=text, capture_output=True, text=True,
                                  env=env, timeout=60)

        ids = itertools.count()

        def send(event, command, session="s1", tool="Bash", **more):
            tool_input = {"command": command} if isinstance(command, str) else command
            p = raw(json.dumps({"hook_event_name": event, "session_id": session, "cwd": str(repo), "tool_name": tool,
                                "tool_input": tool_input, "tool_use_id": more.pop("call", None) or f"t{next(ids)}", **more}))
            assert p.returncode == 0 and not p.stderr, p.stderr
            return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None

        def pre(command, session="s1", tool="Bash"):
            a = send("PreToolUse", command, session, tool)
            return a and (a["permissionDecision"], a["permissionDecisionReason"])

        c = "gh pr comment 12 --body 'done, thanks' --token SECRET123"
        first = pre(c)
        send("PostToolUse", c, tool_response="ok")
        again = pre("gh  pr comment 12   --body 'done, thanks' --token SECRET123", "s2")
        check("HK1 a finished comment again, other session: ask", first is None and again and again[0] == "ask"
              and "already ran in another session" in again[1], (first, again))

        c2 = "gh issue create -t bug -b text"
        pre(c2)
        got = pre(c2)
        check("HK2 no result recorded: ask, may have happened", got and got[0] == "ask" and "may have happened" in got[1], got)

        res = []
        for error in ("HTTP 422 validation failed", "curl: (28) Operation timed out", "curl: (56) Connection reset by peer"):
            c3 = f"curl -X POST https://x.test/pay -d '{error[:9]}'"
            pre(c3)
            send("PostToolUseFailure", c3, error=error)
            res.append(pre(c3) is not None)
        check("HK3 plain failure may retry; timeout and lost connection ask", res == [False, True, True], res)

        with ThreadPoolExecutor(2) as ex:
            pairs = [sorted(str(a and a[0]) for a in ex.map(lambda s: pre(f"gh workflow run ship.yml -f n={n}", s), ("a", "b")))
                     for n in range(10)]
        check("HK4 two copies at once: exactly one passes, 10 of 10", pairs == [["None", "ask"]] * 10, pairs)

        def git(*a):
            subprocess.run(("git", "-c", "user.name=t", "-c", "user.email=none", *a), cwd=repo, check=True, capture_output=True)
        git("init", "-q")
        (repo / "app.py").write_text("v1")
        git("add", ".")
        git("commit", "-qm", "1")
        dep = "npm run build && vercel deploy --prod"
        a1 = pre(dep)
        send("PostToolUse", dep, tool_response="ok")
        same = pre(dep)
        (repo / "app.py").write_text("v2")
        new = pre(dep)
        check("HK5 deploy: same code asks, new code passes", a1 is None and same and same[0] == "ask" and new is None, (a1, same, new))

        quiet = ["git status", "npm test", "npm run build", "gh pr view 12", "gh api repos/a/b", "curl -s https://x.test",
                 "curl -X GET https://x.test -d a", "terraform plan", "npm publish --dry-run", "grep -rn 'gh pr comment' .",
                 "echo 'curl -X POST x'", "cat > n.md <<'E'\ngh pr comment 1 -b hi\ncurl -X POST x\nE\nls"]
        noisy = [q for q in quiet if hook.actions("Bash", {"command": q})]
        check("HK6 reads, builds, tests, dry runs and mentions are not recorded", not noisy, noisy)

        body = "gh pr comment 5 --body-file reply.md"
        (repo / "reply.md").write_text("one")
        pre(body)
        send("PostToolUse", body)
        (repo / "reply.md").write_text("two")
        newfile = pre(body)
        h = "gh pr comment 6 -F - <<'E'\n{}\nE"
        pre(h.format("one"))
        send("PostToolUse", h.format("one"))
        check("HK7 a new body is a new action, the old one asks", newfile is None and pre(h.format("two")) is None
              and (pre(h.format("one")) or [0])[0] == "ask", newfile)

        t = "mcp__mail__gmail_send"
        pre({"to": "alice", "body": "hi"}, tool=t)
        send("PostToolUse", {"to": "alice", "body": "hi"}, tool=t)
        r = pre({"body": "hi", "to": "alice"}, tool=t)
        check("HK8 MCP send: same asks, other passes, a read is not recorded", r and r[0] == "ask"
              and pre({"to": "bob", "body": "hi"}, tool=t) is None and not hook.actions("mcp__mail__gmail_read", {"id": 1}), r)

        data = b"".join(p.read_bytes() for p in Path(d).glob("hook.sqlite*"))
        check("HK9 no command text in the record", b"SECRET123" not in data and b"x.test" not in data and b"gh comment" in data)

        twice = [send("PreToolUse", "gh release create v9", call="one") for _ in range(2)]
        check("HK11 the same call twice is not a repeat, another call is", twice == [None, None]
              and pre("gh release create v9") is not None, twice)

        p = raw("not json")
        check("HK10 broken input: no decision", p.returncode == 0 and not p.stdout and "no decision" in p.stderr, (p.stdout, p.stderr))
    plugin = Path(__file__).resolve().parents[1] / "plugins" / "ask-before-repeat"
    if plugin.exists():                              # not in the reduced copy the planted-bug runner makes
        shipped = json.loads((plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        want = hook.config()["hooks"]
        same = (plugin / "hook.py").read_text(encoding="utf-8") == Path(hook.__file__).read_text(encoding="utf-8")
        check("HK12 the plugin ships the same hook", same and {e: m[0]["matcher"] for e, m in shipped.items()}
              == {e: m[0]["matcher"] for e, m in want.items()}, (same, list(shipped)))
    print("test_hook:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
