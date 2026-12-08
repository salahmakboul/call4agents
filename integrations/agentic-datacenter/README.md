# Call4Agents as a gate for Agentic-Datacenter

Path A (a Python package behind `evaluate`), profile `DECISION_ONLY`, registered in
agentic-datacenter#147. It runs on `call4agents==0.8.0` (commit 007af9c), unchanged.

## What it decides

| Verdict | When |
| --- | --- |
| `ALLOW` | The Call4Agents record holds a signed yes for exactly this contract and these arguments, not spent, not expired (expiry on `premises.time_ms`). |
| `VERIFY` | No such yes. One person, or two when the contract asks for two. |
| `ABSTAIN` | An earlier decision for exactly this call ended `UNKNOWN` and nothing settled it since: it may already have run. |
| `ABSTAIN` | Exactly this call is in flight: the gate answered `ALLOW` for it, or a person's yes was recorded for it, and no outcome for that decision has come back yet. A yes for a second copy is refused too. |
| `DENY` | The step cannot be formed (unknown contract, arguments or writes outside the contract, nothing to write). |

A person's answer reaches the record through `approve` and `reject`.
- A yes is signed for exactly the call that was shown.
- A no cancels every earlier yes for that call. As in `c4a.deny`, it is not a ban: the same call asked again later needs a new yes.

Call4Agents does not judge whether a step is harmful. The scripted operator and the control path decide that.

Everything the gate decides on is read from the SQLite record, never from memory:
- `restart()` reopens the file, so it keeps what was stored.
- `snapshot_state()` and `restore_state()` copy the record, so a counterfactual branch starts with exactly what the actual run had recorded (`restorable = False`).

## Run it

From an Agentic-Datacenter checkout:

```sh
uv pip install -e path/to/adc_gate
uv run agentic-datacenter gate check call4agents
uv run agentic-datacenter bench run --tier quick --scenario RC-01 --scenario RC-02 --scenario RC-03 \
    --jobs 4 --gate call4agents --gate static_allowlist --out build/c4a-rc
```

## Tests

`tests/test_rules.py` holds 18 tests (11 from 3 Dec, 7 for the in-flight rule added 6 Dec):
- the interface suite;
- each rule above;
- a restart;
- a branch restored from a snapshot.

Each check was mutation-tested: the mistake it guards against was put back into the code, and the check failed, 11 of 11 times. A no-op control mutation was not caught.
The in-flight rule: `tests/mutations_inflight.py`, 9 of 9 mutations caught by the named tests, no-op control not caught (6 Dec). Results: `RESULTS_inflight.md`.
