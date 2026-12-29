# Coding agents: ask before the same outside action runs again (experimental)

A coding agent can repeat something it already finished, for example when a second session gets the same task, when a second copy
of a session is still alive, or when a compaction drops what was done. Tests and builds can run twice without harm. A comment, a deploy or
a payment can't.

People have reported it (some of these versions are older, and some reports are closed):
- resumed agents that made commits nobody approved: [claude-code #77684](https://github.com/anthropics/claude-code/issues/77684)
- two live copies of one session, both committing and pushing: [claude-code #75761](https://github.com/anthropics/claude-code/issues/75761)
- Slack messages sent again after compaction: [hermes-agent #48855](https://github.com/NousResearch/hermes-agent/issues/48855)

`call4agents hook` is a small hook for Claude Code. It keeps a record outside the conversation, so the model does not
have to remember. When the same outside action comes again, it stops and asks you.

## Set it up

In Claude Code 2.1.275 or later:

```
/plugin install ask-before-repeat --marketplace salahmakboul/call4agents
```

Without the plugin: `call4agents hook --config` prints a `hooks` block for `.claude/settings.json` in your project.

## What it does

| Situation | Answer |
|---|---|
| An outside action it has not seen | nothing; your normal permission rules apply |
| The same action already finished, in this or another session | asks you, with the date |
| It started and no result was recorded, or the connection was lost | asks you: "it may have happened" |
| Two copies of a session start it at the same moment | one goes on, the other asks |
| It failed with a plain error | nothing; a retry is fine |
| A deploy or publish after the code changed | nothing; that is a new version |

- **Outside actions** are: `gh` comments, issues, releases, merges and API writes; `curl` with POST, PUT, PATCH, DELETE or a body;
  publish, deploy, `terraform apply`, `kubectl apply` and migrations; mail; and MCP tools whose name says send, pay, post, book and
  so on. The list is in [`call4agents/hook.py`](../call4agents/hook.py).
- **It never answers "allow".** It can only ask, or block with `C4A_HOOK_MODE=deny`.
- **Your commands are not stored.** The record (`~/.call4agents/hook.sqlite`) holds a hash, a short label, a time and the session id.

## What we measured

- **In Claude Code 2.1.358** (Windows, one run each): two sessions were told to post the same comment with a fake `gh`. Without
  the hook, 2 comments. With it, 1, and the second session said that the comment was already there. The plugin gave the same result.
- **On our own log:** 13,620 tool calls over four months, replayed through the rules. 381 were outside actions, and the hook would have
  asked 12 times. We found no harmful repeat among those 12: most were a test workflow started again on purpose. So we know that it
  is quiet. We don't yet know how often it saves someone.
- `python -m tests.test_hook`: 12 checks, each hook call in its own process, including 10 pairs of simultaneous starts.

## When you do not need it

Claude Code 2.1.358 already handles a plain crash well. We tested it with a scripted model and a command that leaves one file per start:

| What happened | Runs | Command started | What the model is told |
|---|---|---|---|
| connection reset or closed after the tool call arrived | 8 | once in each | the result |
| killed after the command finished, then `--continue` | 3 | once in each | the result |
| killed while the command was running, then `--continue` | 5 | once in each | "its outcome is unknown. Check whether it took effect" |

So for one session that crashes and continues, Claude Code itself gives the model what it needs. This hook is for what it cannot know: another
session, or a history that no longer holds the action. We have not measured how often a compaction causes a repeat.

## What it does not catch

- **The same action in other words.** `--body "Done"` and `--body "Finished"` are two actions here.
- **A write that does not look like one:** a script `./notify.sh` that sends mail, or an MCP tool with a harmless name.
- **A call you refused at the permission prompt** has no result, so the next try says "it may have happened".
- **If the hook itself breaks,** it prints a note and makes no decision; the action then runs under your normal rules.
- **A person or another tool** that does the same thing outside this hook.

For a tool you write yourself, use `@c4a.effect`: it also binds the approval to the exact arguments and can ask the
provider what happened. See the [README](../README.md).

**Did it ask when it should not, or stay silent when it should ask?** Please
[open an issue](https://github.com/salahmakboul/call4agents/issues/new). Those cases are what we need most.
