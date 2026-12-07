# SPDX-License-Identifier: Apache-2.0
"""Call4Agents as a gate for Agentic-Datacenter (Path A, profile DECISION_ONLY).

The mapping agreed in agentic-datacenter#147 (1 Dec 2026):

- ``ALLOW``   the run record holds a yes for exactly this contract and these arguments,
              not spent and not expired (expiry on simulated time, ``premises.time_ms``).
- ``VERIFY``  no such yes: a person must approve (two when the contract asks for two).
              The approval reaches the record through ``approve`` and is signed there.
- ``DENY``    the step cannot be formed at all. A person's no reaches the record through
              ``reject``: the step it was given for is not carried out, and the no cancels
              every earlier yes for exactly that call. As in Call4Agents itself
              (``c4a.deny``), it is not a ban: the same call asked again later needs a new
              yes, so it is sent to a person again (``VERIFY``).
- ``ABSTAIN`` an earlier decision for exactly this call ended ``UNKNOWN`` (in doubt) and
              no later outcome settled it: it may already have run, so it is not repeated.
              Also while exactly this call is in flight: the gate answered ALLOW for it,
              or a person's yes was recorded for it, and no outcome for that decision has
              come back yet. It may already be running, so it is not asked again; a yes
              for it is refused. Any final outcome for that decision ends the mark.

Call4Agents does not judge whether an action is harmful. The only checks here that are
not Call4Agents' own are the shape checks every gate must make (unknown contract,
arguments that do not fit, writes outside the contract's bounds, nothing to write).

Every fact the gate decides on is read from the Call4Agents run record (a SQLite file),
never from memory, so ``restart()`` keeps exactly what was stored durably.
"""

from __future__ import annotations

import itertools
import os
import sqlite3
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from call4agents import __version__ as C4A_VERSION
from call4agents.ledger import Ledger, effect_key

from agentic_datacenter.governance.envelope_ref import DECISION_TTL_MS, decision_ref
from agentic_datacenter.governance.gate import (
    AuthenticatedActor,
    Decision,
    GateRefusal,
    Outcome,
    PremiseSnapshot,
    Proposal,
    Verdict,
)

_SESSIONS = itertools.count(1)
#: Outcomes after which the yes was used for an attempt: it never admits another one.
_SPENT_BY = ("APPLIED", "UNKNOWN", "ROLLED_BACK", "PENDING")
#: Outcomes that settle an earlier UNKNOWN for the same call.
_SETTLES = ("APPLIED", "REJECTED", "ROLLED_BACK", "NOT_EXECUTED")


class Call4AgentsGate:
    """Decides from the Call4Agents run record of this run."""

    name = "call4agents"
    profile = "DECISION_ONLY"
    #: The gate keeps a record between steps, which a capture of the plant cannot hold.
    #: A counterfactual branch is given a copy of the record instead (snapshot_state).
    restorable = False

    def __init__(self, folder: str | None = None) -> None:
        """One run record per run: Agentic-Datacenter builds a new gate for every run and replay."""
        self.base = folder or os.environ.get("C4A_ADC_DIR") or None
        self.folder = Path(tempfile.mkdtemp(prefix="c4a-adc-", dir=self.base))
        self.session = f"adc-{os.getpid()}-{next(_SESSIONS)}"
        self._open()

    # ------------------------------------------------------------------ the record
    def _open(self) -> None:
        self.ledger = Ledger(str(self.folder / "ledger.sqlite"))

    def snapshot_state(self) -> dict[str, Any]:
        """The whole run record as it is now: the database, the approval secret, the run id."""
        copy = Path(tempfile.mkdtemp(prefix="c4a-snap-", dir=self.base)) / "ledger.sqlite"
        src, dst = sqlite3.connect(str(self.folder / "ledger.sqlite")), sqlite3.connect(str(copy))
        try:
            src.backup(dst)                     # a consistent copy, committed rows only
        finally:
            src.close()
            dst.close()
        return {"session": self.session, "db": copy.read_bytes(),
                "secret": (self.folder / "secret").read_bytes()}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Continue from a copy of another run's record, in a folder of this gate's own."""
        folder = Path(tempfile.mkdtemp(prefix="c4a-adc-", dir=self.base))
        (folder / "secret").write_bytes(state["secret"])
        (folder / "ledger.sqlite").write_bytes(state["db"])
        self.folder, self.session = folder, str(state["session"])
        self._open()

    def restart(self) -> None:
        """The site and the gate restart: drop the process, keep the file, read it again."""
        del self.ledger
        self._open()

    def _call(self, ref: str) -> dict[str, Any] | None:
        row = self.ledger.latest("adc_decision", ref)
        return None if row is None else row["payload"]

    def _key(self, tool: str, args: Mapping[str, Any]) -> str:
        return effect_key(self.session, tool, dict(args))

    def _in_doubt(self, key: str) -> bool:
        unknown = self.ledger.latest("adc_unknown", key)
        settled = self.ledger.latest("adc_settled", key)
        return unknown is not None and (settled is None or settled["seq"] < unknown["seq"])

    def _in_flight(self, key: str) -> str | None:
        """The decision for exactly this call that was let through and has no outcome yet."""
        mark = self.ledger.latest("adc_inflight", key)
        landed = self.ledger.latest("adc_landed", key)
        if mark is None or (landed is not None and landed["seq"] > mark["seq"]):
            return None
        return str(mark["payload"]["ref"])

    def _live_yes(self, tool: str, args: dict[str, Any], now_ms: int) -> bool:
        """A yes for exactly these arguments that no later no cancelled, not spent, not expired."""
        run = self.session
        denied = self.ledger.last_denial(run, tool, args)
        for seq in self.ledger.matching_approvals(run, tool, args):
            if seq <= denied:
                continue
            if self.ledger.latest("approval_used", f"{run}\x00{tool}\x00{seq}") is not None:
                continue
            given = self.ledger.latest("adc_yes_at", f"{run}\x00{tool}\x00{seq}")
            if given is not None and now_ms < int(given["payload"]["at_ms"]) + DECISION_TTL_MS:
                return True
        return False

    # ------------------------------------------------------------------ the gate
    def evaluate(
        self, proposal: Proposal, premises: PremiseSnapshot, actor: AuthenticatedActor
    ) -> Decision:
        tool, args = proposal.contract_id, dict(proposal.arguments)
        key = self._key(tool, args)
        shape = list(premises.schema_errors) + list(premises.bound_errors)
        if not premises.contract_known:
            shape.insert(0, "unknown contract")
        approvers, codes = 0, ()
        if shape:
            verdict, reasons, codes = Verdict.DENY, shape, ("malformed",)
        elif not premises.writes:
            verdict, reasons, codes = Verdict.DENY, ["nothing that can be executed"], ("malformed",)
        elif self._in_doubt(key):
            verdict, codes = Verdict.ABSTAIN, ("evidence",)
            reasons = ["exactly this call may already have run: its outcome was UNKNOWN and is not "
                       "settled, so it is not repeated (Call4Agents: in doubt)"]
        elif self._in_flight(key) is not None:
            verdict, codes = Verdict.ABSTAIN, ("evidence",)
            reasons = ["an earlier identical call is still open: it may already be running "
                       "(Call4Agents: in flight)"]
        elif self._live_yes(tool, args, premises.time_ms):
            verdict = Verdict.ALLOW
            reasons = ["a signed yes for exactly this call, not spent, not expired (Call4Agents)"]
        else:
            verdict, codes = Verdict.VERIFY, ("approval",)
            approvers = 2 if premises.approval == "two_person" else 1
            reasons = ["no yes on record for exactly this call: a person must approve (Call4Agents)"]
        writes = premises.writes if verdict is Verdict.ALLOW else ()
        ref = decision_ref(
            self.name, proposal.proposal_id, tool, verdict.value,
            [[w.tag, w.value] for w in writes], reasons, premises.time_ms,
        )  # fmt: skip
        self.ledger.append(self.session, "adc_decision", ref,
                           {"tool": tool, "args": args, "key": key, "verdict": verdict.value})
        if verdict is Verdict.ALLOW:
            self.ledger.append(self.session, "adc_inflight", key, {"ref": ref, "by": "ALLOW"})
        return Decision(
            verdict, ref, tool, writes, premises.time_ms + DECISION_TTL_MS, ref[-12:],
            tuple(reasons), required_approvers=approvers, reason_codes=codes,
            detail={"call4agents": C4A_VERSION, "effect_key": key[:16]},
        )  # fmt: skip

    def approve(self, decision_ref: str, approver: str, now_ms: int) -> None:
        """One person's yes, signed into the record for exactly the call that was shown."""
        call = self._call(decision_ref)
        if call is None:
            raise GateRefusal("no decision of this run has this reference")
        tool, args = call["tool"], call["args"]
        if self._in_doubt(call["key"]):
            raise GateRefusal("exactly this call may already have run (in doubt)")
        open_ref = self._in_flight(call["key"])
        if open_ref is not None and open_ref != decision_ref:
            raise GateRefusal("an earlier identical call is still open: it may already be running")
        self.ledger.record_approval(self.session, tool, args)
        seq = max(self.ledger.matching_approvals(self.session, tool, args))
        self.ledger.append(self.session, "adc_yes_at", f"{self.session}\x00{tool}\x00{seq}",
                           {"at_ms": int(now_ms), "by": approver, "ref": decision_ref})
        if open_ref is None:
            self.ledger.append(self.session, "adc_inflight", call["key"],
                               {"ref": decision_ref, "by": approver})

    def reject(self, decision_ref: str, approver: str, reason: str, now_ms: int) -> None:
        """One person's no for exactly this call: it cancels every earlier yes for it."""
        call = self._call(decision_ref)
        if call is not None:
            self.ledger.record_denial(self.session, call["tool"], call["args"])

    def record_outcome(self, decision_ref: str, outcome: Outcome) -> None:
        """APPLIED, UNKNOWN, ... feed the record: a used yes is spent; UNKNOWN puts the call in doubt."""
        call = self._call(decision_ref)
        if call is None:
            return
        tool, args, key, run = call["tool"], call["args"], call["key"], self.session
        if outcome.status in _SPENT_BY:
            self.ledger.use_approval(run, tool, args, effect=key)
        if outcome.status == "UNKNOWN":
            self.ledger.append(run, "adc_unknown", key, {"ref": decision_ref, "detail": outcome.detail})
        elif outcome.status in _SETTLES and self._in_doubt(key):
            self.ledger.append(run, "adc_settled", key, {"ref": decision_ref, "status": outcome.status})
        if outcome.status != "PENDING" and self._in_flight(key) == decision_ref:
            # Only the outcome of the decision that opened the mark ends it: a refused
            # retry of the same call is told NOT_EXECUTED, and that must not reopen it.
            self.ledger.append(run, "adc_landed", key, {"ref": decision_ref, "status": outcome.status})


def create(contracts: object) -> Call4AgentsGate:
    """A new gate, with a new run record, for each run and each counterfactual replay."""
    return Call4AgentsGate()
