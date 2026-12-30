# Lost reply, three more Python clients (29 Dec 2026)

**Question:** a tool call reaches the server, the write happens, then the reply is lost. Does the client send the call
again, so the write runs twice?

Same fake server and same faults as [lrr_2026-12-10](../lrr_2026-12-10): the reply comes after the client's timeout
(`timeout`), the connection closes (`drop`), or the server answers HTTP 500 (`500`). Only the first call is faulted.
`none` and `noop` are controls. No model is real and no key is needed.

**Setup:** GitHub's `windows-latest` and `ubuntu-latest` machines, Python 3.12, versions in `requirements.txt`, 20 runs
per cell on each system. Workflow: `.github/workflows/scoreboard-lrr.yml`, runs 52549236896 and
52550512146 (LlamaIndex with a retry policy). Raw lines: `results_*.txt`.

## Results (writes per run; Windows and Linux gave the same counts)

| Client | Setting | timeout | drop | 500 | Controls |
|---|---|---|---|---|---|
| langchain-mcp-adapters 0.3.2 (langchain 1.7.1) | default | 1 (raises) | 1 (raises) | 1 (raises) | 1 / 1 |
| same | `ToolRetryMiddleware(max_retries=3)` | **2** 20/20 | **2** 20/20 | **2** 20/20 | 1 / 1 |
| llama-index-tools-mcp 0.4.8 (llama-index-core 0.14.26) | default | 1 (raises) | 1 (raises) | 1 (raises) | 1 / 1 |
| same | workflow step with `retry_policy(stop=stop_after_attempt(4))` | **2** 20/20 | **2** 20/20 | **2** 20/20 | 1 / 1 |
| smolagents 1.26.2 (mcpadapt 0.1.20) | default | 1 (raises) | 1 (**no answer**) | 1 (**no answer**) | 1 / 1 |

- **By default none of the three sends the call again.** The app gets an error.
- **The retry settings are general ones.** They repeat any tool or step that raises, and do what their docs say. They
  can't know that the first write happened. The second write comes from the setting, not from a hidden resend.
  LlamaIndex's page on retrying steps says that a retry runs the whole step again and asks for safe-to-repeat side effects.
- **smolagents after `drop` and `500`:** the tool call did not return within 30 s (process start included), with a 3 s
  client timeout set. From reading the code [not proven by a patch]: when the connection fails, mcpadapt's background
  event loop ends, and the caller waits on `.result()` without a time limit. Someone who stops that process and starts
  it again does not know whether the write happened.
- mcpadapt uses `client_session_timeout_seconds` only if it is a float or a timedelta. A whole number, its own
  default `5` included, sets no timeout. That is why the test passes `3.0`.

## Limits

- In smolagents and LlamaIndex the tool is called directly, without an agent. In LangChain a scripted model calls it once.
- A real model may decide by itself to call the tool again after an error. That is not measured here.
- The 3 s timeout is ours, so that a run ends; the clients' own defaults are longer.

## Run it

```
pip install -r requirements.txt
python lrr_py.py langchain documented drop 20
```
