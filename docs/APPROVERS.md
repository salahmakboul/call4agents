# Who may approve which tool

`c4a.approve(tool, **args)` records a "yes" for one tool with exactly those arguments. It does not know who said
yes, and it does not check whether that person may approve that tool. That check belongs to your application,
which knows its users. This page shows a small way to do it and states what it does not cover.

## The check, in your code

Keep one table: for each tool, the roles that may approve it. Check the table before you call `c4a.approve`. A
tool that is not in the table can be approved by nobody.

```python
import call4agents as c4a

# Which roles may say yes to which tool. A tool missing from this table can be approved by nobody.
APPROVERS = {
    "billing.refund": {"support-lead", "finance"},
    "billing.pay": {"finance"},
}


class NotAllowedToApprove(Exception):
    pass


def approve_as(roles, tool, **args):
    """Record a yes for tool(**args) only if one of the person's roles may approve this tool."""
    name = getattr(tool, "c4a_name", tool)      # the name given in @c4a.effect(name=...), or a plain string
    allowed = APPROVERS.get(name, set())
    if not allowed & set(roles):
        raise NotAllowedToApprove(f"{name} can be approved by {sorted(allowed) or 'nobody'}, not by {sorted(roles)}")
    return c4a.approve(tool, **args)
```

Use it wherever a person's answer reaches your code:

```python
approve_as(current_user.roles, refund, order="A-17", amount=40)
```

When the check fails, no yes is recorded, so the tool still raises `c4a.ApprovalRequired` and nothing runs.

## What this does not cover

- **The record does not say who approved.** It stores the yes, the tool, the arguments, the time and which process
  wrote it, not the person. If you need that for an audit, write it in your own log next to the call.
- **The check runs in your process.** Code that calls `c4a.approve` directly, or anyone who can write to the
  record, skips it. Keep `c4a.approve` calls in one place (like `approve_as` above) and keep the record's
  database writable only by your application.
- **A yes outlives the role.** The role is checked when the yes is given, not when it is spent. A yes recorded by
  someone who later loses the role is still spent later, and by default it has no expiry. Give approvals an expiry
  (`c4a.approve(tool, ttl=3600, **args)`), and when you remove someone, deny their open yeses
  (`c4a.deny(tool, **args)` in the same run). Since the record does not name the person, find those yeses in your own log.
- **Call `c4a.stop()` when the person presses Stop (0.9).** Without it, a "yes" that arrives after Stop (an old
  dialog, a late click) still counts: with `c4a.approve` and `c4a.deny` the latest answer wins, so a "no" recorded
  at Stop is cancelled by a later "yes" (K37a). Measured with Google ADK 2.14.0 and 2.15.1 (their issue #8614):
  the adapter's `confirm()` uses `approve`/`deny`, so a late `confirm(call, True)` ran the cancelled transfer.
  `c4a.stop(run_id, by="alice", reason="Stop pressed")` records the stop and closes the run's open tickets in one
  transaction. From then on, in that run:
  - a late `c4a.approve` and a new `c4a.pause` raise `RunStopped`, and nothing is recorded;
  - a late `c4a.decide` raises `TicketRefused` ("the run was stopped");
  - every new action raises `RunStopped`, with or without approval (K43a-b).

  A finished action still returns its result, an action in doubt can still be resolved, and `c4a.deny` always
  works. If your run id outlives one task (a chat session), `c4a.reopen(run_id)` lets the run go on. Every yes and
  ticket from before the stop stays void (K43c). Limits: the stop cannot interrupt code that is already running.
  The stop row is not signed, so code running as the agent could delete it (as with any "no",
  [THREAT_MODEL.md](THREAT_MODEL.md)). The ADK and LangGraph adapters do not call `c4a.stop` for you: call it
  from your Stop handler.
- **`by=` names who answered (0.9).** `c4a.approve(tool, by="alice", **args)` and `c4a.deny(..., by=)` record
  the name with the answer, like `c4a.decide(ticket, ..., by=)`. It is what your host says, not a proof: it is
  not signed (K43d). Because of this, `by` (like `ttl`) cannot be a tool argument passed through `approve`.
- **Every yes expires after 24 hours by default (0.9).** `c4a.approve(..., ttl=None)` gives a yes with no expiry,
  as in 0.8. A yes from a ticket expires 24 hours after the decision (K43e). Set `ttl=` to the life of your dialog.
- **Roles come from your login system.** If that system is wrong about a person's roles, this check is wrong too.
- **Signed approvals are not built.** A design where each person signs their yes with their own key, and the
  record checks the key against a per-tool list when the yes is spent, has been discussed. It is not in the
  library. Until it is, the table above is the way to limit approvers per tool.

The check is tested by `tests/test_approvers_doc.py`, which runs the code block on this page as written.
