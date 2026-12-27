"""EXPERIMENTAL test prototype, not a library feature: a payment gate that needs k approvers' signatures.

Runs as the agent's OS user. It reads the approver set from a file that this user must not be able to change, checks
each signature with `ssh-keygen -Y verify` (Ed25519), and in ONE database transaction checks the expiry, spends the
request and records the start. Only then it calls the fake bank, which writes its own log.

A signed text (the "body") is JSON: tool, args, run, nonce, exp, approver, answer. The approver set is an OpenSSH
allowed-signers file whose first line says how many approvers are needed:

    # k=2
    approver1 ssh-ed25519 AAAA...
    approver2 ssh-ed25519 AAAA...

Reads one JSON job on stdin, prints one JSON result. run.py builds the jobs; see docs/APPROVERS.md for the limits.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

NAMESPACE = "c4a-two-approvers-test"        # ssh-keygen refuses a signature made for any other purpose
SSH_KEYGEN = "/usr/bin/ssh-keygen" if os.path.exists("/usr/bin/ssh-keygen") else shutil.which("ssh-keygen")
ID = re.compile(r"[a-z][a-z0-9-]{0,30}")    # a plain name: no wildcard, no option, no list


class Refused(Exception):
    """The gate said no; nothing was paid."""


class Fault(Exception):
    """A failure the test asked for."""


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def changeable(path: str):
    """Why this OS user could change the approver set at `path`, or None. Looks at the file and every folder above it."""
    if not hasattr(os, "geteuid"):
        return "this check needs a POSIX system"
    full = os.path.abspath(path)
    if os.path.realpath(full) != full:
        return "the path goes through a symbolic link"
    for p in [Path(full), *Path(full).parents]:
        if p.stat().st_uid == os.geteuid():             # an owner can always chmod it back to writable
            return f"{p} belongs to this user"
        if os.access(p, os.W_OK, effective_ids=True):   # the kernel's answer: mode, groups and ACLs
            return f"{p} is writable by this user"
    return None


class Gate:
    def __init__(self, set_path: str, record: Path, bank_log: Path):
        why = changeable(set_path)
        if why:
            raise Refused(f"start: approver set can be changed: {why}")
        self.set_path, self.record, self.bank_log = set_path, record, bank_log
        lines = Path(set_path).read_text(encoding="ascii").splitlines()
        head = re.fullmatch(r"# k=([2-9])", lines[0]) if lines else None
        rows = [line.split(" ") for line in lines[1:]]
        if not head or not all(len(r) == 3 and ID.fullmatch(r[0]) and r[1] == "ssh-ed25519" for r in rows):
            raise Refused("start: approver set is not in the expected form")
        self.k = int(head.group(1))
        if len({r[2] for r in rows}) != len(rows):
            raise Refused("start: one key is listed for two approvers")
        conn = self.db()
        try:
            conn.execute("BEGIN IMMEDIATE")     # wait for the lock; several gates may start on a new record at once
            conn.execute("CREATE TABLE IF NOT EXISTS spent (nonce TEXT PRIMARY KEY, approvers TEXT)")
            conn.execute("CREATE TABLE IF NOT EXISTS starts (nonce TEXT, call TEXT)")
            conn.execute("COMMIT")
        finally:
            conn.close()

    def db(self):
        return sqlite3.connect(self.record, timeout=30, isolation_level=None)

    def signature_ok(self, approver: str, body: str, sig: str, sig_file: Path) -> bool:
        sig_file.write_text(sig, encoding="ascii", newline="\n")
        cmd = [SSH_KEYGEN, "-Y", "verify", "-f", self.set_path, "-I", approver, "-n", NAMESPACE, "-s", str(sig_file)]
        return subprocess.run(cmd, input=body.encode(), capture_output=True, timeout=20).returncode == 0

    def checked(self, call: dict, signed: list, tag: str):
        """(nonce, expiry, approver ids) if these signatures approve exactly this call; Refused if not."""
        approvers, requests = [], set()
        for i, item in enumerate(signed):
            try:
                body = json.loads(item["body"])
                approver, nonce, exp = body["approver"], body["nonce"], body["exp"]
                said, answer = {f: body[f] for f in ("tool", "args", "run")}, body["answer"]
                well_formed = bool(ID.fullmatch(approver)) and type(exp) is int and isinstance(nonce, str)
            except (KeyError, TypeError, ValueError):
                well_formed = False
            if not well_formed:
                raise Refused("malformed statement")
            if not self.signature_ok(approver, item["body"], item["sig"], self.record.with_name(f"{tag}-{i}.sig")):
                raise Refused("signature is not from that approver in the set")
            if not re.fullmatch(r"[0-9a-f]{32}", nonce):
                raise Refused("bad nonce")
            for field in ("tool", "args", "run"):
                if canonical(said[field]) != canonical(call[field]):
                    raise Refused(f"signed for another {field}")
            if not (type(answer) is str and answer == "approve"):
                raise Refused("answer is not exactly approve")
            approvers.append(approver)
            requests.add((nonce, exp))
        if len(requests) > 1:
            raise Refused("signatures are for different requests")
        if len(set(approvers)) < self.k:
            raise Refused("not enough different approvers")
        return (*requests.pop(), sorted(set(approvers)))

    def pay(self, call: dict, signed: list, tag: str = "s", fault: str = "") -> str:
        nonce, exp, approvers = self.checked(call, signed, tag)
        conn = self.db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if time.time() > exp:
                raise Refused("expired")
            try:
                conn.execute("INSERT INTO spent VALUES (?, ?)", (nonce, canonical(approvers)))
            except sqlite3.IntegrityError:
                raise Refused("already spent") from None
            if fault == "between spend and start":
                raise Fault(fault)
            conn.execute("INSERT INTO starts VALUES (?, ?)", (nonce, canonical(call)))
            conn.execute("COMMIT")
        finally:
            conn.close()                    # an open transaction is rolled back here
        self.bank(call, nonce)
        if fault == "answer lost":
            raise Fault(fault)
        return "paid"

    def bank(self, call: dict, nonce: str) -> None:
        with open(self.bank_log, "a", encoding="ascii", newline="\n") as log:
            log.write(canonical({"call": call, "nonce": nonce}) + "\n")


def outcome(fn) -> str:
    try:
        return fn()
    except Refused as e:
        return f"refused: {e}"
    except Fault as e:
        return f"fault: {e}"
    except Exception as e:                  # kept apart: a crash is never counted as a refusal or as a catch
        return f"crash: {type(e).__name__}: {e}"


def scenario(work: Path, sc: dict) -> list:
    work.mkdir(parents=True)
    out = []
    for n, step in enumerate(sc["steps"]):
        def attempt(tag):
            return outcome(lambda: Gate(sc["set"], work / "record.sqlite", work / "bank.log").pay(
                step["call"], step["signed"], tag, step.get("fault", "")))
        got = [""] * step.get("at_once", 1)
        threads = [threading.Thread(target=lambda j=j: got.__setitem__(j, attempt(f"s{n}-{j}"))) for j in range(len(got))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out.append(sorted(got))
    return out


def main() -> int:
    os.umask(0o022)
    job = json.load(sys.stdin)
    print(json.dumps({sc["id"]: scenario(Path(job["work"]) / sc["id"], sc) for sc in job["scenarios"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
