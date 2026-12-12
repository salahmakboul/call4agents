"""Summarize results/raw.jsonl: per variant, effects over runs, what the record says, what the API says.
Also checks AMEP's point about cases 2 and 3: are the records left by the two kill points the same?
Usage: python summarize.py <raw.jsonl> <summary.json>"""
import collections
import json
import re
import sys

raw = [json.loads(line) for line in open(sys.argv[1])]
by = collections.defaultdict(list)
for r in raw:
    by[r["variant"]].append(r)


def short(api):
    if api is None:
        return "-"
    return re.sub(r"billing\.pay\{.*?\} ", "", api)[:60]


summary = {}
for v, rs in by.items():
    summary[v] = {
        "amep_case": rs[0]["amep_case"], "kill": rs[0]["kill"], "plan": rs[0]["plan"],
        "amep_expected": rs[0]["amep_expected"], "runs": len(rs),
        "first_exit": collections.Counter(r["first_exit"] for r in rs),
        "effects_before_restart": collections.Counter(r["effects_before_restart"] for r in rs),
        "effects": collections.Counter(r["effects"] for r in rs),
        "state_after_restart": collections.Counter(json.dumps(r["restart"]["state_after_restart"]) for r in rs),
        "api": collections.Counter(short(r["restart"].get("api")) for r in rs),
        "state_end": collections.Counter(json.dumps(r["restart"]["state_end"]) for r in rs),
        "approvals_spent_of_given": collections.Counter(f'{r["approvals_spent"]}/{r["approvals_given"]}' for r in rs),
        "restart_failed": sum(1 for r in rs if r["restart"] is None),
    }
    summary[v] = {k: (dict(x) if isinstance(x, collections.Counter) else x) for k, x in summary[v].items()}

# Cases 2 and 3: the record after the kill, with the process identity (owner) removed and timestamps not read.
rec = lambda v: {json.dumps(r["record_after_kill_normalized"]) for r in by[v]}
summary["records_2_vs_3"] = {
    "distinct_records_case2": len(rec("2")), "distinct_records_case3": len(rec("3")),
    "identical": rec("2") == rec("3"),
    "rows": [row[1] for row in by["2"][0]["record_after_kill_normalized"]],
}
json.dump(summary, open(sys.argv[2], "w"), indent=1, default=str)
for v, s in summary.items():
    print(v, json.dumps(s, default=str))
