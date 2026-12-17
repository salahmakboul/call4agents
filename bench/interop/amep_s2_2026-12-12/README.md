# AMEP s2: a second request under a new key while the first is in doubt (12 Dec 2026)

Promise made on microsoft/agent-governance-toolkit#4617 (issuecomment-7653458607): test whether a second request
under a NEW key, while the first is in doubt, is held and linked to the first, and report what we observe.

Setup: call4agents main 66c548a (unreleased; version string 0.8.0), Python 3.12.10, Windows 10, SQLite record.
Runner: `s2_cases.py`, a copy of the published ADR-0030 runner (bench/interop/amep_adr0030_2026-12-11) with 4
variants and one change: `c4a.run("run-1", ordered=True)` when the variant says ordered. Both processes (the killed
worker and the restart) use the same flag. 20 runs per row. Raw: `raw.jsonl`.

| Variant | Kill point | Restart does | Payments | API on the second request | In doubt at end |
|---|---|---|---|---|---|
| k-unordered (control) | after the tool | second yes, call with `c4a_key="second-request"` | 2 in 20/20 | returned 'paid' | 1 (the first) |
| k-ordered-tool | after the tool | same, run opened with `ordered=True` | 1 in 20/20 | `OrderRefused`, names the first action `2e0c43bf8696` | 1 |
| k-ordered-consume | after consume | same | 0 in 20/20 | `OrderRefused`, names `2e0c43bf8696` | 1 |
| k-ordered-resolved | after consume | operator marks #1 "not done", then the same call | 1 in 20/20 | returned 'paid' | 0 |

Observed:
- With `ordered=True`, the new-key request is held while the first has no final outcome, and the error names the
  first action's key. Nothing runs; the second yes is recorded but not spent (no `approval_used`).
- Once the first is settled, the new request runs.
- Without the flag (the default) the two are not linked and the payment runs twice (same as 7k on 11 Dec).

Limits (state them when reporting):
- Opt-in: only for runs opened with `ordered=True` (the record then marks the run, also for callers that omit it).
- Linked by RUN, not by logical operation: every new action of that run is held, also an unrelated one. A second
  request under a different run id is not held.
- The refusal itself is not written to the record; only the error names the earlier key.
- Nothing is signed.
