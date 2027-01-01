"""fixes.py <framework> <n>: test A of PREREGISTRATION.md. Writes raw/fixes_<framework>_<os>.jsonl and prints a table."""
import json, os, platform, sqlite3, subprocess as sp, sys, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
FIXES = ["none", "new_key", "args_key", "saved_key", "look_first", "call4agents"]
CASES = {"crash_after": 1, "crash_in_flight": 1, "crash_before": 1, "two_orders": 2}


def phase(fw, work, case, ph, env):
    p = sp.run([sys.executable, str(HERE / "rig.py"), fw, str(work), case, ph], capture_output=True, text=True, timeout=300, env={**os.environ, **env})
    return p.returncode, (p.stderr.strip().splitlines() or [""])[-1][:300]


def one(job):
    fw, fix, case, i = job
    d = Path(tempfile.mkdtemp(prefix="fix_")); bank = str(d / "bank.sqlite")
    env = {"BANK": bank, "FIX": fix, "APP_SAVES": "1", "LG_DURABILITY": "sync", "IN_FLIGHT": "1" if case == "crash_in_flight" else "0",
           "CRASH": "before" if case == "crash_before" else "after"}
    codes, problem = [], ""
    for n in range(2 if case == "two_orders" else 1):
        e = {**env, "ORDER": f"order-{n + 1}"}; w = d / e["ORDER"]; w.mkdir()
        for ph in ("start", "approve", "resume"):
            code, err = phase(fw, w, "no_crash" if case == "two_orders" else "approve_then_crash", ph, e); codes.append(code)
            want = (17, -9) if ph == "approve" and case != "two_orders" else (0,)
            if code not in want: problem = f"{ph}: exit {code}: {err}"
    Path(bank + ".settled").touch()
    pays = sqlite3.connect(bank).execute("select count(*) from pay").fetchone()[0] if Path(bank).exists() else 0
    asked = any((d / f"order-{n}" / "asked_again.txt").exists() for n in (1, 2))
    stopped = Path(bank + ".stopped").read_text() if Path(bank + ".stopped").exists() else ""
    return {"framework": fw, "fix": fix, "case": case, "i": i, "payments": pays, "right": pays == CASES[case], "stopped_for_a_person": bool(stopped or asked),
            "why": stopped or ("asked again" if asked else ""), "exit_codes": codes, "problem": problem}


if __name__ == "__main__":
    fw, n = sys.argv[1], int(sys.argv[2]); (HERE / "raw").mkdir(exist_ok=True)
    jobs = [(fw, f, c, i) for f in FIXES for c in CASES for i in range(n)]
    with ThreadPoolExecutor(int(os.environ.get("AT_ONCE", "4"))) as ex: rows = list(ex.map(one, jobs))
    name = f"fixes_{fw.replace(' ', '_')}_{platform.system()}"
    (HERE / "raw" / f"{name}.jsonl").write_text("".join(json.dumps({**r, "os": platform.platform()}) + "\n" for r in rows), encoding="utf8")
    out = [f"### {fw}, {platform.platform()}", "| Fix | " + " | ".join(f"{c} (right: {k})" for c, k in CASES.items()) + " |", "|---" * (len(CASES) + 1) + "|"]
    for f in FIXES:
        cells = []
        for c in CASES:
            r = [x for x in rows if x["fix"] == f and x["case"] == c]
            cells.append(f"{dict(Counter(x['payments'] for x in r))}, stopped {sum(x['stopped_for_a_person'] for x in r)}, problems {sum(bool(x['problem']) for x in r)}")
        out.append(f"| {f} | " + " | ".join(cells) + " |")
    print("\n".join(out)); [print(x) for x in rows if x["problem"]][:5]
    if os.environ.get("GITHUB_STEP_SUMMARY"): open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8").write("\n".join(out) + "\n")
    sys.exit(any(x["problem"] for x in rows))
