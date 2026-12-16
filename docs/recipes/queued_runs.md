# Recipe: a tool starts a paid job, then waits for it

Some tools start a job on a service (an agent run, a render, a batch export) and then wait for the result. If the
wait times out, is cancelled, or its reply is lost, the agent calls the tool again, and the service starts a
second paid job. The job already existed; only its result was missing.

Record the job **when it is created, not when its result arrives**. We learned this from ntindle's work on
Significant-Gravitas/AutoGPT PR #18018 (an idempotency key for the MCP `run_agent` tool): the fix there records the
run right after it is queued, so an error or a cancel during the wait no longer frees the key.

## See it, offline

`python -m call4agents.examples.queued_runs` (in a checkout with `pip install -e .`; the file ships with the next
release, not with 0.8.0) runs a fake job service. The first wait loses its reply, so the agent calls the tool again
in the same request:

```text
unguarded  : jobs started = 2, second attempt -> job_2
one effect : jobs started = 1, second attempt -> in doubt: a person must check
split      : jobs started = 1, second attempt -> job_1
```

- **unguarded**: the repeat starts a second paid job.
- **one effect** (start and wait inside one `c4a.effect`): the job is not started again, but the effect raised
  before it finished, so the kit cannot tell whether the job ran. The repeat raises `EffectInDoubt` and a person
  has to check.
- **split**: only the start is an effect. It is recorded as soon as the service returns the job id. The repeat gets
  `job_1` back from the record, and waiting again is a plain read.

The fix is these lines:

```python
start = c4a.effect(name="start_job")(service.start_job)   # recorded as soon as the job exists

def run_agent(agent: str, prompt: str) -> dict:
    with c4a.run(f"request-{request_id}"):                 # the same id on every attempt of this request
        job_id = start(agent, prompt)
    return service.wait(job_id)                            # waiting is a read: safe to repeat
```

`python -m tests.test_queued_runs` checks all three numbers in CI.

## What this does not cover

- **A crash between "the service queued the job" and "the job id was recorded"** is still possible. If the service
  accepts an idempotency key, pass `c4a.idempotency_key()` to it and use `idempotent_for=`; if it can be asked
  "did you start this?", use `reconcile=`. See [RECIPES.md](../RECIPES.md).
- **The run id must be the same on every attempt.** A client that makes up a new id per attempt looks like two
  requests. See [IDEMPOTENCY.md](../IDEMPOTENCY.md).
- **Only a fake service was run.** The AutoGPT numbers (2 paid runs before their fix, 1 after) were measured on
  their code with Redis and the database stubbed, in the PR thread, not by this script.
