# ask-before-repeat (experimental)

Two Claude Code sessions do not know what the other one did, and a compacted session can lose what it did itself.
This plugin remembers outside actions (comments, deploys, API writes, payments, mail) and asks you before the same one runs again.
It never allows anything by itself, stores a hash instead of the command, and sends nothing anywhere.

```
/plugin install ask-before-repeat --marketplace salahmakboul/call4agents
```

It needs Python 3.10 or later and nothing else. The record is `~/.call4agents/hook.sqlite`; delete it to start again.
What it catches, what it misses, and how it was tested: [docs/CODING_AGENTS.md](https://github.com/salahmakboul/call4agents/blob/main/docs/CODING_AGENTS.md).
