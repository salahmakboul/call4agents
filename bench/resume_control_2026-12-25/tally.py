# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""Recounts results/ from the raw lines: python tally.py"""
import json
from collections import Counter, defaultdict
from pathlib import Path

c = defaultdict(Counter)
bad = 0
for f in sorted((Path(__file__).parent / "results").rglob("*.jsonl")):
    for line in f.read_text(encoding="utf8").splitlines():
        r = json.loads(line)
        bad += not r["valid"]
        setting = r.get("durability") or {None: "default", True: "default", False: "app never saves (rig)"}[r["app_saves"]]
        c[r["framework"], setting, "crash" if r["crash"] else "no crash"][
            f"paid {r['payments']}x" + (", asked again" if r["asked_again"] else "")] += 1
for k, v in sorted(c.items()):
    print(" | ".join(k), "|", dict(v))
print("runs", sum(sum(v.values()) for v in c.values()), "not valid", bad)
