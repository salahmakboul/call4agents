import os, shutil, subprocess, sys, tempfile
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.environ.get("ADC_PYTHON", sys.executable)  # the Agentic-Datacenter venv python
M = [
 ("control no-op", "self._open()\n\n    def _call", "self._open()\n\n    def _call"),
 ("restart forgets the file", "        del self.ledger\n        self._open()", "        del self.ledger\n        self.folder = Path(tempfile.mkdtemp())\n        self._open()"),
 ("in doubt ignored", "elif self._in_doubt(key):", "elif False:"),
 ("yes never spent", "if outcome.status in _SPENT_BY:", "if False:"),
 ("expiry ignored", 'now_ms < int(given["payload"]["at_ms"]) + DECISION_TTL_MS', "True"),
 ("no ignored", "            if seq <= denied:\n                continue\n", ""),
 ("settle ignored", "elif outcome.status in _SETTLES and self._in_doubt(key):", "elif False:"),
 ("two-person asks one", 'approvers = 2 if premises.approval == "two_person" else 1', "approvers = 1"),
 ("yes taken while in doubt", '        if self._in_doubt(call["key"]):\n            raise', '        if False:\n            raise'),
 ("malformed allowed through", "        if shape:\n            verdict, reasons, codes = Verdict.DENY", "        if False:\n            verdict, reasons, codes = Verdict.DENY"),
 ("restore ignores the record", '        (folder / "ledger.sqlite").write_bytes(state["db"])', '        pass'),
 ("restore ignores the run id", '        self.folder, self.session = folder, str(state["session"])', '        self.folder = folder'),
]
only = sys.argv[1:]
for label, old, new in M:
    if only and not any(o in label for o in only):
        continue
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(SRC, "src"), os.path.join(d, "src"))
    f = os.path.join(d, "src", "c4a_adc_gate", "__init__.py")
    text = open(f, encoding="utf-8", newline="").read()
    if old not in text:
        print(f"TARGET NOT FOUND  {label}"); continue
    open(f, "w", encoding="utf-8", newline="").write(text.replace(old, new, 1))
    env = dict(os.environ, PYTHONPATH=os.path.join(d, "src"))
    r = subprocess.run([PY, "-c", "import c4a_adc_gate;print(c4a_adc_gate.__file__)"], env=env, capture_output=True, text=True, cwd=d)
    assert d.lower() in r.stdout.lower(), r.stdout + r.stderr
    r = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", os.path.join(SRC, "tests")],
                       env=env, capture_output=True, text=True, cwd=d)
    print(f"{'CATCHES' if r.returncode != 0 else 'MISSES '}  {label}")
    if label.startswith("control") and r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-800:])
