# Mutation check for the in-flight rule (6 Dec 2026). Each mutation puts back a mistake the
# new tests are meant to catch; "must" names the test(s) that must fail on it. The whole
# suite is run as well. The control changes nothing and must not be caught.
import os, shutil, subprocess, sys, tempfile
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.environ.get("ADC_PYTHON", sys.executable)  # the Agentic-Datacenter venv python
F = "src/c4a_adc_gate/__init__.py"
M = [
 ("control no-op", [("self._open()\n\n    def _call", "self._open()\n\n    def _call", 1)], ""),
 ("evaluate ignores the open call (old behaviour)",
  [("elif self._in_flight(key) is not None:", "elif False:", 1)],
  "test_same_call_while_in_flight_abstains or test_allow_also_opens_the_call or test_in_flight_ends_with_the_outcome or test_restart_keeps_the_open_call or test_branch_from_snapshot_keeps_the_open_call"),
 ("approve takes a yes while the call is open",
  [("if open_ref is not None and open_ref != decision_ref:", "if False:", 1)],
  "test_same_call_while_in_flight_abstains"),
 ("approve refuses even the open decision's own second approver",
  [("if open_ref is not None and open_ref != decision_ref:", "if open_ref is not None:", 1)],
  "test_two_people_can_approve_the_same_decision"),
 ("ALLOW does not open the call",
  [('        if verdict is Verdict.ALLOW:\n            self.ledger.append(self.session, "adc_inflight"', '        if False:\n            self.ledger.append(self.session, "adc_inflight"', 1)],
  "test_allow_also_opens_the_call"),
 ("the mark never ends",
  [('if outcome.status != "PENDING" and self._in_flight(key) == decision_ref:', "if False:", 1)],
  "test_in_flight_ends_with_the_outcome or test_restart_keeps_the_open_call or test_branch_from_snapshot_keeps_the_open_call"),
 ("any outcome for the call ends the mark (the refused copy's too)",
  [('if outcome.status != "PENDING" and self._in_flight(key) == decision_ref:', 'if outcome.status != "PENDING" and self._in_flight(key) is not None:', 1)],
  "test_same_call_while_in_flight_abstains"),
 ("PENDING ends the mark",
  [('if outcome.status != "PENDING" and self._in_flight(key) == decision_ref:', 'if self._in_flight(key) == decision_ref:', 1)],
  "test_same_call_while_in_flight_abstains"),
 ("the mark covers every call, not exactly this one",
  [('"adc_inflight", key', '"adc_inflight", "*"', 0), ('"adc_inflight", call["key"]', '"adc_inflight", "*"', 0), ('"adc_landed", key', '"adc_landed", "*"', 0)],
  "test_a_different_call_is_not_held_up"),
 ("the mark kept in memory only (lost on restart and restore)",
  [('        mark = self.ledger.latest("adc_inflight", key)\n', '        mark = self.ledger.latest("adc_inflight", key) if getattr(self, "_mem", None) is self.ledger else None\n', 1),
   ('        self._open()\n\n    # ------------------------------------------------------------------ the record', '        self._open()\n        self._mem = self.ledger\n\n    # ------------------------------------------------------------------ the record', 1)],
  "test_restart_keeps_the_open_call or test_branch_from_snapshot_keeps_the_open_call"),
]
def run(d, k=None):
    env = dict(os.environ, PYTHONPATH=os.path.join(d, "src"))
    r = subprocess.run([PY, "-c", "import c4a_adc_gate;print(c4a_adc_gate.__file__)"], env=env, capture_output=True, text=True, cwd=d)
    assert d.lower() in r.stdout.lower(), r.stdout + r.stderr
    cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", os.path.join(SRC, "tests", "test_rules.py")]
    if k: cmd += ["-k", k]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=d)
for label, edits, must in M:
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(SRC, "src"), os.path.join(d, "src"))
    f = os.path.join(d, F)
    text = open(f, encoding="utf-8", newline="").read()
    ok = True
    for old, new, n in edits:
        if old not in text:
            print(f"TARGET NOT FOUND  {label}: {old[:50]!r}"); ok = False; break
        text = text.replace(old, new) if n == 0 else text.replace(old, new, n)
    if not ok: continue
    open(f, "w", encoding="utf-8", newline="").write(text)
    whole = run(d)
    line = whole.stdout.strip().splitlines()[-1] if whole.stdout.strip() else whole.stderr[-200:]
    if not must:
        print(f"{'CAUGHT (BAD)' if whole.returncode else 'NOT CAUGHT (ok)'}  {label}  | {line}")
        continue
    each = []
    for name in must.split(" or "):
        r = run(d, name)
        each.append(f"{name}:{'FAILS' if r.returncode else 'passes'}")
    allfail = all(e.endswith("FAILS") for e in each)
    print(f"{'CATCHES' if allfail else 'MISSES '}  {label}  | suite: {line}\n    " + "\n    ".join(each))
