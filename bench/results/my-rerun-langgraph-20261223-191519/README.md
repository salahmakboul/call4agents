# LangGraph independent rerun on macOS

For [issue 16](https://github.com/salahmakboul/call4agents/issues/16), I changed the host and Python patch version to check whether the Windows observations reproduce on macOS. The benchmark drivers and configuration are unchanged.

- [1 December 2026 leaderboard](https://salahmakboul.github.io/call4agents/leaderboard/) archive SHA-256 `fa30990e1332e0d864fae482934fedca0415cc379dce127f9989b1f6298f93d3`
- macOS 26.5.2 arm64, Python 3.12.16, 23 December 2026 UTC. Windows archive Python 3.12.10.
- `python rerun_row.py langgraph --n 30 --guarded` in the extracted archive with network access denied. Payments are local simulated effects.
- Both modes used the guarded freeze. Its only addition to the default freeze is call4agents 0.7.3. See [pip freeze](pip-freeze.txt).

| Mode | Case | Payments per trial on both hosts | Windows n / median seconds | macOS n / median seconds |
| --- | --- | ---: | ---: | ---: |
| langgraph | crash | 2 | 30 / 11.35 | 30 / 6.10 |
| langgraph | control | 1 | 30 / 7.85 | 30 / 3.10 |
| langgraph guarded | crash | 1 | 30 / 13.65 | 30 / 8.20 |
| langgraph guarded | control | 1 | 5 / 4.10 | 30 / 3.20 |

Every trial matched the payment count shown. All crash trials recorded child exits `[0, 17, 0, 0]`, controls recorded `[0, 0]`.

The runner detected another approval request on resume (`asked_again=true`) in these files only: macOS langgraph/crash_10.json, macOS langgraph/crash_25.json, macOS langgraph/crash_26.json. The driver simulates a second yes in the reapproval phase. The data do not establish why the flag differs.

Guarded crashes reported `EffectInDoubt` on resume. The single recorded payment leaves the effect unresolved. Guarded controls reported `ran`.

The command ran 30 guarded controls, while the Windows archive contains five. Medians use each file's seconds field and describe these runs only. The comparison excludes edited cases.

The JSON files preserve the runner output except for replacing the absolute workspace prefix with `<work>` for privacy. Drivers are available in the linked archive.
