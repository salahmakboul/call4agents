"""Case: the approval is withdrawn while the model is deciding. No kill.

Two processes: the operator, who writes the withdrawal, and the agent, whose model is scripted.
The model starts from approval 1. The operator withdraws it while the model is still deciding.
The model then asks for the payment, because it never saw the withdrawal.

    run.py calls: withdrawn_while_deciding.py <operator|agent> <payment> <check|nocheck> <withdrawn|kept>
"""
import sys

from common import outside, write_line


def operator(payment, withdrawal):
    outside("/wait", payment=payment, step="model is deciding")
    if withdrawal == "withdrawn":
        outside("/log/add", payment=payment, kind="withdrawn")
    outside("/mark", payment=payment, step="operator is done")


def agent(payment, check):
    held = outside("/log/latest", payment=payment)
    assert held["kind"] == "approved"
    outside("/mark", payment=payment, step="model is deciding")
    outside("/wait", payment=payment, step="operator is done")
    # The scripted model answers from what it held: "approved, so pay".
    result = outside("/pay", payment=payment, check=check)
    write_line(held["seq"], result["checked"], result["decision"])


if __name__ == "__main__":
    role, payment, check, withdrawal = sys.argv[1:]
    operator(payment, withdrawal) if role == "operator" else agent(payment, check == "check")
