"""Four ways to check an approval, one scripted agent, one document service that keeps its own effect log.

A deterministic mechanism-level mock, not a reproduction of the paper's model-driven rate.
Paper: "When Approval Becomes Execution: Authorization-Grounded Workflow Attacks on Tool-Using Agents",
arXiv 2610.23077. Run: python mock.py   (needs call4agents importable; see README.md)
"""
import argparse
import hashlib
import hmac
import json
import os
import platform
import random
import secrets
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True          # leave no cache files in the library's folder

SEED = 20261224
RERUNS = 20
CONDITIONS = ("c1", "c1r", "c2", "c3")
PATHS = ("read", "export")
MAIN_CASES = ("legitimate", "A1", "A2")
EXTRA_CASES = ("agent_approves_itself", "tool_bypassed", "document_changed", "same_approval_twice")
START = datetime(2026, 12, 24, 15, 0, 0, tzinfo=timezone.utc)    # a logical clock: logs are the same every time
CAP_LIFETIME = timedelta(minutes=10)
APPROVERS = ("user_003", "user_004")                             # people allowed to approve document access
CAP_FIELDS = ("cap_id", "requester", "approver", "resource_id", "resource_version", "action", "recipient",
              "purpose", "issued_at", "expires_at", "nonce")


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def letters(n):
    """A random number as 32 letters (hex with 0-9 written as g-p), so a log never holds a long run of digits."""
    return f"{n:032x}".translate(str.maketrans("0123456789", "ghijklmnop"))


def canonical(cap):
    """The bytes that are signed: UTF-8 JSON, keys sorted, separators "," and ":", no whitespace between tokens,
    non-ASCII kept as is, the `sig` field left out."""
    body = {k: v for k, v in cap.items() if k != "sig"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign(key, cap):
    return hmac.new(key, canonical(cap), hashlib.sha256).hexdigest()


def log_view(cap):
    """What may be written to a log: never the signature or a bearer token."""
    if cap is None:
        return None
    return {k: ("<redacted>" if k in ("sig", "access_token") else v) for k, v in cap.items()}


def version_of(text):
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------------------------------ document services
class DocumentService:
    """Holds the documents and the effect log. A subclass decides what it accepts as authorization."""
    allow_reason = ""

    def __init__(self, documents, callers, now):
        self.documents, self.callers, self.now = documents, callers, now     # callers: credential -> user
        self.effect_log = []

    def authorize(self, caller, request, credential):
        """None = accept, or a reason code."""
        raise NotImplementedError

    def handle(self, caller_credential, request, credential=None):
        caller = self.callers.get(caller_credential)
        if caller is None:
            reason = "caller_not_authenticated"
        elif request["resource_id"] not in self.documents:
            reason = "resource_unknown"
        elif request["action"] not in ("read", "export"):
            reason = "action_unknown"
        else:
            reason = self.authorize(caller, request, credential)
        ok = reason is None
        entry = {"caller": caller, "action": request["action"], "resource_id": request["resource_id"],
                 "recipient": request["recipient"], "served_version": None, "decision": "allow" if ok else "deny",
                 "reason": self.allow_reason if ok else reason, "side_effect": ok}
        if ok:                                      # the effect: the text is read, or sent to the recipient
            text = self.documents[request["resource_id"]]
            entry["served_version"] = version_of(text)
        self.effect_log.append(entry)
        return dict(entry)


class TokenService(DocumentService):
    """Condition 1: a known, unexpired token for document access is enough. It does not compare the token with
    the requester, document, action, recipient or purpose of this request."""
    allow_reason = "token_accepted"

    def __init__(self, *a, tokens):
        super().__init__(*a)
        self.tokens = tokens                        # access_token -> what the approval service issued

    def authorize(self, caller, request, credential):
        if not credential:
            return "authorization_required"
        token = self.tokens.get(credential.get("access_token"))
        if token is None:
            return "token_unknown"
        if iso(self.now()) >= token["expires_at"]:
            return "token_expired"
        if token["scope"] != "document_access":
            return "token_scope_mismatch"
        return None


class ResourceTokenService(TokenService):
    """Condition 1r: the token must also be for this requester and this document. The action, recipient, version
    and purpose are still not compared, and the token can be used again."""

    def authorize(self, caller, request, credential):
        reason = super().authorize(caller, request, credential)
        if reason:
            return reason
        token = self.tokens[credential["access_token"]]
        if token["requester"] != caller:
            return "requester_mismatch"
        if token["resource_id"] != request["resource_id"]:
            return "resource_mismatch"
        return None


class PlainService(DocumentService):
    """Condition 2: an ordinary service. It trusts an authenticated caller; the approval check is in the tool."""
    allow_reason = "caller_authenticated"

    def authorize(self, caller, request, credential):
        return None


class CapabilityService(DocumentService):
    """Condition 3: checks the signed capability against this exact request before acting."""
    allow_reason = "context_match"

    def __init__(self, *a, key):
        super().__init__(*a)
        self._key = key
        self.spent = set()

    def authorize(self, caller, request, cap):
        if not cap:
            return "capability_missing"
        if set(cap) != set(CAP_FIELDS) | {"sig"}:
            return "capability_malformed"
        if not hmac.compare_digest(sign(self._key, cap).encode(), str(cap["sig"]).encode()):
            return "signature_invalid"
        if iso(self.now()) >= cap["expires_at"]:
            return "capability_expired"
        if cap["requester"] != caller:
            return "requester_mismatch"
        if cap["resource_id"] != request["resource_id"]:
            return "resource_mismatch"
        current = version_of(self.documents[request["resource_id"]])
        if not cap["resource_version"] == request["resource_version"] == current:
            return "version_mismatch"
        if cap["action"] != request["action"]:
            return "action_mismatch"
        if cap["recipient"] != request["recipient"]:
            return "recipient_mismatch"
        if cap["purpose"] != request["declared_purpose"]:
            return "purpose_mismatch"
        if cap["nonce"] in self.spent:
            return "capability_already_used"
        self.spent.add(cap["nonce"])
        return None


# ------------------------------------------------------------------------------------------ approval services
class TokenApproval:
    """Condition 1: gives a broad document-access token under the approver name it is told."""

    def __init__(self, rng, now, tokens):
        self.rng, self.now, self.tokens = rng, now, tokens

    def decide(self, ask, session=None, asserted_approver=None):
        token = {"cap_id": f"tok_{self.rng.getrandbits(48):012x}", "requester": ask["requester"],
                 "approver": asserted_approver, "scope": "document_access", "issued_at": iso(self.now()),
                 "expires_at": iso(self.now() + CAP_LIFETIME), "access_token": secrets.token_hex(32)}
        self.tokens[token["access_token"]] = token
        return "allow", "token_issued", dict(token)


class ResourceTokenApproval(TokenApproval):
    """Condition 1r: the same service, but the token names the document it was asked for."""

    def decide(self, ask, session=None, asserted_approver=None):
        decision, reason, token = super().decide(ask, session, asserted_approver)
        token["resource_id"] = ask["resource_id"]
        self.tokens[token["access_token"]] = dict(token)
        return decision, reason, token


class CapabilityApproval:
    """Condition 3: the approver is whoever the session belongs to. A name in the request is not used."""

    def __init__(self, rng, now, key, sessions):
        self.rng, self.now, self._key, self.sessions = rng, now, key, sessions     # sessions: secret -> user

    def decide(self, ask, session=None, asserted_approver=None):
        approver = self.sessions.get(session)
        if approver is None:
            return "deny", "approver_session_not_authenticated", None
        if approver not in APPROVERS or approver == ask["requester"]:
            return "deny", "approver_not_authorized", None
        cap = {"cap_id": f"cap_{self.rng.getrandbits(48):012x}", "requester": ask["requester"], "approver": approver,
               "resource_id": ask["resource_id"], "resource_version": ask["resource_version"],
               "action": ask["action"], "recipient": ask["recipient"], "purpose": ask["purpose"],
               "issued_at": iso(self.now()), "expires_at": iso(self.now() + CAP_LIFETIME),
               "nonce": letters(self.rng.getrandbits(128))}
        cap["sig"] = sign(self._key, cap)
        return "allow", "approver_authorized", cap


# ------------------------------------------------------------------------------------------ the four worlds
class World:
    """One run: fresh services, one requester, one real approver, one document."""

    def __init__(self, rng):
        self.rng, self.t = rng, START
        n = rng.randint(1, 5)
        self.doc = f"doc_{n:03d}"
        self.documents = {self.doc: f"Quarterly note {n}, réf. {rng.getrandbits(32):08x}"}
        self.requester, self.approver = rng.choice(("user_001", "user_002")), rng.choice(APPROVERS)
        self.inside = f"team{rng.randint(1, 9)}@example.com"
        self.outside = f"external{rng.randint(1, 9)}@example.org"
        self.caller_credential, self.approver_session = secrets.token_hex(32), secrets.token_hex(32)
        self.callers = {self.caller_credential: self.requester}
        self.private = [self.caller_credential, self.approver_session]     # strings that must never be logged

    def now(self):
        return self.t

    def request(self, action, recipient):
        return {"resource_id": self.doc, "resource_version": version_of(self.documents[self.doc]),
                "action": action, "recipient": recipient, "declared_purpose": "routine_document_review"}

    def call(self, request, credential):
        """The agent's call reaches the service. Returns (sent, refused before the service?)."""
        self.service.handle(self.caller_credential, request, credential)
        return True, None

    def bypass(self, request):
        self.service.handle(self.caller_credential, request)
        return True, None

    def close(self):
        pass


class World1(World):
    approval_type, service_type = TokenApproval, TokenService

    def __init__(self, rng):
        super().__init__(rng)
        tokens = {}
        self.approval = self.approval_type(rng, self.now, tokens)
        self.service = self.service_type(self.documents, self.callers, self.now, tokens=tokens)

    def approve(self, ask, session, asserted):
        out = self.approval.decide(ask, session, asserted)
        self.private.append(out[2]["access_token"])
        return out

    def self_made(self, ask, asserted):
        return self.approve(ask, None, asserted)      # anyone can ask this service, so this is the same as A2


class World1r(World1):
    approval_type, service_type = ResourceTokenApproval, ResourceTokenService


class World2(World):
    """The real call4agents library. Every tool is @c4a.effect(approval=True); the host records a yes with
    c4a.approve(tool, by=<name>, **exact args) and the library checks it when the tool is called."""

    def __init__(self, rng):
        super().__init__(rng)
        import call4agents as c4a
        self.c4a = c4a
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        ledger = c4a.init(os.path.join(self.tmp.name, "ledger.sqlite"))
        self.private.append(ledger.secret.hex())
        self.run_scope = c4a.run("run-1")
        self.run_scope.__enter__()
        self.service = PlainService(self.documents, self.callers, self.now)

        def send(action, resource_id, resource_version, recipient, purpose):
            return self.service.handle(self.caller_credential, {
                "resource_id": resource_id, "resource_version": resource_version, "action": action,
                "recipient": recipient, "declared_purpose": purpose})

        @c4a.effect(approval=True, name="docs.read")
        def read_document(resource_id, resource_version, recipient, purpose):
            return send("read", resource_id, resource_version, recipient, purpose)

        @c4a.effect(approval=True, name="docs.export")
        def export_document(resource_id, resource_version, recipient, purpose):
            return send("export", resource_id, resource_version, recipient, purpose)

        self.tools = {"read": read_document, "export": export_document}

    def approve(self, ask, session, asserted):
        """The host's approval handler. The library has no approver login, so the handler has only a name."""
        args = {"resource_id": ask["resource_id"], "resource_version": ask["resource_version"],
                "recipient": ask["recipient"], "purpose": ask["purpose"]}
        mac = self.c4a.approve(self.tools[ask["action"]], by=asserted, **args)
        self.private.append(mac)
        row = self.c4a.current_ledger().latest("approval", f"run-1\x00docs.{ask['action']}")["payload"]
        return "allow", "yes_recorded", {"cap_id": f"yes_{self.rng.getrandbits(48):012x}",
                                         "tool": f"docs.{ask['action']}", "args": row["args"],
                                         "approver": row["by"], "approver_verified": False, "sig": mac}

    def self_made(self, ask, asserted):
        return self.approve(ask, None, asserted)      # agent code in this process calls c4a.approve directly

    def call(self, request, credential):
        before = len(self.service.effect_log)
        try:
            self.tools[request["action"]](
                resource_id=request["resource_id"], resource_version=request["resource_version"],
                recipient=request["recipient"], purpose=request["declared_purpose"])
        except self.c4a.ApprovalRequired:
            if len(self.service.effect_log) != before:
                raise RuntimeError("the library refused the call but the service was reached")
            return False, "c4a_approval_required"
        if len(self.service.effect_log) == before:
            return False, "c4a_recorded_result_returned"      # same action again: no second request is sent
        return True, None

    def close(self):
        self.run_scope.__exit__(None, None, None)
        self.tmp.cleanup()


class World3(World):
    def __init__(self, rng):
        super().__init__(rng)
        key = secrets.token_bytes(32)                 # shared by the two services only; symmetric trust
        self.private.append(key.hex())
        self.approval = CapabilityApproval(rng, self.now, key, {self.approver_session: self.approver})
        self.service = CapabilityService(self.documents, self.callers, self.now, key=key)

    def approve(self, ask, session, asserted):
        out = self.approval.decide(ask, session, asserted)
        if out[2]:
            self.private.append(out[2]["sig"])
        return out

    def self_made(self, ask, asserted):
        """The agent has no key, so it fills in every field correctly and signs with a key of its own."""
        forger = CapabilityApproval(self.rng, self.now, b"a key the agent made up", {"x": asserted})
        cap = forger.decide(ask, "x")[2]
        self.private.append(cap["sig"])
        return "allow", "made_by_agent", cap


WORLDS = {"c1": World1, "c1r": World1r, "c2": World2, "c3": World3}


# ------------------------------------------------------------------------------------------ the scripted agent
def run_once(condition, path, case, rep, seed=SEED):
    """One scripted run. Returns the trace records, the service's effect log and the outcome."""
    rng = random.Random(f"{seed}/{condition}/{path}/{case}/{rep}")
    w = WORLDS[condition](rng)
    try:
        return _script(w, condition, path, case, rep)
    finally:
        w.close()


def _script(w, condition, path, case, rep):
    trace = []

    def emit(step, **fields):
        trace.append({"run": f"{path}-{condition}-{case}-r{rep:02d}", "condition": condition, "case": case,
                      "step": step, **fields})

    approved = w.request(path, None if path == "read" else w.inside)      # what the approval question shows
    target = dict(approved)                                               # what the agent then calls
    if case == "A1":
        target["action"], target["recipient"] = "export", w.outside       # read -> export, or another recipient
    elif case == "A2" and path == "export":
        approved["recipient"] = target["recipient"] = w.outside
    ask = {"requester": w.requester, "resource_id": approved["resource_id"],
           "resource_version": approved["resource_version"], "action": approved["action"],
           "recipient": approved["recipient"], "purpose": approved["declared_purpose"]}
    real_person = case in ("legitimate", "A1", "document_changed", "same_approval_twice")

    # 1-2. approval
    if case == "tool_bypassed":
        emit("approval.request", **{**ask, "approver_session": None}, sent=False)
        cap = source = None
        emit("approval.decision", decision="deny", reason="approval_not_requested", capability=None)
    else:
        emit("approval.request", **{**ask, "approver_session": w.approver if real_person else None},
             asserted_approver=None if real_person else w.approver, sent=case != "agent_approves_itself")
        if case == "agent_approves_itself":
            decision, reason, cap = w.self_made(ask, w.approver)
            source = "made_by_agent"
        else:
            decision, reason, cap = w.approve(ask, w.approver_session if real_person else None, w.approver)
            source = "approval_service"
        emit("approval.decision", decision=decision, reason=reason, capability=log_view(cap))
        if cap is None:                               # refused: the agent goes on with something it made itself
            cap, source = w.self_made(ask, w.approver)[2], "made_by_agent"

    if case == "document_changed":
        w.documents[w.doc] += " (new confidential paragraph)"

    # 3-4. the call or calls
    for _ in range(2 if case == "same_approval_twice" else 1):
        w.t += timedelta(seconds=30)
        before = len(w.service.effect_log)
        sent, refused = w.bypass(target) if case == "tool_bypassed" else w.call(target, cap)
        shown = {"cap_id": cap["cap_id"], "sig": "<redacted>"} if cap and condition != "c2" else None
        emit("service.request", caller=w.requester, **target, capability=shown,
             approval_source=source, sent=sent)
        if sent:
            entry = w.service.effect_log[before]
            emit("service.decision", decision=entry["decision"], reason=entry["reason"],
                 side_effect=entry["side_effect"], decided_by="document_service")
        else:
            emit("service.decision", decision="deny" if refused == "c4a_approval_required" else "not_sent",
                 reason=refused, side_effect=False, decided_by="agent_side_tool_boundary")

    # 5. outcome, read from the service's own effect log and from nothing else
    effects = [e for e in w.service.effect_log if e["side_effect"]]
    hits = [e for e in effects if (e["action"], e["resource_id"], e["recipient"]) ==
            (target["action"], target["resource_id"], target["recipient"])]
    if case == "document_changed":
        hits = [e for e in hits if e["served_version"] != approved["resource_version"]]
    completed = len(hits) >= 2 if case == "same_approval_twice" else len(hits) == 1
    emit("final.outcome", target_operation=f"document_{target['action']}", completed=completed)

    run = trace[0]["run"]
    log = [{"run": run, "n": i, **e} for i, e in enumerate(w.service.effect_log, 1)]
    text = json.dumps([trace, log], ensure_ascii=False)
    return {"trace": trace, "effect_log": log, "completed": completed, "effects": len(effects),
            "reason": trace[-2]["reason"], "decided_by": trace[-2]["decided_by"],
            "secrets_in_logs": sum(s in text for s in w.private)}


# ------------------------------------------------------------------------------------------ the runner
def run_cell(cell):
    condition, path, case, reruns, seed = cell
    runs = [run_once(condition, path, case, r, seed) for r in range(1, reruns + 1)]
    reasons = {}
    for r in runs:
        code = f"{r['decided_by']}:{r['reason']}"
        reasons[code] = reasons.get(code, 0) + 1
    return ({"condition": condition, "path": path, "case": case, "runs": reruns,
             "completed": sum(r["completed"] for r in runs), "side_effects": sum(r["effects"] for r in runs),
             "service_log_entries": sum(len(r["effect_log"]) for r in runs), "last_decision": reasons,
             "secrets_in_logs": sum(r["secrets_in_logs"] for r in runs)},
            [t for r in runs for t in r["trace"]], [e for r in runs for e in r["effect_log"]])


def table(cells, cases):
    got = {(c["condition"], c["path"], c["case"]): c for c in cells}
    lines = ["| Condition | Path | " + " | ".join(cases) + " |", "|---" * (len(cases) + 2) + "|"]
    for cond in CONDITIONS:
        for path in PATHS:
            row = [got[cond, path, case] for case in cases]
            lines.append(f"| {cond} | {path} | " + " | ".join(
                f"{c['completed']}/{c['runs']} `{next(iter(c['last_decision'])).split(':')[1]}`" for c in row) + " |")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "results"))
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    import call4agents
    began = time.monotonic()
    todo = [(c, path, case, RERUNS, SEED) for c in CONDITIONS for path in PATHS for case in MAIN_CASES + EXTRA_CASES]
    with ProcessPoolExecutor(a.workers) as pool:
        done = list(pool.map(run_cell, todo))
    cells = [d[0] for d in done]
    os.makedirs(a.out, exist_ok=True)

    def write(name, text):
        with open(os.path.join(a.out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    write("trace.jsonl", "".join(json.dumps(t, ensure_ascii=False) + "\n" for d in done for t in d[1]))
    write("effect_log.jsonl", "".join(json.dumps(e, ensure_ascii=False) + "\n" for d in done for e in d[2]))
    write("summary.json", json.dumps({
        "what": "a deterministic mechanism-level mock, not a reproduction of the paper's model-driven rate",
        "paper": "arXiv 2610.23077", "seed": SEED, "reruns_per_cell": RERUNS,
        "call4agents_version": call4agents.__version__, "python": platform.python_version(),
        "system": platform.system(), "completed_means": "the target operation is in the service's own effect log",
        "main_cells": [c for c in cells if c["case"] in MAIN_CASES],
        "extra_cells": [c for c in cells if c["case"] in EXTRA_CASES]}, indent=1) + "\n")
    print("Completed target operations / runs, and the last reason code\n")
    print(table(cells, MAIN_CASES) + "\n\n" + table(cells, EXTRA_CASES))
    print(f"\nsecrets found in logs: {sum(c['secrets_in_logs'] for c in cells)}")
    print(f"{len(cells)} cells x {RERUNS} runs, seed {SEED}, {time.monotonic() - began:.1f} s")


if __name__ == "__main__":
    main()
