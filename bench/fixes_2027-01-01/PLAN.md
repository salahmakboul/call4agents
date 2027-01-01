# Written before the runs (1 January 2027)

Both tests use the same three agents as [resume_control_2026-12-25](../resume_control_2026-12-25) (scripted model, fake bank, one
approval, no second yes): LangGraph (`durability="sync"`), Pydantic AI, OpenAI Agents SDK. The bank is a small SQLite file.

## A. Do the obvious fixes work? (`fixes.py`)
| Fix in the payment tool | What it does |
|---|---|
| none | pays |
| new_key | sends a payment ID to the bank, made new in every call (a common mistake) |
| args_key | the payment ID is a hash of amount and payee |
| saved_key | the payment ID is the order and the ID of the approved call, which the framework has saved |
| look_first | asks the bank for a payment with that ID as its reference before paying; this bank does not refuse a repeated ID |
| call4agents | the library's default: an unknown result is not repeated, a person decides |

| Case | Right number of payments |
|---|---|
| crash_after: killed right after the bank booked it | 1 |
| crash_in_flight: the same, but the bank shows the payment only later | 1 |
| crash_before: killed just before the bank gets it | 1 |
| two_orders: two approved orders, same amount and payee, no crash | 2 |

20 runs per cell on Linux and 20 on Windows. Counted: rows at the bank after everything has settled, and if the run stopped for a person.
We expect: no fix is right in all four cases without help from the bank; saved_key is right in all four, because this bank checks IDs;
call4agents never pays twice but stops in the three crash cases, also in crash_before, where nothing was paid.
We publish what comes out, also if our library looks worse than a plain payment ID.

## B. How wide is the dangerous moment? (`random_kill.py`)
The bank books at once and the answer comes back after R milliseconds (R = 50, 500). A second process kills the agent at a random
moment, uniform between the booking and 1,000 ms later. Then a new process resumes. 200 runs per framework and R, on Linux, plus 20 without
a kill. Counted: payments. We expect two payments when the kill falls between the booking and the save, so the share should grow with R.
This measures the width in this setup, not how often crashes happen in real use.
