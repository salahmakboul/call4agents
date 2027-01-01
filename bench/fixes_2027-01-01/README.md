# Do the obvious fixes work, and how wide is the dangerous moment? (1 January 2027)

The [plan](PREREGISTRATION.md) was written before the runs. Three agent frameworks, a scripted model, a fake bank, one approval:
LangGraph 1.2.24 (`durability="sync"`), Pydantic AI 2.77.0 and OpenAI Agents SDK 0.26.0. 4,200 runs on GitHub's machines,
all valid. `python count.py` prints every number below from the raw rows in `runs/`.

## A. Six ways to write the payment tool

Runs with the right number of payments, out of 120 per cell (3 frameworks, Linux and Windows, 20 each). All frameworks and both
systems gave the same result in every cell.

| In the payment tool | Killed after the payment | The same, but the bank shows it later | Killed before the payment | Two honest orders, same amount and payee |
|---|---:|---:|---:|---:|
| nothing | 0 (paid twice) | 0 (paid twice) | 120 | 120 |
| a payment ID made new in every call | 0 (paid twice) | 0 (paid twice) | 120 | 120 |
| a payment ID made from amount and payee | 120 | 120 | 120 | **0 (the second order is not paid)** |
| ask the bank first, then pay | 120 | **0 (paid twice)** | 120 | 120 |
| **a payment ID that was saved before the call** | **120** | **120** | **120** | **120** |
| Call4Agents, default | 120, stops for a person | 120, stops for a person | **0 (not paid, stops for a person)** | 120 |

- **If the service checks a payment ID, and keeps it long enough, use a saved ID. It was right in every case, and our library was not:**
  it never paid twice, but it cannot know that nothing was paid, so it stopped and a person had to look.
- The saved ID works here because this bank refuses a repeated ID. How long real services remember one, and which have none, is on
  the [Can I retry?](https://salahmakboul.github.io/call4agents/retry/) list.
- We tested the library's default. Its `reconcile=` and `key=` options use the service's own answer or ID; they were not part of this test.
- None of these fixes is our idea. Payment IDs are an old and well-known method.

## B. Killed at a random moment

The bank books at once, and its answer comes back after 50 or 500 ms. Another process kills the agent at a random moment in the
1,000 ms after the booking. Then a new process resumes.

| Framework | Answer after | Killed before the answer: paid twice | Killed after the answer: paid twice | Not killed: paid twice |
|---|---:|---:|---:|---:|
| LangGraph | 50 ms | 9 of 9 | 1 of 191 | 0 of 20 |
| LangGraph | 500 ms | 98 of 98 | 0 of 102 | 0 of 20 |
| OpenAI Agents SDK | 50 ms | 9 of 9 | 2 of 191 | 0 of 20 |
| OpenAI Agents SDK | 500 ms | 98 of 98 | 1 of 102 | 0 of 20 |
| Pydantic AI | 50 ms | 10 of 10 | 0 of 190 | 0 of 20 |
| Pydantic AI | 500 ms | 98 of 98 | 1 of 102 | 0 of 20 |

The dangerous moment is about as long as the service takes to answer, plus a few milliseconds until the framework has saved
the result. Every kill before the answer gave a second payment after the restart.

## Limits
- The bank is a small SQLite file, the model is scripted, and the task is one payment.
- The random moments come from a fixed start number, so the three frameworks were killed at the same moments. They are not three
  independent samples. The times are also rounded and measured from outside the agent, so "a few milliseconds" is not exact.
- This shows how wide the moment is in this setup. It does not say how often a crash happens in real use.
- Resuming means that the app starts the saved run again. An app that asks the bank or a person first can avoid the second payment.
- This is a reliability problem, not a security hole, and the frameworks are not breaking a promise.
