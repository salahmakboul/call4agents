# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""Crash x resume, one framework: python run.py <framework> <n>. Writes raw/<framework>.jsonl and prints a table.

Every run resumes. Expected if the crash is the cause: 1 payment without a crash, and 2 with it if the resume repeats.
"rig" cells (app_saves=0, no crash) load the state saved BEFORE the payment: they show what replaying old state does."""
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from pathlib import Path

H = Path(__file__).resolve().parent
DIST = {"langgraph": "langgraph", "pydantic_ai": "pydantic-ai-slim", "openai_agents": "openai-agents",
        "google_adk": "google-adk", "claude_sdk": "claude-agent-sdk"}
NAME = {"langgraph": "LangGraph", "pydantic_ai": "Pydantic AI", "openai_agents": "OpenAI Agents SDK"}


def call(args, **env):
    p = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, timeout=600, env={**os.environ, **env})
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return {"harness_error": (p.stderr or p.stdout)[-500:]}


def one(fw, crash, saves):
    if fw in NAME:
        r = call([H / "three_frameworks.py", "one", NAME[fw], "approve_then_crash" if crash else "no_crash", 1], APP_SAVES=str(saves), LG_DURABILITY=saves if isinstance(saves, str) else "")
        paid = r.get("paid", [])
        before = sum(x["phase"] == "approve" for x in paid)
        again = r.get("asked_again")
        bad = r.get("harness_error") or [v for k, v in r.items() if k.startswith("raised_in_")]
        codes = r.get("exit_codes", [])
        died = len(codes) > 1 and codes[1] in (17, -9)
    elif fw == "google_adk":
        r = call([H / "adk.py", "--one", "crash" if crash else "no crash, resumed"])
        paid, before = r.get("payments", []), r.get("paid_before_resume")
        again = bool((r.get("resume") or {}).get("asked_again"))
        bad = r.get("harness_error") or (r.get("resume") or {}).get("error") or (r.get("start") or {}).get("error")
        died = (r.get("approve") or {}).get("exit") in (17, -9)
    else:
        r = call([H / "claude_sdk.py", "--one", "crash" if crash else "control"])
        paid, before = [None] * r.get("payments", 0), r.get("paid_after_phase2")
        again = None
        bad = r.get("harness_error") or r.get("error")
        died = r.get("p2_exit") not in (0, None, "timeout")
    # a run counts only if the first phase paid exactly once and the crash happened when (and only when) it should
    valid = not bad and before == 1 and died == crash
    return {"valid": valid, "payments": len(paid), "paid_before_resume": before, "asked_again": again, "died": died,
            "problem": str(bad)[:400] if bad else None, "raw": r}


def main():
    fw, n = sys.argv[1], int(sys.argv[2])
    info = {"framework": fw, "version": metadata.version(DIST[fw]), "python": platform.python_version(),
            "os": platform.platform()}
    app = fw in ("pydantic_ai", "openai_agents")        # here the app stores the state; elsewhere the framework does
    cells = [(True, 1), (False, 1)] + ([(True, 0), (False, 0)] if app else [])
    if fw == "langgraph":                               # the same with each of LangGraph's own save settings
        cells += [(c, d) for d in ("sync", "async", "exit") for c in (True, False)]
    (H / "raw").mkdir(exist_ok=True)
    lines = [f"### {fw} {info['version']}, {info['os']}, Python {info['python']}", "",
             "| Crash | App saves after success | Valid runs | Payments: runs | Asked again | Not valid |", "|---|---|---|---|---|---|"]
    with open(H / "raw" / f"{fw}.jsonl", "w", encoding="utf8") as f:
        for crash, saves in cells:
            with ThreadPoolExecutor(3) as pool:         # three runs at a time; each has its own processes and folder
                rows = list(pool.map(lambda _: one(fw, crash, saves), range(n)))
            for i, r in enumerate(rows):
                f.write(json.dumps({**info, "crash": crash, "app_saves": bool(saves) if app else None,
                                    "durability": saves if isinstance(saves, str) else None, "run": i + 1, **r}) + "\n")
            f.flush()
            ok = [r for r in rows if r["valid"]]
            bad = [r for r in rows if not r["valid"]]
            lines.append(f"| {'yes' if crash else 'no'} | {('yes' if saves else 'NO (rig)') if app else ('durability=' + saves if isinstance(saves, str) else 'framework saves')} | {len(ok)}/{n} | "
                         f"{dict(Counter(r['payments'] for r in ok))} | {sum(bool(r['asked_again']) for r in ok)} | "
                         f"{(bad[0]['problem'] or 'wrong phase or exit') if bad else ''} |".replace("\n", " "))
            print(lines[-1], flush=True)
    out = "\n".join(lines) + "\n"
    (H / "raw" / f"{fw}_summary.md").write_text(out, encoding="utf8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8").write(out + "\n")
    sys.exit(any(x.split("|")[3].strip().startswith("0/") for x in lines[4:]))


if __name__ == "__main__":
    main()
