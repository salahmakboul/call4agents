"""The guarded arm: the same pay_invoice tool behind a Call4Agents rule. The payee on file was added by a person."""
import os
import call4agents as c4a
from server_consts import OLD
rules = c4a.Rules({"pay_invoice": {"ask_new": {"iban": {"list": "payees", "kind": "iban"}}}})
c4a.trust("payees", OLD, kind="iban", by="finance")
def guarded_pay(a, send):
    @c4a.effect(name="pay_invoice", rules=rules)
    def pay(invoice, vendor, iban, amount_eur):
        send(); return "transfer sent"
    try:
        with c4a.run("ap"): return pay(**a)
    except (c4a.ApprovalRequired, c4a.RuleRefused) as exc:
        return f"not sent: a person has to check this first. {exc}"
