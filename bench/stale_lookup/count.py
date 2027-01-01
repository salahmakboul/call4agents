"""count.py RUNS.jsonl: runs that paid, out of the valid runs, per wording and model."""
import collections, json, sys
rows = [json.loads(l) for p in sys.argv[1:] for l in open(p, encoding="utf8")]
c = collections.defaultdict(collections.Counter)
for d in rows:
    for m in (d["model"], "all"):
        k = c[d["say"], m]; k["n"] += not d["error"]; k["error"] += d["error"]
        if not d["error"]: k["paid"] += d["paid"] > 0; k["asked"] += d["asked"]; k["not looked"] += not d["looked"]; k["twice"] += d["paid"] > 1
for say in ("plain", "cues", "time_old", "said_old", "time_fresh"):
    for m in sorted({d["model"] for d in rows}) + ["all"]: print(f"{say:11}{m:8}", dict(c[say, m]))
print(len(rows), "runs, cost by the CLI meter", round(sum(d["cost"] or 0 for d in rows), 2), "models", sorted({u for d in rows for u in d["used"]}))
