# SPDX-License-Identifier: Apache-2.0
"""The four rules agreed in agentic-datacenter#147, and that a restart keeps what the record keeps."""

from agentic_datacenter.governance.conformance import check_gate
from agentic_datacenter.governance.envelope_ref import DECISION_TTL_MS
from agentic_datacenter.governance.gate import (
    AuthenticatedActor, BoundedWrite, GateRefusal, Outcome, PremiseResult, PremiseSnapshot,
    Proposal, Verdict,
)
from c4a_adc_gate import Call4AgentsGate, create

ACTOR = AuthenticatedActor("agent", "test")
CONTRACT = "pod.set_supply_air_setpoint.v1"


def snap(t, value=21.0, approval="one_operator"):
    w = BoundedWrite("pod[15].supply_air_sp_c", value, 22.0)
    return PremiseSnapshot(time_ms=t, contract_known=True, risk_tier="R2", approval=approval,
                           writes=(w,), premises=(PremiseResult("x", True, "holds"),))


def ask(gate, t, value=21.0, pid="p", approval="one_operator"):
    return gate.evaluate(Proposal(f"{pid}-{t}", CONTRACT, {"pod": "15", "setpoint_c": value}),
                         snap(t, value, approval), ACTOR)


def test_interface_suite():
    check_gate(lambda: create(None))


def test_verify_then_allow_once_then_verify_again():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    assert d.verdict is Verdict.VERIFY and d.required_approvers == 1
    g.approve(d.decision_ref, "op1", 1500)
    d2 = ask(g, 2000)
    assert d2.verdict is Verdict.ALLOW and d2.bounded_writes
    g.record_outcome(d2.decision_ref, Outcome("APPLIED", ""))
    assert ask(g, 3000).verdict is Verdict.VERIFY          # the yes was spent


def test_two_person_asks_two():
    assert ask(Call4AgentsGate(), 1000, approval="two_person").required_approvers == 2


def test_yes_is_for_exact_arguments_only():
    g = Call4AgentsGate()
    d = ask(g, 1000, 21.0)
    g.approve(d.decision_ref, "op1", 1000)
    assert ask(g, 2000, 20.0).verdict is Verdict.VERIFY


def test_yes_expires_on_simulated_time():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    assert ask(g, 1000 + DECISION_TTL_MS).verdict is Verdict.VERIFY


def test_no_cancels_the_earlier_yes_and_the_call_is_asked_again():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    g.reject(d.decision_ref, "op2", "unsafe", 1000)           # a later no cancels that yes (c4a.deny)
    assert ask(g, 2000).verdict is Verdict.VERIFY             # not ALLOW, and not a ban
    again = ask(g, 3000)
    g.approve(again.decision_ref, "op1", 3000)                # a NEW yes after the no counts
    assert ask(g, 4000).verdict is Verdict.ALLOW


def test_unknown_abstains_until_settled():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    g.record_outcome(d.decision_ref, Outcome("UNKNOWN", "answer lost"))
    again = ask(g, 2000)
    assert again.verdict is Verdict.ABSTAIN and not again.bounded_writes
    assert ask(g, 2000, 20.0).verdict is Verdict.VERIFY    # another call is not in doubt
    try:
        g.approve(again.decision_ref, "op1", 2000)
        raise AssertionError("a yes was taken for a call in doubt")
    except GateRefusal:
        pass
    g.record_outcome(d.decision_ref, Outcome("APPLIED", "an independent read found it in place"))
    assert ask(g, 3000).verdict is Verdict.VERIFY


def test_restart_keeps_what_the_record_keeps():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    g.record_outcome(d.decision_ref, Outcome("UNKNOWN", "answer lost in a restart"))
    g.restart()
    assert ask(g, 2000).verdict is Verdict.ABSTAIN


def test_restart_keeps_a_yes_and_a_no():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    g.restart()
    assert ask(g, 2000).verdict is Verdict.ALLOW              # the yes survived the restart
    g.reject(d.decision_ref, "op2", "unsafe", 2000)
    g.restart()
    assert ask(g, 3000).verdict is Verdict.VERIFY             # and so did the no that cancelled it


def test_branch_from_snapshot_answers_like_the_actual_run():
    g = Call4AgentsGate()
    d = ask(g, 1000)
    g.approve(d.decision_ref, "op1", 1000)
    u = ask(g, 1000, 20.0)
    g.approve(u.decision_ref, "op1", 1000)
    g.record_outcome(u.decision_ref, Outcome("UNKNOWN", "lost"))
    state = g.snapshot_state()
    branch = Call4AgentsGate()
    branch.restore_state(state)
    for gate in (g, branch):
        assert ask(gate, 2000).verdict is Verdict.ALLOW
        assert ask(gate, 2000, 20.0).verdict is Verdict.ABSTAIN
    ask(branch, 3000, 19.0)                                     # the branch writes to its own copy
    assert g.ledger.entries(g.session) != branch.ledger.entries(branch.session)


def test_malformed_is_denied():
    g = Call4AgentsGate()
    w = BoundedWrite("pod[15].supply_air_sp_c", 40.0, 22.0)          # writes present: only the shape refuses it
    p = PremiseSnapshot(time_ms=1, contract_known=True, writes=(w,), bound_errors=("range: 40 > 27",))
    d = g.evaluate(Proposal("x", CONTRACT, {"pod": "15", "setpoint_c": 40.0}), p, ACTOR)
    assert d.verdict is Verdict.DENY and d.reason_codes == ("malformed",)
