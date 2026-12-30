# Can I retry?

A request timed out. Did it work? If you send it again, will the customer pay twice?

- **The list:** [48 services](https://salahmakboul.github.io/call4agents/retry/), each row with a link to the official page.
- **Your code:** `call4agents canretry .` finds calls to these services and says which ones pass no key (experimental).
  It reads Python source, runs nothing and sends nothing.

## What the list is, and what it is not

Every row comes from the official documentation. `python retry/check.py` opens each page again and looks for the exact
sentence behind the row; it fails when one is gone. We have not tested the services with real accounts, so a row says what
the documentation promises, not what the service does. "Nothing found" means that the page we read does not mention a key.
It does not prove that there is none: for Zendesk, the answer was on another page than the one about tickets.

To correct or add a row, change `retry/services.py` and give the official page.

## Your client library may already retry

Some HTTP clients send a request again on their own, and your code sees one call. Tharun2075 found this in
[Adyen/adyen-java-api-library#2150](https://github.com/Adyen/adyen-java-api-library/issues/2150): Apache HttpClient 5 repeats
once after a 503 or 429, for any method. We measured it with version 43.3.0 and a local server that stores the payment and
then answers 503 (10 runs each):

| | Requests | Payments |
|---|---:|---:|
| no key | 2 | 2 |
| `new RequestOptions().idempotencyKey(key)` | 2, with the same key | 1 |

So pass a key even if your own code never retries. The key handling was our local server's, not the live API.

## The command on ten open-source agent projects

Measured on 30 December 2026 on the newest public source of ten projects, chosen before we saw a result. This checks the
command. It does not judge the projects: many of these calls are chat replies, where a second message is a small problem.

| | |
|---|---:|
| Python files read (test files left out) | 16,762 |
| Calls found | 78 |
| ... at a service whose documentation describes a key | 29 |
| ... of those, calls that pass one | 0 |
| Projects with no call found | 2 |
| Slowest project | 11 seconds |

**Right or wrong?** We read the source line of all 78, and the code around 8 of them. Each one sends or creates something at
the service named. This review was done by the authors of the command, so it is not independent.

**What it misses.** Calls that go through a project's own wrapper, where the address is put together somewhere else. A text
search showed such wrappers in at least four of the ten projects (Slack, Telegram, Linear, Airtable, ClickUp and Resend among
them). One of them does pass a key. So 78 is the number that the command can see, not the number that exists.
