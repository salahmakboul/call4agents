"""Count the raw rows in runs/ and print the tables of README.md.  python count.py"""
import collections
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
rows = [json.loads(line) for p in sorted(Path(__file__).with_name("runs").glob("*.jsonl")) for line in p.open(encoding="utf-8")]
A, B = [r for r in rows if "fix" in r], [r for r in rows if "reply_ms" in r]
problems = [r for r in rows if r["problem"]]
CASES = ("crash_after", "crash_in_flight", "crash_before", "two_orders")
print(f"{len(rows)} runs, {len(problems)} with a problem\n")
print("| Fix | " + " | ".join(CASES) + " |\n|---|" + "---|" * len(CASES))
for fix in ("none", "new_key", "args_key", "look_first", "saved_key", "call4agents"):
    cells = []
    for case in CASES:
        r = [x for x in A if (x["fix"], x["case"]) == (fix, case)]
        paid = ", ".join(f"{n} paid: {c}" for n, c in sorted(collections.Counter(x["payments"] for x in r).items()))
        stop = sum(x["stopped_for_a_person"] for x in r)
        cells.append(f"right {sum(x['right'] for x in r)}/{len(r)} ({paid}" + (f"; stopped {stop}" if stop else "") + ")")
    print(f"| {fix} | " + " | ".join(cells) + " |")
split = {(x["fix"], x["case"]): set() for x in A}
for x in A:
    split[x["fix"], x["case"]].add((x["payments"], x["stopped_for_a_person"]))
print("\ncells where frameworks or systems differ:", [k for k, v in split.items() if len(v) > 1] or "none")
print("\n| Framework | Answer after | Killed | Paid twice | Last kill that paid twice | First kill that paid once | Not killed: paid twice |\n|---|---|---|---|---|---|---|")
for f in sorted({x["framework"] for x in B}):
    for ms in (50, 500):
        r = [x for x in B if (x["framework"], x["reply_ms"]) == (f, ms)]
        k, n = [x for x in r if x["kill_ms"] is not None], [x for x in r if x["kill_ms"] is None]
        two, one = [x["kill_ms"] for x in k if x["payments"] == 2], [x["kill_ms"] for x in k if x["payments"] == 1]
        print(f"| {f} | {ms} ms | {len(k)} | {len(two)} | {max(two):.0f} ms | {min(one):.0f} ms | {sum(x['payments'] == 2 for x in n)}/{len(n)} |")
