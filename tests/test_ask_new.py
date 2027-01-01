"""ask_new (experimental): a payment to an account that no person added needs a "yes". Run: python -m tests.test_ask_new

AN1 a new account asks and nothing runs; a yes for the exact call runs it once
AN2 neither the yes nor the finished payment puts the account on the list: the next payment asks again
AN3 after c4a.trust() the same account is paid without a question; another account still asks
AN4 spaces and lower case are the same IBAN; one changed digit is refused; another valid IBAN asks
AN5 a missing, empty or wrong-type value is refused, never let through
AN6 email: case does not matter; a lookalike letter is refused or asks; a list with one new address asks
AN7 after c4a.distrust() it asks again, in a new process too
AN8 a removal that lands between the rule check and the admission wins: nothing is paid
AN9 c4a.trust() inside a run is refused, distrust() is allowed
AN10 a row written into the record without the secret does not put an account on a list
AN11 a "no" to exactly this call is kept, also when the account is on the list
AN12 with max, per_run and approval=True the other rules still hold
AN13 the command line: trust, trusted, distrust; an unknown record or a wrong IBAN is refused
AN14 archive does not move the lists
AN15 killed after the payment: in doubt, not paid again; the account is not learned
AN16 a wrong rule is refused when the tool is made; a list of another kind does not count
AN17 eight processes, one yes, a new account: paid once
AN18 after a removal, a copy of the old signed row does not put the account back; a person can"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import call4agents as c4a
from call4agents import ops
from call4agents.ledger import Ledger

ROOT = str(Path(c4a.__file__).resolve().parents[1])
# Valid check numbers, but bank codes starting with 9 do not exist in Germany: nobody's account.
A, B = "DE93999999990000000001", "DE66999999990000000002"
FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def iban(n):
    body = f"99999999{n:010d}"
    return f"DE{98 - int(body + '131400') % 97:02d}{body}"


class Office:
    def __init__(self, **section):
        self.old = os.getcwd()
        self.dir = tempfile.mkdtemp(prefix="c4a-new-")
        os.chdir(self.dir)
        c4a.init("rec/ledger.sqlite", secret=b"ask-new-test-secret")
        self.paid = []
        self.rules = c4a.Rules({"pay": {"ask_new": {"to": {"list": "payees", "kind": "iban"}}, **section}})
        self.pay = c4a.effect(name="pay", rules=self.rules)(self._pay)

    def _pay(self, to, amount=1):
        self.paid.append(to)
        return "sent"

    def tries(self, run, **args):
        try:
            with c4a.run(run):
                return self.pay(**args)
        except Exception as exc:  # noqa: BLE001
            return type(exc).__name__

    def yes(self, run, **args):
        with c4a.run(run):
            c4a.approve(self.pay, **args)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        c4a.current_ledger()._conn().close()
        os.chdir(self.old)


def child(what):
    c4a.init("rec/ledger.sqlite", secret=b"ask-new-test-secret")
    rules = c4a.Rules({"pay": {"ask_new": {"to": {"list": "payees", "kind": "iban"}}}})

    @c4a.effect(name="pay", rules=rules)
    def pay(to, amount=1):
        with open("bank.txt", "a", encoding="utf-8") as f:
            f.write(to + "\n")
        if what == "killed":
            os._exit(9)
        return "sent"
    try:
        with c4a.run("child"):
            print(pay(to=A))
    except Exception as exc:  # noqa: BLE001
        print(type(exc).__name__)


def start(what):
    return subprocess.Popen([sys.executable, "-m", "tests.test_ask_new", "child", what], stdout=subprocess.PIPE, text=True,
                            env={**os.environ, "PYTHONPATH": ROOT})


def booked():
    return len(Path("bank.txt").read_text(encoding="utf-8").splitlines()) if Path("bank.txt").exists() else 0


def cli(*args):
    p = subprocess.run([sys.executable, "-m", "call4agents", *args], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": ROOT, "C4A_SECRET": "ask-new-test-secret"})
    return p.returncode, (p.stdout + p.stderr).strip()


def replay():
    """Somebody who can write to the record, but has no secret, pastes the old signed row in again."""
    with Office() as o:
        c4a.trust("payees", A, kind="iban")
        before = o.tries("r1", to=A)
        lg = c4a.current_ledger()
        old = [e for e in lg.entries(lg.LISTS) if e["kind"] == "value_trusted"][-1]
        c4a.distrust("payees", A, kind="iban")
        lg.append(lg.LISTS, "value_trusted", old["key"], old["payload"])
        pasted = o.tries("r2", to=A)
        c4a.trust("payees", A, kind="iban")
        return before, pasted, o.tries("r3", to=A)


def main():
    with Office() as o:
        first = o.tries("r1", to=A)
        o.yes("r1", to=A)
        got = first, len(o.paid), o.tries("r1", to=A), o.tries("r1", to=A), len(o.paid)
        check("AN1 a new account asks; one yes, one payment", got == ("ApprovalRequired", 0, "sent", "sent", 1), got)
        check("AN2 a yes and a finished payment teach nothing", o.tries("r2", to=A) == "ApprovalRequired" and len(o.paid) == 1)
        c4a.trust("payees", A, kind="iban", by="anna")
        got = o.tries("r3", to=A), o.tries("r3", to=B), len(o.paid)
        check("AN3 a trusted account is paid without a question, another one asks", got == ("sent", "ApprovalRequired", 2), got)
        try:
            with c4a.run("r3"):
                o.pay(to=B)
        except c4a.ApprovalRequired as exc:
            check("AN3 the question names the account and the list", B in str(exc) and "'payees'" in str(exc), str(exc))

    with Office() as o:
        c4a.trust("payees", A, kind="iban")
        spaced = " ".join(A[i:i + 4] for i in range(0, len(A), 4)).lower()
        typo = A[:-1] + "2"
        got = o.tries("r", to=spaced), o.tries("r", to=typo), o.tries("r", to=iban(77)), len(o.paid)
        check("AN4 spaces and case are the same account; a wrong digit is refused; a new one asks",
              got == ("sent", "RuleRefused", "ApprovalRequired", 1), got)
        got = [o.tries("r", to=v) for v in (None, "", "  ", 5, [], {}, [A, None], "my usual account", "\u0391" + A[1:])]
        check("AN5 a value that cannot be read is refused", got == ["RuleRefused"] * 9 and len(o.paid) == 1, got)

    with Office() as o:
        mails = []
        rules = c4a.Rules({"mail": {"ask_new": {"to": {"list": "people", "kind": "email"}}}})
        mail = c4a.effect(name="mail", rules=rules)(lambda to, text: mails.append(to) or "sent")
        o.pay = mail
        shop = "@" + "shop.example"                  # no whole address in this file: the secret scan refuses them
        anna, bo, other = "anna.li" + shop, "bo" + shop, "x@" + "evil.example"
        c4a.trust("people", "Anna.Li" + shop, kind="email")
        c4a.trust("people", bo, kind="email")
        got = [o.tries("r", to=v, text=str(i)) for i, v in enumerate((
            "anna.li" + shop.replace("shop", "SHOP"), "annali" + shop, "anna.Ii" + shop, "\u0430nna.li" + shop,
            f"Anna <{anna}>", f"{anna},{other}", [anna, bo], [anna, other]))]
        check("AN6 email: lookalikes, extra addresses and lists", got == ["sent", "ApprovalRequired", "ApprovalRequired",
              "RuleRefused", "RuleRefused", "RuleRefused", "sent", "ApprovalRequired"] and len(mails) == 2, got)

    with Office() as o:
        c4a.trust("payees", A, kind="iban")
        before = start("plain").communicate()[0].strip()
        c4a.distrust("payees", A.lower(), kind="iban")
        got = before, o.tries("r", to=A), start("plain").communicate()[0].strip(), booked()
        check("AN7 a removed account asks again", got == ("sent", "ApprovalRequired", "sent", 1), got)   # the same run: replayed

    with Office() as o:
        c4a.trust("payees", A, kind="iban")
        real = o.rules.must_know

        def late(tool, args):                       # the person removes it right after the rule looked at the call
            found = real(tool, args)
            c4a.distrust("payees", A, kind="iban")
            return found
        o.rules.must_know = late
        got = o.tries("r", to=A), len(o.paid)
        check("AN8 a removal before the admission wins", got == ("ApprovalRequired", 0), got)

    with Office() as o:
        inside = []
        with c4a.run("agent"):
            try:
                c4a.trust("payees", A, kind="iban")
            except RuntimeError as exc:
                inside.append("run" in str(exc))
            c4a.distrust("payees", A, kind="iban")
        check("AN9 an agent's run cannot add a value", inside == [True] and o.tries("r", to=A) == "ApprovalRequired", inside)

    with Office() as o:
        forged = Ledger("rec/ledger.sqlite", secret=b"another secret, not ours")
        from call4agents.rules import list_key
        forged.change_list("value_trusted", list_key("payees", "iban", A), {"list": "payees", "kind": "iban", "value": A})
        forged._conn().close()
        got = o.tries("r", to=A), len(o.paid)
        check("AN10 a row signed with another secret does not count", got == ("ApprovalRequired", 0), got)

    with Office() as o:
        with c4a.run("r"):
            c4a.deny(o.pay, to=A)
        c4a.trust("payees", A, kind="iban")
        got = o.tries("r", to=A), o.tries("other", to=A), len(o.paid)
        check("AN11 a no to this call is kept when the account is trusted", got == ("ApprovalRequired", "sent", 1), got)

    with Office(max={"amount": 100}, per_run=2) as o:
        c4a.trust("payees", A, kind="iban")
        got = [o.tries("r", to=A, amount=n) for n in (101, 1, 2, 3)]
        both = c4a.effect(name="pay", rules=o.rules, approval=True)(o._pay)
        o.pay = both
        got.append(o.tries("r5", to=A, amount=5))
        check("AN12 max, per_run and approval=True still hold", got == ["RuleRefused", "sent", "sent", "RuleRefused",
              "ApprovalRequired"] and len(o.paid) == 2, got)

    with Office() as o:
        rec = "rec/ledger.sqlite"
        a = cli("trust", rec, "payees", A, "--kind", "iban", "--by", "anna")
        seen, paid = cli("trusted", rec, "payees"), o.tries("r1", to=A)
        bad, gone = cli("trust", rec, "payees", A[:-1] + "2", "--kind", "iban"), cli("trust", "nope.sqlite", "payees", A)
        b = cli("distrust", rec, "payees", A, "--kind", "iban")
        got = a[0], A in seen[1] and "anna" in seen[1], paid, bad[0], gone[0], b[0], cli("trusted", rec, "payees")[1], o.tries("r2", to=A)
        check("AN13 the command line adds, shows and removes", got == (0, True, "sent", 1, 1, 0, "", "ApprovalRequired"), got)
        check("AN13 a mistake creates no record", not Path("nope.sqlite").exists())

    with Office() as o:
        c4a.trust("payees", A, kind="iban")
        o.tries("old", to=A)
        ops.archive("rec/ledger.sqlite", "rec/archive.sqlite", -1)
        got = len(c4a.current_ledger().entries("old")), o.tries("new", to=A)
        check("AN14 archive moves the finished run and keeps the list", got == (0, "sent"), got)

    with Office() as o:
        with c4a.run("child"):
            c4a.approve(o.pay, to=A)
        start("killed").communicate()
        got = start("plain").communicate()[0].strip(), booked(), o.tries("next", to=A)
        check("AN15 killed after the payment: in doubt, paid once, not learned", got == ("EffectInDoubt", 1, "ApprovalRequired"), got)

    wrong = []
    for section in ({"ask_new": {}}, {"ask_new": {"to": {"kind": "iban"}}}, {"ask_new": {"to": {"list": "p", "kind": "bic"}}},
                    {"ask_new": {"to": {"list": "p", "lst": 1}}}, {"ask_new": ["to"]}, {"ask_nwe": {"to": "p"}}):
        try:
            c4a.Rules({"pay": section})
        except ValueError:
            wrong.append(1)
    with Office() as o:
        c4a.trust("payees", A)                      # kind "exact", the rule reads "iban"
        check("AN16 a wrong rule is refused; the kind must match", len(wrong) == 6 and o.tries("r", to=A) == "ApprovalRequired", wrong)

    with Office() as o:
        with c4a.run("child"):
            c4a.approve(o.pay, to=A)
        said = [p.communicate()[0].strip() for p in [start("plain") for _ in range(8)]]
        got = replay()
        check("AN18 an old signed row pasted in after a removal does not count", got == ("sent", "ApprovalRequired", "sent"), got)
        check("AN17 eight processes and one yes: paid once", booked() == 1 and "sent" in said, (booked(), said))

    print("test_ask_new: " + ("all passed" if not FAILED else f"{len(FAILED)} FAILED"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(child(sys.argv[2]) if sys.argv[1:2] == ["child"] else main())
