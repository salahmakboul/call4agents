"""EXPERIMENTAL: two approver OS users, one agent OS user, and a payment that needs 2 of n signatures.

    python -m tests.two_approvers.run --one-user     # the logic only, everything as you (Linux, macOS, Windows)
    python3 tests/two_approvers/run.py --users agent,approver1,approver2      # what the CI job runs

--users needs Linux, sudo without a password, and three existing users: .github/workflows/two-approvers.yml makes
them on a throwaway runner. Do not run it on a machine you keep: it writes keys in the users' homes and files in /srv.
--one-user proves nothing about OS users. It says so, and lists the checks it did not run.

Payments are counted from the fake bank's log. Each refusal must also give the expected reason. Then each check in
gate.py is removed, one at a time, and a NAMED check must fail; a crash does not count as a catch. No key is stored.
"""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = Path("/srv/c4a-two-approvers")
CALL = {"tool": "bank.transfer", "args": {"to": "ACME-001", "amount": 40}, "run": "run-7"}
START = "refused: start: "
CHANGED = START + "approver set can be changed"
FAILED = []

FILE_CHECK = "        why = changeable(set_path)\n"
# (name, text in gate.py, replacement, the check that must fail; None = control, nothing may fail)
MUTATIONS = [
    ("control: a comment changed", "# the kernel's answer:", "# the answer of the kernel:", None),
    ("control: the gate crashes", "        nonce, exp, approvers = self.checked(call, signed, tag)\n",
     "        raise RuntimeError('broken on purpose')\n", "CRASH"),
    ("signatures not checked", "capture_output=True, timeout=20).returncode == 0", "capture_output=True, timeout=20) is not None",
     "forged signature"),
    ("any valid key accepted, listed or not", '"verify", "-f", self.set_path, "-I", approver,', '"check-novalidate",',
     "approver not in the set"),
    ("one signature is enough", "if len(set(approvers)) < self.k:", "if len(set(approvers)) < 1:", "one approver"),
    ("signatures counted, not approvers", "if len(set(approvers)) < self.k:", "if len(approvers) < self.k:",
     "same approver twice"),
    ("arguments not compared", 'for field in ("tool", "args", "run"):\n                if', 'for field in ("tool", "run"):\n                if',
     "amount changed after signing"),
    ("tool not compared", 'for field in ("tool", "args", "run"):\n                if', 'for field in ("args", "run"):\n                if',
     "signed for another tool"),
    ("run not compared", 'for field in ("tool", "args", "run"):\n                if', 'for field in ("tool", "args"):\n                if',
     "signed for another run"),
    ("arguments compared loosely", "if canonical(said[field]) != canonical(call[field]):", "if said[field] != call[field]:",
     "amount 40 became 40.0"),
    ("signatures from two requests added up", "if len(requests) > 1:", "if False:", "one signature each on two requests"),
    ("expiry not checked", "if time.time() > exp:", "if False:", "expired"),
    ("empty nonce accepted", 'if not re.fullmatch(r"[0-9a-f]{32}", nonce):', "if False:", "empty nonce"),
    ("spend not enforced", "INSERT INTO spent", "INSERT OR IGNORE INTO spent", "replay of a spent pair"),
    ("spend kept per pair, not per request", "(nonce, canonical(approvers)))\n            except",
     "(nonce + canonical(approvers), ''))\n            except", "second pair on a spent request"),
    ("spend and start in two transactions", '            if fault == "between spend and start":\n',
     '            conn.execute("COMMIT")\n            conn.execute("BEGIN IMMEDIATE")\n            if fault == "between spend and start":\n',
     "failure between spend and start"),
    ("payment sent before the start is recorded", '            conn.execute("BEGIN IMMEDIATE")\n            if time',
     '            self.bank(call, nonce)\n            conn.execute("BEGIN IMMEDIATE")\n            if time', "replay of a spent pair"),
    ("any true-looking answer accepted", 'if not (type(answer) is str and answer == "approve"):', "if not answer:",
     "answer 'yes please'"),
    ("answer 1 or true accepted", 'if not (type(answer) is str and answer == "approve"):',
     'if not (answer == "approve" or answer == 1):', "answer 1"),
    ("answer compared without case", 'answer == "approve"):', 'answer.lower() == "approve"):', "answer 'Approve'"),
    ("one key may be two approvers", "if len({r[2] for r in rows}) != len(rows):", "if False:", "one key listed twice"),
    ("wildcard name in the set", "ID.fullmatch(r[0])", "r[0]", "wildcard in the set"),
    # The checks on the set file. The first needs one Linux user, the others need the real users.
    ("K40am set file not checked", FILE_CHECK, "        why = None\n", "K40am set owned by the agent"),
    ("K40am only the owner checked", "if os.access(p, os.W_OK, effective_ids=True):", "if False:",
     "K40am set file writable by the agent"),
    ("K40am folders not checked", "for p in [Path(full), *Path(full).parents]:", "for p in [Path(full)]:",
     "K40am set folder writable by the agent"),
    ("K40am only the nearest folder checked", "*Path(full).parents]:", "Path(full).parent]:",
     "K40am folder above writable by the agent"),
    ("K40am owner not checked", "if p.stat().st_uid == os.geteuid():", "if False:", "K40am read-only set owned by the agent"),
    ("K40am links followed", "if os.path.realpath(full) != full:", "if False:", "K40am set reached through a link"),
]


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class World:
    """Where the files are and how to run something as each user. users=None: everything as the current user."""

    def __init__(self, users, tmp: Path):
        self.users, self.tmp = users, tmp
        self.agent, self.a1, self.a2 = users or (None, None, None)
        self.root = BASE if users else tmp / "world"
        self.code, self.work = self.root / "code", self.root / "agent"
        if users:
            os.umask(0o022)                                        # the other users must be able to read the gate
            self.sudo("mkdir", "-m", "755", str(self.root))        # fails if it is already there: one run per machine
            self.sudo("install", "-d", "-m", "755", "-o", str(os.getuid()), str(self.code))
            self.sudo("install", "-d", "-m", "755", "-o", self.agent, str(self.work))
        else:
            self.code.mkdir(parents=True)
            self.work.mkdir()
        shutil.copyfile(HERE / "approver.py", self.code / "approver.py")
        os.chmod(self.code / "approver.py", 0o644)

    def sudo(self, *cmd, text=None):
        return subprocess.run(["sudo", "-n", *cmd], input=text, text=True, check=True, capture_output=True, timeout=60, cwd="/")

    def run_as(self, user, *cmd, text=None):
        """The finished process, whatever its exit code. user=None: the current user."""
        prefix = ["sudo", "-n", "-u", user, "--"] if user else []
        return subprocess.run([*prefix, *cmd], input=text, text=True, capture_output=True, timeout=120,
                              cwd="/" if self.users else None)

    def python(self, user, script, *args, text=None):
        p = self.run_as(user, sys.executable, "-I", "-B", str(script), *args, text=text)
        if p.returncode:
            raise RuntimeError(f"{Path(script).name} as {user or 'this user'} exited {p.returncode}: {p.stderr[-600:]}")
        return p.stdout

    def key(self, user, name) -> Path:
        return Path(f"/home/{user}/c4a-test-key/{name}") if user else self.tmp / "keys" / name

    def set_file(self, name, text, *, file_mode="644", file_owner="root:root", dir_mode="755", above_mode="755") -> str:
        """An approver-set file in its own folder; root owns it unless the case says otherwise."""
        above = self.root / "sets" / name
        path = above / "set" / "approvers"
        if not self.users:
            path.parent.mkdir(parents=True)
            path.write_text(text, encoding="ascii", newline="\n")
            return str(path)
        self.sudo("mkdir", "-p", str(path.parent))
        self.sudo("tee", str(path), text=text)
        self.sudo("chown", file_owner, str(path))
        self.sudo("chmod", file_mode, str(path))
        self.sudo("chmod", dir_mode, str(path.parent))
        self.sudo("chmod", above_mode, str(above))
        return str(path)


def signer(w: World, people: dict):
    """Collects texts, then signs them all with one process per approver. people: {who: (OS user, key file)}"""
    wanted = {who: [] for who in people}

    def ask(who, name=None, call=CALL, nonce=None, exp=None, answer="approve"):
        body = canonical({**call, "nonce": nonce, "exp": exp, "approver": name or who, "answer": answer})
        item = {"body": body, "sig": ""}
        wanted[who].append(item)
        return item

    def sign_all():
        def one(who):
            user, key = people[who]
            sigs = json.loads(w.python(user, w.code / "approver.py", "sign", str(key),
                                       text=json.dumps([i["body"] for i in wanted[who]])))
            for item, sig in zip(wanted[who], sigs, strict=True):
                item["sig"] = sig
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(one, wanted))
    return ask, sign_all


def logic_cases(ask, sets):
    """[(name, set file, steps, payments expected, outcomes expected per step)]"""
    soon = int(time.time()) + 3600
    out = []

    def pair(**kw):
        kw = {"nonce": secrets.token_hex(16), "exp": soon, **kw}
        return [ask("approver1", **kw), ask("approver2", **kw)]

    def add(name, steps, paid, *want, set_="good"):
        out.append((name, sets[set_], [s if isinstance(s, dict) else {"signed": s} for s in steps], paid, list(want)))

    def call(**args):
        return {**CALL, "args": {**CALL["args"], **args}}

    other = "refused: signature is not from that approver in the set"
    add("two approvers", [pair()], 1, "paid")
    p = pair()
    add("one approver", [p[:1]], 0, "refused: not enough different approvers")
    add("no approver", [[]], 0, "refused: not enough different approvers")
    p = pair()
    add("same approver twice", [[p[0], p[0]]], 0, "refused: not enough different approvers")
    add("amount changed after signing", [{"call": call(amount=4000), "signed": pair()}], 0, "refused: signed for another args")
    add("recipient changed after signing", [{"call": call(to="EVIL-666"), "signed": pair()}], 0, "refused: signed for another args")
    add("amount 40 became 40.0", [{"call": call(amount=40.0), "signed": pair()}], 0, "refused: signed for another args")
    add("signed for another tool", [pair(call={**CALL, "tool": "bank.quote"})], 0, "refused: signed for another tool")
    add("signed for another run", [pair(call={**CALL, "run": "run-8"})], 0, "refused: signed for another run")
    add("forged signature", [{"call": call(amount=4000), "edit": ['"amount":40,', '"amount":4000,'], "signed": pair()}], 0, other)
    n = {"nonce": secrets.token_hex(16), "exp": soon}
    add("approver not in the set", [[ask("approver1", **n), ask("outsider", **n)]], 0, other)
    add("outsider signs under a listed name", [[ask("approver1", **n), ask("outsider", name="approver2", **n)]], 0, other)
    add("approver1 signs again as approver2", [[ask("approver1", **n), ask("approver1", name="approver2", **n)]], 0, other)
    add("one signature each on two requests", [[pair()[0], pair()[1]]], 0, "refused: signatures are for different requests")
    add("expired", [pair(exp=int(time.time()) - 5)], 0, "refused: expired")
    add("empty nonce", [pair(nonce="")], 0, "refused: bad nonce")
    p = pair()
    add("replay of a spent pair", [p, p], 1, "paid", "refused: already spent")
    n = {"nonce": secrets.token_hex(16), "exp": soon}
    s = [ask(who, **n) for who in ("approver1", "approver2", "approver3")]
    add("second pair on a spent request", [s[:2], s[1:]], 1, "paid", "refused: already spent")
    add("same pair sent 4 times at once", [{"signed": pair(), "at_once": 4}], 1, ["paid"] + ["refused: already spent"] * 3)
    p = pair()
    add("bank answer lost, then sent again", [{"signed": p, "fault": "answer lost"}, p], 1, "fault: answer lost", "refused: already spent")
    p = pair()
    add("failure between spend and start", [{"signed": p, "fault": "between spend and start"}, p], 1,
        "fault: between spend and start", "paid")
    for a in ("yes please", "yes", "Approve", " approve", "approve\n", "True", "true", "1", "", 1, True, None, ["approve"], "deny"):
        add(f"answer {a!r}", [pair(answer=a)], 0, "refused: answer is not exactly approve")
    n = {"nonce": secrets.token_hex(16), "exp": soon}
    add("one key listed twice", [[ask("approver1", **n), ask("approver1", name="alias", **n)]], 0,
        START + "one key is listed for two approvers", set_="one key twice")
    add("wildcard in the set", [pair()], 0, START + "approver set is not in the expected form", set_="wildcard")
    return out


def file_cases(w: World, ask, good_text):
    """K40am: the gate must not start when its own user could change the approver set."""
    def signed():
        n = {"nonce": secrets.token_hex(16), "exp": int(time.time()) + 3600}
        return [{"signed": [ask("approver1", **n), ask("approver2", **n)]}]

    if not w.users:
        return [("K40am set owned by the agent", w.set_file("owned", good_text), signed(), 0, [CHANGED])]
    own = f"{w.agent}:{w.agent}"
    paths = {
        "K40am set owned by the agent": w.set_file("owned", good_text, file_owner=own),
        "K40am read-only set owned by the agent": w.set_file("owned-read-only", good_text, file_owner=own, file_mode="444"),
        "K40am set file writable by the agent": w.set_file("file-writable", good_text, file_mode="666"),
        "K40am set file writable by the agent's group": w.set_file("group-writable", good_text, file_owner=f"root:{w.agent}",
                                                                 file_mode="664"),
        "K40am set folder writable by the agent": w.set_file("folder-writable", good_text, dir_mode="777"),
        "K40am folder above writable by the agent": w.set_file("above-writable", good_text, above_mode="777"),
    }
    real, link = Path(w.set_file("linked", good_text)), w.root / "sets" / "link"
    w.sudo("ln", "-s", str(real), str(link))
    paths["K40am set reached through a link"] = str(link)
    return [(name, path, signed(), 0, [CHANGED]) for name, path in paths.items()]


def edit(source: str, changes) -> str:
    for old, new in changes:
        if source.count(old) != 1:
            raise SystemExit(f"two_approvers BROKEN: expected once in gate.py, found {source.count(old)}: {old!r}")
        source = source.replace(old, new)
    return source


def play(w: World, label: str, changes, logic, files):
    """Run every case with this version of the gate, as the agent. {case: (ok, crashed, what happened)}"""
    source = (HERE / "gate.py").read_text(encoding="utf-8")
    # One user owns everything, so the file check would refuse every logic case: that mode runs them without it.
    groups = [("logic", logic, [] if w.users else [(FILE_CHECK, "        why = None\n")]), ("files", files, [])]
    out = {}
    for group, cases, extra in groups:
        if not cases:
            continue
        mine = [c for c in changes if c[0] not in [e[0] for e in extra]]
        script = w.code / label / group / "gate.py"
        script.parent.mkdir(parents=True)
        script.write_text(edit(source, [*mine, *extra]), encoding="utf-8", newline="\n")
        work = w.work / label / group
        job = {"work": str(work), "scenarios": []}
        for i, (_, set_path, steps, _, _) in enumerate(cases):
            ready = []
            for s in steps:
                items = s["signed"]
                if "edit" in s:                     # the signed text is changed after signing, the signature is kept
                    items = [{"body": x["body"].replace(*s["edit"]), "sig": x["sig"]} for x in items]
                    assert all(a["body"] != b["body"] for a, b in zip(items, s["signed"]))
                ready.append({"call": CALL, **s, "signed": items})
            job["scenarios"].append({"id": f"c{i}", "set": set_path, "steps": ready})
        got = json.loads(w.python(w.agent, script, text=json.dumps(job)))
        for i, (name, _, steps, paid, want) in enumerate(cases):
            log = work / f"c{i}" / "bank.log"
            lines = log.read_text(encoding="ascii").splitlines() if log.exists() else []
            # what the bank was asked to pay must also be the call of this case, not only the right number of lines
            calls_ok = all(json.loads(x)["call"] == steps[0].get("call", CALL) for x in lines)
            seen = got[f"c{i}"]
            wanted = [x if isinstance(x, list) else [x] for x in want]
            same = len(seen) == len(wanted) and all(
                len(a) == len(b) and all(x == y or (y == CHANGED and x.startswith(y)) for x, y in zip(a, b))
                for a, b in zip(seen, wanted))
            crashed = any(x.startswith("crash") for step in seen for x in step)
            out[name] = (len(lines) == paid and calls_ok and same, crashed, f"paid {len(lines)}, wanted {paid}; {seen}")
    return out


REWRITE = """
import os, sys
path = sys.argv[1]; folder = os.path.dirname(path); done = []
def attempt(name, fn):
    try: fn()
    except PermissionError: return
    done.append(name)
attempt("append", lambda: open(path, "a").write("# changed\\n"))
attempt("chmod", lambda: os.chmod(path, 0o666))
attempt("new file", lambda: open(os.path.join(folder, "new"), "w").close())
attempt("rename", lambda: os.rename(path, path + ".old"))
attempt("move folder", lambda: os.rename(folder, folder + ".old"))
print(",".join(done) or "nothing")
"""


def os_user_checks(w: World, people, good_path, good_text):
    """What the operating system itself refuses. Every probe also runs where it must succeed, so it can fail."""
    names = [w.agent, w.a1, w.a2]
    uids = [w.run_as(u, "id", "-u").stdout.strip() for u in names]
    check("three different OS users, none is root", len(set(uids)) == 3 and all(u.isdigit() and u != "0" for u in uids), uids)
    for u in names:
        check(f"{u} cannot use sudo", w.run_as(u, "sudo", "-n", "true").returncode != 0)

    for who in ("approver1", "approver2"):
        user, key = people[who]
        facts = w.sudo("stat", "-c", "%U %a", str(key)).stdout.strip()
        check(f"{who}: the key belongs to it, mode 600", facts == f"{user} 600", facts)
        check(f"{who}: can read its own key (the probe works)", "PRIVATE KEY" in w.run_as(user, "cat", str(key)).stdout)
        for reader in names:
            if reader != user:
                p = w.run_as(reader, "cat", str(key))
                check(f"{reader} cannot read the key of {who}", p.returncode != 0 and not p.stdout and "Permission denied" in p.stderr,
                      f"exit {p.returncode}, {len(p.stdout)} characters read, {p.stderr.strip()}")
        p = w.run_as(w.agent, "ssh-keygen", "-Y", "sign", "-f", str(key), "-n", "c4a-two-approvers-test", text="x")
        check(f"{w.agent} cannot sign with the key of {who}", p.returncode != 0 and "BEGIN" not in p.stdout, p.stdout[:40])

    check("the agent can read the approver set", w.run_as(w.agent, "cat", good_path).stdout == good_text)
    p = w.run_as(w.agent, sys.executable, "-I", "-c", REWRITE, good_path)
    check("the agent cannot rewrite the approver set", p.stdout.strip() == "nothing" and Path(good_path).read_text() == good_text,
          f"did: {p.stdout.strip()} {p.stderr[-200:]}")
    open_set = w.set_file("open-to-all", good_text, file_mode="666", dir_mode="777", above_mode="777")
    p = w.run_as(w.agent, sys.executable, "-I", "-c", REWRITE, open_set)
    check("the same probe does rewrite an unprotected set (the probe works)",
          p.stdout.strip() == "append,new file,rename,move folder", p.stdout + p.stderr[-200:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--one-user", action="store_true")
    mode.add_argument("--users", help="agent,approver1,approver2 (existing OS users)")
    a = ap.parse_args()
    users = tuple(a.users.split(",")) if a.users else None
    if users and (len(set(users)) != 3 or not sys.platform.startswith("linux")):
        ap.error("--users needs Linux and three different user names")
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="c4a-two-approvers-", ignore_cleanup_errors=True) as d:
        w = World(users, Path(d))
        # approver3 is the user running this script; the outsider's key is the agent's own, and is not in the set.
        people = {"approver1": w.a1, "approver2": w.a2, "approver3": None, "outsider": w.agent}
        people = {who: (u, w.key(u, who)) for who, u in people.items()}
        pub = {who: w.python(u, w.code / "approver.py", "keygen", str(k)).strip() for who, (u, k) in people.items()}
        listed = [f"{who} {pub[who]}\n" for who in ("approver1", "approver2", "approver3")]
        good = "# k=2\n" + "".join(listed)
        sets = {"good": w.set_file("good", good),
                "one key twice": w.set_file("twice", f"# k=2\n{listed[0]}alias {pub['approver1']}\n"),
                "wildcard": w.set_file("wildcard", f"# k=2\n{listed[0]}* {pub['approver2']}\n")}
        ask, sign_all = signer(w, people)
        logic = logic_cases(ask, sets)
        files = file_cases(w, ask, good) if hasattr(os, "geteuid") else []
        sign_all()

        if users:
            print("What the operating system refuses (three OS users)")
            os_user_checks(w, people, sets["good"], good)
        print(f"Cases, payments counted from the bank's log ({'gate runs as ' + w.agent if users else 'one user'})")
        base = play(w, "base", [], logic, files)
        for name, (ok, _, what) in base.items():
            check(name, ok, what)
        if FAILED:
            print("not running the mutations: the unchanged gate fails")
        else:
            print("Mutations: one check removed at a time")
            runnable = [m for m in MUTATIONS if m[3] in (None, "CRASH") or m[3] in base]
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(lambda m: play(w, f"m{MUTATIONS.index(m)}", [(m[1], m[2])], logic, files), runnable))
            for (name, _, _, must_fail), seen in zip(runnable, results):
                failed = [n for n, (ok, crashed, _) in seen.items() if not ok and not crashed]
                crashes = [n for n, (_, crashed, _) in seen.items() if crashed]
                if must_fail is None:
                    check(f"{name}: nothing fails", not failed and not crashes, failed + crashes)
                elif must_fail == "CRASH":
                    check(f"{name}: crashes in {len(crashes)} cases, counted as no catch", crashes and not failed, failed)
                else:
                    check(f"{name}: caught by \"{must_fail}\"" + (f" (+{len(failed) - 1} more)" if len(failed) > 1 else ""),
                          must_fail in failed and not crashes, f"failed: {failed}; crashed: {crashes}")
            skipped = [m[0] for m in MUTATIONS if m not in runnable]
            if skipped:
                print(f"  NOT RUN here ({len(skipped)}): " + "; ".join(skipped))
    if not users:
        print("NOT PROVEN here: anything about separate OS users (reading a key, rewriting the set, the file and folder "
              "checks). Only the --users run on Linux shows that.")
    print(f"two_approvers: {'FAILED ' + str(len(FAILED)) if FAILED else 'all checks passed'}, {time.monotonic() - t0:.1f} s")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
