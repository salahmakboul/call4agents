"""random_kill.py <framework> <n>: test B of PREREGISTRATION.md. Kills the agent from outside at a random moment."""
import json, os, platform, random, sqlite3, subprocess as sp, sys, tempfile, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
SPAN = 1000                                                # ms after the booking


def one(job):
    fw, reply, kill_ms = job
    d = Path(tempfile.mkdtemp(prefix="rk_")); bank = str(d / "bank.sqlite"); w = d / "order-1"; w.mkdir()
    env = {**os.environ, "BANK": bank, "FIX": "none", "APP_SAVES": "1", "REPLY_MS": str(reply), "LG_DURABILITY": "sync"}
    run = lambda ph: [sys.executable, str(HERE / "rig.py"), fw, str(w), "no_crash", ph]
    a = sp.run(run("start"), env=env, capture_output=True, timeout=300).returncode
    p = sp.Popen(run("approve"), env=env, stdout=sp.DEVNULL, stderr=sp.DEVNULL); booked = Path(bank + ".booked"); t = time.time()
    while not booked.exists() and p.poll() is None and time.time() - t < 120: time.sleep(0.0005)
    t0 = time.perf_counter(); ended = None
    if kill_ms is not None:
        while (time.perf_counter() - t0) * 1000 < kill_ms: time.sleep(0.0005)
        ended = p.poll() is not None                       # the run had finished before the kill
        p.kill()
    at = (time.perf_counter() - t0) * 1000; p.wait()
    b = sp.run(run("resume"), env={**env, "REPLY_MS": "0"}, capture_output=True, text=True, timeout=300)
    n = sqlite3.connect(bank).execute("select count(*) from pay").fetchone()[0]
    return {"framework": fw, "reply_ms": reply, "kill_ms": None if kill_ms is None else round(at, 1), "finished_before_kill": ended, "payments": n,
            "problem": "" if a == 0 and b.returncode == 0 else (b.stderr.strip().splitlines() or ["?"])[-1][:300]}


if __name__ == "__main__":
    fw, n = sys.argv[1], int(sys.argv[2]); (HERE / "raw").mkdir(exist_ok=True); rnd = random.Random(20270101)
    jobs = [(fw, r, rnd.uniform(0, SPAN)) for r in (50, 500) for _ in range(n)] + [(fw, r, None) for r in (50, 500) for _ in range(max(2, n // 10))]
    with ThreadPoolExecutor(2) as ex: rows = list(ex.map(one, jobs))
    (HERE / "raw" / f"random_{fw.replace(' ', '_')}_{platform.system()}.jsonl").write_text("".join(json.dumps({**r, "os": platform.platform()}) + "\n" for r in rows), encoding="utf8")
    out = [f"### {fw}, {platform.platform()}", "| Answer after | Kill | Payments: runs | Latest kill that paid twice | Earliest kill that paid once | Problems |", "|---|---|---|---|---|---|"]
    for r in (50, 500):
        for k in (True, False):
            x = [y for y in rows if y["reply_ms"] == r and (y["kill_ms"] is not None) == k]
            two, oneP = [y["kill_ms"] for y in x if y["payments"] == 2 and k], [y["kill_ms"] for y in x if y["payments"] == 1 and k]
            out.append(f"| {r} ms | {'random' if k else 'none'} | {dict(Counter(y['payments'] for y in x))} | {max(two, default='-')} | {min(oneP, default='-')} | {sum(bool(y['problem']) for y in x)} |")
    print("\n".join(out)); [print(y) for y in rows if y["problem"]][:5]
    if os.environ.get("GITHUB_STEP_SUMMARY"): open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8").write("\n".join(out) + "\n")
    sys.exit(any(y["problem"] for y in rows))
