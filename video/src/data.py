"""Read the counts the video shows from the saved run records (never typed in by hand).

Source: c4a-finding/runs_2026-12-01/ (the 1 Dec 2026 rerun, measured 30 Nov 2026).
Counted like launch_2dec/recount_signoff.py and the trailer (marketing/trailer/make_trailer.py):
  unguarded crash   = files with kind "crash"   whose top-level "payments" == 2
  unguarded control = files with kind "control" whose "payments" == 1
  guarded crash     = files with kind "crash" (crash_NN only; the extra MAF crash_back1 runs are a
                      different kind and are NOT counted, as signed in SIGNOFF.md claim 2)
                      whose "payments" == 1 and whose guard calls were all EffectInDoubt (in doubt)
  guarded control   = files with kind "control" whose "payments" == 1
The result is compared with the numbers signed in launch_2dec/SIGNOFF.md ("Numbers the texts may use");
any difference stops the render (exit 1).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_RUNS = HERE.parents[3] / "c4a-finding" / "runs_2026-12-01"

# display name, folder; order = order on screen
FRAMEWORKS = [
    ("LangGraph", "langgraph"),
    ("Pydantic AI", "pydantic_ai"),
    ("OpenAI Agents SDK", "openai_agents"),
    ("Google ADK", "google_adk"),
    ("Microsoft Agent Framework", "microsoft_agent_framework"),
    ("Claude Agent SDK", "claude_agent_sdk"),
]

# SIGNOFF.md "Numbers the texts may use (and nothing else)" (+ SIGNOFF_TEXTS.md: the 1 Dec rerun numbers signed, same totals)
SIGNED = {
    6: dict(frameworks=6, crash2=140, crashN=140, ctrl1=140, ctrlN=140, g_crash1=180, g_crashN=180, g_doubt=180,
            g_ctrl1=30, g_ctrlN=30,
            rows={"langgraph": 30, "pydantic_ai": 30, "openai_agents": 30, "google_adk": 10,
                  "microsoft_agent_framework": 10, "claude_agent_sdk": 30}),
    5: dict(frameworks=5, crash2=110, crashN=110, ctrl1=110, ctrlN=110, g_crash1=150, g_crashN=150, g_doubt=150,
            g_ctrl1=25, g_ctrlN=25,
            rows={"langgraph": 30, "pydantic_ai": 30, "openai_agents": 30, "google_adk": 10,
                  "microsoft_agent_framework": 10}),
}


def _records(folder: Path):
    for f in sorted(folder.glob("*.json")):
        yield f, json.loads(f.read_text(encoding="utf-8"))


def count(n_fw: int, runs: Path = DEFAULT_RUNS):
    fws = FRAMEWORKS[:n_fw]
    c = dict(frameworks=0, crash2=0, crashN=0, ctrl1=0, ctrlN=0, g_crash1=0, g_crashN=0, g_doubt=0,
             g_ctrl1=0, g_ctrlN=0, rows={}, files=[], c4a_versions=set(), dates=set())
    for _, key in fws:
        crash_here = 0
        for f, r in _records(runs / key):
            kind = r.get("kind")
            if kind == "crash":
                c["crashN"] += 1
                c["crash2"] += r["payments"] == 2
                crash_here += r["payments"] == 2
                c["files"].append(str(f))
            elif kind == "control":
                c["ctrlN"] += 1
                c["ctrl1"] += r["payments"] == 1
                c["files"].append(str(f))
            c["dates"].add(r.get("date"))
        if crash_here:
            c["frameworks"] += 1
        c["rows"][key] = crash_here
        for f, r in _records(runs / (key + "_guarded")):
            kind = r.get("kind")
            res = r.get("result", {})
            if kind == "crash":
                c["g_crashN"] += 1
                c["g_crash1"] += r["payments"] == 1
                calls = res.get("guard_calls") or []
                c["g_doubt"] += bool(calls) and set(calls) == {"EffectInDoubt"}
                c["files"].append(str(f))
                c["c4a_versions"].add((res.get("call4agents") or {}).get("version"))
            elif kind == "control":
                c["g_ctrlN"] += 1
                c["g_ctrl1"] += r["payments"] == 1
                c["files"].append(str(f))
                c["c4a_versions"].add((res.get("call4agents") or {}).get("version"))
            c["dates"].add(r.get("date"))
    return c


def checked(n_fw: int, runs: Path = DEFAULT_RUNS):
    """Count, then refuse to go on unless every on-screen number equals the signed one."""
    c = count(n_fw, runs)
    want = SIGNED[n_fw]
    bad = [f"{k}: counted {c[k]} signed {v}" for k, v in want.items() if c[k] != v]
    if c["c4a_versions"] != {"0.7.3"}:
        bad.append(f"call4agents versions in guarded runs: {c['c4a_versions']} (signed: 0.7.3)")
    if c["dates"] != {"2026-11-30"}:
        bad.append(f"run dates: {c['dates']} (signed: measured 30 Nov 2026)")
    if bad:
        sys.exit("NUMBERS DO NOT MATCH SIGNOFF.md - render stopped:\n  " + "\n  ".join(bad))
    return c


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    a = ap.parse_args()
    for n in (6, 5):
        c = checked(n, a.runs)
        print(n, "frameworks:", {k: v for k, v in c.items() if k not in ("files",)}, "files:", len(c["files"]))
    print("OK: counts match SIGNOFF.md")
