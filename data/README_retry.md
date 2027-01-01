---
license: apache-2.0
language: [en]
tags: [idempotency, api, retries, agents, payments]
size_categories: [n<1K]
configs:
- config_name: default
  data_files: services.csv
---
# Can I retry? 52 APIs and what happens when you send a request twice

A request timed out. Did it work? If your program or AI agent sends it again, will the customer pay twice, or get two emails?

One row per service and write action: is a repeat safe, how (the header or field), how long the service remembers the key, and the official page.

| Answer | Services |
|---|---|
| Yes, with a key | 20 |
| For some requests | 10 |
| With an ID you choose | 4 |
| Nothing found | 16 |
| No key (the service says so) | 1 |
| Unclear | 1 |

Keys do not live long: 30 minutes at Brevo and monday.com, 1 hour at Mollie and Nylas, 24 hours at many others. An agent that resumes the next day may not be covered.

**How it was made.** Every row was read from the official documentation on 1 January 2027, and a script checks that the sentence behind the row is still on the page.
**What it is not.** We did not test the services with real accounts. "Nothing found" means that the page we read does not mention a key. It does not prove that there is none.

Searchable version: https://salahmakboul.github.io/call4agents/retry/ . Corrections are welcome in the Community tab, with a link to the official page.
I maintain [Call4Agents](https://github.com/salahmakboul/call4agents), an open source library that stops agent actions from running twice. Its command `call4agents canretry` looks for calls to these services in Python code.
