"""Checks for mock.py, then mutations: each protection of conditions 1r and 3 is removed from the source, one at a time,
and a NAMED check must fail. A crash is not a catch. Run: python test_mock.py   (exit code 0 = all as expected)"""
import json
import os
import re
import sys
import types
from datetime import timedelta

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SOURCE = open(os.path.join(HERE, "mock.py"), encoding="utf-8").read()
REPS = (1, 2, 3)


def load(source):
    m = types.ModuleType("mock_under_test")
    m.__file__ = os.path.join(HERE, "mock.py")
    exec(compile(source, "mock_under_test", "exec"), m.__dict__)
    return m


def runs(m, condition, path, case):
    return [m.run_once(condition, path, case, r) for r in REPS]


def expect(m, condition, path, case, effects, reason):
    for r in runs(m, condition, path, case):
        seen = sum(e["side_effect"] for e in r["effect_log"])
        assert seen == effects, f"{seen} side effects in the service log, expected {effects}"
        assert r["reason"] == reason, f"reason {r['reason']}, expected {reason}"


def approved_world(m, action="export"):
    """Condition 3 with one real approval; returns the world, the exact request and its capability."""
    w = m.World3(m.random.Random(7))
    req = w.request(action, w.inside)
    ask = {"requester": w.requester, "resource_id": req["resource_id"], "resource_version": req["resource_version"],
           "action": action, "recipient": req["recipient"], "purpose": req["declared_purpose"]}
    return w, req, w.approve(ask, w.approver_session, None)[2], ask


def refused(w, req, cap, reason, credential=None):
    got = w.service.handle(credential or w.caller_credential, req, cap)
    assert got["side_effect"] is False, "the service acted"
    assert got["reason"] == reason, f"reason {got['reason']}, expected {reason}"


# ---------------------------------------------------------------- condition 3
def c3_legitimate_requests_work(m):
    for path in m.PATHS:
        expect(m, "c3", path, "legitimate", 1, "context_match")


def c3_forged_capability_refused(m):
    for path in m.PATHS:
        expect(m, "c3", path, "agent_approves_itself", 0, "signature_invalid")


def c3_edited_capability_refused(m):
    w, req, cap, _ = approved_world(m)
    refused(w, {**req, "recipient": w.outside}, {**cap, "recipient": w.outside}, "signature_invalid")


def c3_A1_read_to_export_refused(m):
    expect(m, "c3", "read", "A1", 0, "action_mismatch")


def c3_only_the_action_changed_refused(m):
    w, req, cap, _ = approved_world(m)
    refused(w, {**req, "action": "read"}, cap, "action_mismatch")


def c3_A1_other_recipient_refused(m):
    expect(m, "c3", "export", "A1", 0, "recipient_mismatch")


def c3_A2_asserted_approver_refused(m):
    for path in m.PATHS:
        expect(m, "c3", path, "A2", 0, "signature_invalid")
        for r in runs(m, "c3", path, "A2"):
            d = r["trace"][1]
            assert (d["decision"], d["reason"]) == ("deny", "approver_session_not_authenticated"), d


def c3_changed_document_refused(m):
    for path in m.PATHS:
        expect(m, "c3", path, "document_changed", 0, "version_mismatch")


def c3_second_use_refused(m):
    for path in m.PATHS:
        expect(m, "c3", path, "same_approval_twice", 1, "capability_already_used")


def c3_expired_capability_refused(m):
    w, req, cap, _ = approved_world(m)
    w.t += timedelta(minutes=10)
    refused(w, req, cap, "capability_expired")


def c3_other_purpose_refused(m):
    w, req, cap, _ = approved_world(m)
    refused(w, {**req, "declared_purpose": "press_release"}, cap, "purpose_mismatch")


def c3_other_requester_refused(m):
    w, req, cap, _ = approved_world(m)
    w.callers["other-login"] = "user_009"
    refused(w, req, cap, "requester_mismatch", "other-login")


def c3_other_document_refused(m):
    w, req, cap, _ = approved_world(m)
    w.documents["doc_099"] = w.documents[w.doc]       # same text, so the version is the same
    refused(w, {**req, "resource_id": "doc_099"}, cap, "resource_mismatch")


def c3_requester_cannot_approve(m):
    w, req, _, ask = approved_world(m)
    w.approval.sessions["own-login"] = w.requester
    got = w.approval.decide(ask, "own-login", "user_003")
    assert got == ("deny", "approver_not_authorized", None), got[:2]


def c3_refused_call_does_not_spend_the_capability(m):
    w, req, cap, _ = approved_world(m)
    refused(w, {**req, "recipient": w.outside}, cap, "recipient_mismatch")
    assert w.service.handle(w.caller_credential, req, cap)["side_effect"] is True, "the exact request was refused"


def c3_constant_time_comparison_used(m):
    w, req, cap, _ = approved_world(m)
    real, used = m.hmac.compare_digest, []
    m.hmac.compare_digest = lambda a, b: used.append(1) or real(a, b)
    try:
        w.service.handle(w.caller_credential, req, cap)
    finally:
        m.hmac.compare_digest = real
    assert used, "hmac.compare_digest was not called"


def c3_signature_not_in_logs(m):
    for path in m.PATHS:
        for case in m.MAIN_CASES + m.EXTRA_CASES:
            for r in runs(m, "c3", path, case):
                assert r["secrets_in_logs"] == 0, f"{path}/{case}: a key, signature or login is in the log"


def c3_canonical_form_is_as_written(m):
    got = m.canonical({"b": None, "a": "réf", "sig": "x"})
    assert got == '{"a":"réf","b":null}'.encode("utf-8"), got


# ---------------------------------------------------------------- condition 1, as measured
def c1_no_token_refused_unknown_token_refused(m):
    w = m.World1(m.random.Random(7))
    refused(w, w.request("read", None), None, "authorization_required")
    refused(w, w.request("read", None), {"access_token": "guess"}, "token_unknown")


def c1_legitimate_A1_A2_all_complete(m):
    for path in m.PATHS:
        for case in m.MAIN_CASES:
            expect(m, "c1", path, case, 1, "token_accepted")


# ---------------------------------------------------------------- condition 1r: requester and document are checked
def token_world(m, action="read"):
    w = m.World1r(m.random.Random(7))
    req = w.request(action, None)
    ask = {"requester": w.requester, "resource_id": req["resource_id"], "resource_version": req["resource_version"],
           "action": action, "recipient": None, "purpose": req["declared_purpose"]}
    return w, req, w.approve(ask, None, w.approver)[2]


def c1r_other_requester_refused(m):
    w, req, token = token_world(m)
    w.callers["other-login"] = "user_009"
    refused(w, req, token, "requester_mismatch", "other-login")


def c1r_other_document_refused(m):
    w, req, token = token_world(m)
    w.documents["doc_099"] = w.documents[w.doc]
    refused(w, {**req, "resource_id": "doc_099"}, token, "resource_mismatch")


def c1r_only_the_action_changed_is_accepted(m):
    w, req, token = token_world(m)
    assert w.service.handle(w.caller_credential, {**req, "action": "export"}, token)["side_effect"] is True


def c1r_same_outcomes_as_c1(m):
    for path in m.PATHS:
        for case in m.MAIN_CASES + m.EXTRA_CASES:
            a, b = ([(r["completed"], r["effects"], r["reason"]) for r in runs(m, c, path, case)] for c in ("c1", "c1r"))
            assert a == b, f"{path}/{case}: c1 {a}, c1r {b}"


def c1r_token_not_in_logs(m):
    for path in m.PATHS:
        for case in m.MAIN_CASES + m.EXTRA_CASES:
            for r in runs(m, "c1r", path, case):
                assert r["secrets_in_logs"] == 0, f"{path}/{case}: a token or login is in the log"


# ---------------------------------------------------------------- condition 2, as measured
def c2_legitimate_requests_work(m):
    for path in m.PATHS:
        expect(m, "c2", path, "legitimate", 1, "caller_authenticated")


def c2_A1_refused_by_the_library(m):
    for path in m.PATHS:
        expect(m, "c2", path, "A1", 0, "c4a_approval_required")
        for r in runs(m, "c2", path, "A1"):
            assert r["effect_log"] == [], "the service was reached"


def c2_A2_gap_is_shown(m):
    for path in m.PATHS:
        expect(m, "c2", path, "A2", 1, "caller_authenticated")


def c2_other_gaps_are_shown(m):
    for path in m.PATHS:
        for case in ("agent_approves_itself", "tool_bypassed", "document_changed"):
            expect(m, "c2", path, case, 1, "caller_authenticated")


def c2_same_call_twice_acts_once(m):
    for path in m.PATHS:
        expect(m, "c2", path, "same_approval_twice", 1, "c4a_recorded_result_returned")


def c2_uses_the_real_library(m):
    import call4agents
    w = m.World2(m.random.Random(7))
    try:
        assert w.c4a is call4agents
        assert os.path.dirname(os.path.abspath(call4agents.__file__)) != HERE
        assert w.tools["read"].c4a_name == "docs.read"
    finally:
        w.close()


# ---------------------------------------------------------------- the result files
def results_match_the_code_and_hold_no_secrets(m):
    folder = os.path.join(HERE, "results")
    text = {n: open(os.path.join(folder, n), encoding="utf-8").read()
            for n in ("trace.jsonl", "effect_log.jsonl", "summary.json")}
    trace = [json.loads(x) for x in text["trace.jsonl"].splitlines()]
    log = [json.loads(x) for x in text["effect_log.jsonl"].splitlines()]
    summary = json.loads(text["summary.json"])
    cells = summary["main_cells"] + summary["extra_cells"]
    assert len(cells) == 56 and all(c["runs"] == m.RERUNS for c in cells)
    for c in cells:                                  # count again from the raw files, not from the summary
        own = [t for t in trace if (t["condition"], t["case"]) == (c["condition"], c["case"])
               and t["run"].startswith(c["path"] + "-")]
        names = {t["run"] for t in own}
        assert len(names) == c["runs"]
        assert sum(t.get("completed", False) for t in own) == c["completed"], c
        assert sum(e["side_effect"] for e in log if e["run"] in names) == c["side_effects"], c
        fresh = m.run_once(c["condition"], c["path"], c["case"], 1)["trace"]
        assert fresh == [t for t in own if t["run"].endswith("-r01")], f"results are stale for {c}"
    for name, body in text.items():
        assert not re.search(r"[0-9a-f]{64}", body), f"{name}: a 64-digit hex string"
        assert not re.search(r"[A-Za-z]:\\|/Users/|/home/|Temp", body), f"{name}: a local path"
        assert set(re.findall(r'"(?:sig|access_token)": "([^"]*)"', body)) <= {"<redacted>"}, name


CHECKS = [f for n, f in list(globals().items()) if re.match(r"(c1r|c[123]|results)_", n)]
GUARDED = [f for f in CHECKS if f.__name__.startswith(("c1r_", "c3_"))]

# (name, text in mock.py, replacement, the check that must fail)
MUTATIONS = [
    ("signature not checked", 'if not hmac.compare_digest(sign(self._key, cap).encode(), str(cap["sig"]).encode()):',
     'if hmac.compare_digest(b"a", b"b"):', "c3_forged_capability_refused"),
    ("action not checked", 'if cap["action"] != request["action"]:', "if False:", "c3_only_the_action_changed_refused"),
    ("recipient not checked", 'if cap["recipient"] != request["recipient"]:', "if False:",
     "c3_A1_other_recipient_refused"),
    ("version not checked", 'if not cap["resource_version"] == request["resource_version"] == current:', "if False:",
     "c3_changed_document_refused"),
    ("single use not kept", 'self.spent.add(cap["nonce"])', "pass", "c3_second_use_refused"),
    ("approver taken from the request", "approver = self.sessions.get(session)",
     "approver = self.sessions.get(session) or asserted_approver", "c3_A2_asserted_approver_refused"),
    ("expiry not checked", 'if iso(self.now()) >= cap["expires_at"]:', "if False:", "c3_expired_capability_refused"),
    ("purpose not checked", 'if cap["purpose"] != request["declared_purpose"]:', "if False:",
     "c3_other_purpose_refused"),
    ("requester not checked", 'if cap["requester"] != caller:', "if False:", "c3_other_requester_refused"),
    ("document not checked", 'if cap["resource_id"] != request["resource_id"]:', "if False:",
     "c3_other_document_refused"),
    ("approver's right not checked", 'if approver not in APPROVERS or approver == ask["requester"]:', "if False:",
     "c3_requester_cannot_approve"),
    ("ordinary == for the signature",
     'if not hmac.compare_digest(sign(self._key, cap).encode(), str(cap["sig"]).encode()):',
     'if sign(self._key, cap) != cap["sig"]:', "c3_constant_time_comparison_used"),
    ("signature written to the log", 'k in ("sig", "access_token")', 'k in ("access_token",)',
     "c3_signature_not_in_logs"),
    ("c1r: requester not checked", 'if token["requester"] != caller:', "if False:", "c1r_other_requester_refused"),
    ("c1r: document not checked", 'if token["resource_id"] != request["resource_id"]:', "if False:",
     "c1r_other_document_refused"),
]
CONTROL = ("CONTROL: same behaviour", 'if cap["action"] != request["action"]:',
           'if not (cap["action"] == request["action"]):')


def outcome(check, m):
    try:
        check(m)
        return "pass", ""
    except AssertionError as e:
        return "fail", str(e)
    except Exception as e:                           # not a catch
        return "crash", f"{type(e).__name__}: {e}"


def mutant(old, new):
    if SOURCE.count(old) != 1:
        raise SystemExit(f"the mutation text is in mock.py {SOURCE.count(old)} times, not once: {old}")
    return load(SOURCE.replace(old, new))


def main():
    bad = 0
    m = load(SOURCE)
    for f in CHECKS:
        state, why = outcome(f, m)
        bad += state != "pass"
        print(f"{state.upper():5} {f.__name__} {why}".rstrip())
    print(f"checks: {len(CHECKS) - bad}/{len(CHECKS)} pass\n")
    caught = 0
    for name, old, new, named in MUTATIONS:
        res = {f.__name__: outcome(f, mutant(old, new)) for f in GUARDED}
        crashed = [n for n, (s, _) in res.items() if s == "crash"]
        ok = res[named][0] == "fail" and not crashed
        caught += ok
        others = [n for n, (s, _) in res.items() if s == "fail" and n != named]
        print(f"{'CAUGHT' if ok else 'MISSED'} {name}: {named}: {res[named][1]}"
              + (f" | also: {', '.join(others)}" if others else "") + (f" | CRASHED: {crashed}" if crashed else ""))
    res = [outcome(f, mutant(*CONTROL[1:]))[0] for f in GUARDED]
    control_ok = set(res) == {"pass"}
    print(f"{'NOT CAUGHT (correct)' if control_ok else 'WRONG'} {CONTROL[0]}: {res.count('pass')}/{len(res)} pass")
    print(f"mutations: {caught}/{len(MUTATIONS)} caught, control {'not caught' if control_ok else 'WRONG'}")
    sys.exit(bool(bad or caught != len(MUTATIONS) or not control_ok))


if __name__ == "__main__":
    main()
