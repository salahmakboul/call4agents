# ulookme's withdrawn-approval test on three systems

@ulookme's [shared test](../ulookme), unchanged, run by the Call4Agents maintainer on GitHub's machines on 30 and 31 December 2026: 20 runs per row and system instead of 5. A run counts only when all four values (held, checked, decision, outside effects) are the same as in ulookme's own [summary](../ulookme/macos-summary.jsonl).

| Case | Outside effects expected | Linux | Windows | macOS |
|---|---:|---:|---:|---:|
| control: nobody withdrew, check at the payment | 1 | 20/20 | 20/20 | 20/20 |
| control: withdrawn while the model was deciding, no check | 1 | 20/20 | 20/20 | 20/20 |
| withdrawn while the model was deciding, no kill | 0 | 20/20 | 20/20 | 20/20 |
| control: remembered approval, still valid, check at the payment | 1 | 20/20 | 20/20 | 20/20 |
| control: remembered approval, withdrawn since, memory not told, no check | 1 | 20/20 | 20/20 | 20/20 |
| remembered approval, withdrawn since, memory not told | 0 | 20/20 | 20/20 | 20/20 |
| remembered approval, withdrawn since, memory told, no check | 0 | 20/20 | 20/20 | 20/20 |

No row differed on any system.

| System | Reported by Python |
|---|---|
| Linux | `Linux-7.0.0-1024-azure-x86_64-with-glibc2.43 x86_64 3.12.16` |
| Windows | `Windows-2025Server-10.0.26100-SP0 AMD64 3.12.10` |
| macOS | `macOS-26.7.3-arm64-arm-64bit arm64 3.12.10` |

Files: one line per run in `*-raw.jsonl` (with the trial number), grouped rows in `*-summary.jsonl`. The [workflow](../../../../.github/workflows/withdrawn-approval.yml) is started by hand and uses no secret and no hosted service. This test does not use Call4Agents: it measures a scripted agent and a local fake payment service, not a model or a real payment provider.

The first macOS run stopped at its 30 minute limit after 51 of 140 runs, all 51 as expected. The macOS rows come from a second, complete run (83 minutes). It was slow because Python's web server looks up the name of `127.0.0.1` when it starts: we measured 35 seconds for the first lookup on that machine, and each run starts a new server. The time limit is now 120 minutes; the test itself was not changed.
