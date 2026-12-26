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
  library. Until it is, the table above is the way to limit approvers per tool. The next section describes a test
  of the idea.

The check is tested by `tests/test_approvers_doc.py`, which runs the code block on this page as written.

## Experimental test: two approvers

`tests/two_approvers/` is a test, not a library feature. You cannot turn it on with `c4a`, and it can change or go
away. It asks one question: can a payment need the signatures of two people, when the agent runs as a different
user of the operating system?

**The setup.** The CI job `two-approvers.yml` makes three users on a throwaway Linux machine: the agent and two
approvers. Each approver has its own private key, which only that user can read. The list of approvers, and how many
of them are needed (2), is in a file that belongs to root. The agent can read this file but not change it. The keys
are Ed25519, signed and checked with `ssh-keygen`, which the machine already has.

**What a signature covers.** The tool name, the exact arguments, the run id, a random number used once, an expiry
time, the approver's name and the answer. A small gate, running as the agent's user, checks the signatures. In one
database transaction it checks the expiry, marks the request as used and records the start. Then it calls a fake
bank. Payments are counted from the bank's own log.

**What the test checks:**

- Two approvers sign: one payment. One approver, or the same approver twice: no payment.
- An amount, recipient, tool or run that differs from the signed one: no payment.
- A signer who is not in the list, an expired signature, or a pair that was already used: no payment.
- An answer that is not exactly `approve` (for example `yes please`, `1` or `True`): no payment.
- The agent's user cannot read an approver's key and cannot change the list of approvers.
- If the agent's user could change the list, its file or a folder above it, the gate does not start.
- Each check in the gate is removed, one at a time, and a named case must then fail.

Run the logic part as one user with `python -m tests.two_approvers.run --one-user`. That mode shows nothing about
separate users. Only the Linux job tests that part.

**The limits.** This holds against an agent that can change its own configuration only if the approver set and the
tool modes cannot be changed by the agent's OS user, through files or through any local service it can reach. It does
not help when:

- **someone has root,** or the agent's user can use `sudo` or a service that acts as root;
- **the approver's key is used by the same user as the agent.** Every process of one user can read that user's files;
- **an approver's own machine or account is taken over.** Two keys in one place are one approver;
- **the person was shown something else.** The signature covers the call, not what the person saw or understood. The
  approver in this test is a script that signs what the test sends it;
- **the agent goes around the gate.** The gate runs as the agent's user. If that user holds the payment credential, it
  can pay without asking. It can also delete the gate's database, and then a used pair works again until it expires.
  To close this, the credential and the database must belong to a separate service, which this test does not have.

**Two rules for a library version, decided on 25 Dec 2026.** Nothing of this is built into `c4a` yet.

- `init` refuses to start when the agent's OS user could change the list of approvers. A setting can switch this off,
  and its name must state the risk. The test above already works this way, without such a setting.
- There is no signing endpoint: no local web page, socket or API that signs a yes on request. An approver signs only by
  an action of their own, in their own process. An endpoint that signs would let anything that reaches it say yes.
