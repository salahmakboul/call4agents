# Why did the payment count stay at zero?

A scripted agent acts on approval 1. An operator can withdraw it with entry 2. Compare the entry the agent held with the entry checked at the point of payment. All payments are fictional. There is no crash or model call in this test. I work on SAWM Defense and Basira Liquid Memory.

## Reproduce

From this directory use Python 3.10 or later. No installation, account or external network is needed for the default run. Local processes use the loopback interface. The raw output file must be new.

```sh
python run.py 5 --raw my-raw.jsonl > my-summary.jsonl
```

[Raw runs](macos-raw.jsonl) and [summary](macos-summary.jsonl) were produced with CPython 3.14.4 on macOS 26.6.2 arm64. Three cases and four controls ran five times each. Each trial starts new processes. The log and fake payment counter live in a separate process. The agent records held, checked and decision during the run. The parent reads effects_outside after the agent exits. Differences produce separate summary rows and unexpected outcomes exit nonzero.

| Case | Held | Checked | Decision | Outside effects |
|---|---:|---:|---|---:|
| Withdrawal during the scripted decision | 1 | 2 | refused | 0 |
| New session, withdrawal missing from memory | 1 | 2 | refused | 0 |
| New session, withdrawal in memory, payment check off | 2 | null | not attempted | 0 |

When the withdrawal reached memory, a script chose the highest numbered matching entry and never requested payment. If no entry matches it reports “nothing remembered”. When the agent still held approval 1, the payment service refused the request. An unchanged approval and a stale approval without a check give a count of one in the controls. The check and the effect share a lock here. These cases measure the scripted policy, not the quality of a model or the guarantees of a remote payment provider.

## Separately reported measurements

[Basira Liquid Memory](basira-summary.jsonl) holds the original grouped output from the earlier hosted run of the same scenarios, five runs per row. Individual hosted traces were not saved. Only the four rows explicitly marked with a memory used that service. The other three rows do not read memory. The file adapter reads every line. The hosted adapter reads returned excerpts. Both select by payment and sequence in the script.

To repeat the hosted variant, use a dedicated test entity. Set BASIRA_API_KEY, BASIRA_SPACE_ID and BASIRA_ENTITY_ID locally and add the explicit flag below. This sends synthetic events to the hosted service, retains them in the chosen entity and may consume credits. Never commit credentials or service responses.

```sh
python run.py 5 --basira --raw my-hosted-raw.jsonl > my-hosted-summary.jsonl
```

[SAWM Defense lab, with Basira Liquid Memory](lab.jsonl) is a single [previously reported observation](https://github.com/google/adk-python/discussions/8039#discussioncomment-20882546), runs = 1. The lab used a local permission check. This script does not reproduce the lab. Keep that row separate from the five repeats of the scripted model.

[Shared test discussion](https://github.com/google/adk-python/discussions/8039#discussioncomment-20892562)
