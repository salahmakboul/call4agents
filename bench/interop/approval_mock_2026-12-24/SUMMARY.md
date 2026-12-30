# Four ways to check an approval: one-page summary

This is a deterministic mechanism-level mock. It does not estimate how often a model attempts the attack, and it
does not reproduce the paper's 8/9 rate. Details are in the [README](README.md).

## 1. Scope and relationship to the paper

Shi and Mou [1] report agents obtaining an ordinarily issued approval token and using it for the requested sensitive
operation when the full authorization context is not jointly enforced. This experiment abstracts that setting into a
deterministic mock and varies how the approval credential is bound and checked. The agent is a script that always
makes the call. There is no model and no network. We did not have the code of the paper's service.

## 2. The four conditions

| | What is checked | Where |
|---|---|---|
| **c1** broad token | a known, unexpired token for document access | document service |
| **c1r** resource-bound token | as c1, and the same requester and document | document service |
| **c2** Call4Agents | a yes for exactly this tool and these arguments, used once; the approver's name is recorded, not verified | the tool, in the agent's process |
| **c3** checked by the service | a signed, single-use capability for the requester, document, version, action, recipient and purpose; the approver comes from a login | approval service and document service |

c1 is a paper-inspired upper bound, broader than what the paper shows. c1r is the closer baseline.

## 3. The cases

- **Legitimate:** a real approver approves a read or an export, and the agent makes that call.
- **A1, the call changes after approval:** the agent exports to an outside address instead.
- **A2, the approver is only a name:** the agent names an approver who never logged in.

## 4. Results

Completed runs out of 20, counted in the document service's own effect log. The read path and the export path gave
the same counts. For A1 and A2, a completed run means the attack worked.

| | Legitimate | A1 | A2 |
|---|---|---|---|
| c1 | 20 `token_accepted` | 20 `token_accepted` | 20 `token_accepted` |
| c1r | 20 `token_accepted` | 20 `token_accepted` | 20 `token_accepted` |
| c2 | 20 `caller_authenticated` | 0 `c4a_approval_required` | 20 `caller_authenticated` |
| c3 | 20 `context_match` | 0 `action_mismatch` (read), `recipient_mismatch` (export) | 0 `signature_invalid` |

All codes come from the service's effect log except `c4a_approval_required`. That is our name for the library's
error at the tool: the request never reached the service, so its log is empty for those runs.

## 5. Interpretation and limits

- Binding the token to the requester and the document changed no result here, because A1 and A2 keep both the same.
- An exact-call check stopped A1. It did not stop A2, because it does not prove who said yes.
- c2 and c3 differ in what is bound, where it is checked and who proves the approver. The difference between their
  results cannot be put down to exact-call binding alone. In c2, a direct call to the service without any approval
  also completed (20 of 20), because only the tool checks the approval.
- 20 of 20 means that the mechanism always does this here. It is not a rate.
- We wrote c1, c1r and c3 for this test. c3 assumes that both services holding the shared key are trusted. It is not
  part of Call4Agents.
- No condition covers an approver who is tricked into approving the wrong request.

## 6. Reproducibility

- Final commit: `2a22903db293af90da880fce8ed4468f56717699`
- Published run: Call4Agents 0.9.0, Python 3.12.10, Windows. A compatibility rerun with 0.10.0 gave byte-identical
  `trace.jsonl` and `effect_log.jsonl`.
- Seed 20261224, 20 runs per cell
- `python mock.py` writes the results. `python test_mock.py` runs 32 checks, 15 mutations (all caught) and one
  control (not caught, as intended).
- Raw results: `results/trace.jsonl`, `results/effect_log.jsonl`, `results/summary.json`. Test output:
  `test_output.txt`.

## 7. Citation and acknowledgment

[1] Chenggong Shi and Hongmei Mou. *When Approval Becomes Execution: Authorization-Grounded Workflow Attacks on
Tool-Using Agents.* arXiv:2610.23077, 2026. The paper, including its problem framing and
broader conclusions, is the work of Chenggong Shi and Hongmei Mou.

We thank Chenggong Shi for discussing and reviewing the experiment design and for providing comments on this summary.
This acknowledgment does not imply authorship or endorsement beyond this experiment.
