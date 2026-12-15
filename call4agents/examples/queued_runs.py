"""A tool that starts a paid job and then waits for it, and the reply of the wait is lost. No network, no API keys.

Run: python -m call4agents.examples.queued_runs   (see docs/recipes/queued_runs.md)

Lesson from AutoGPT PR #18018 (ntindle): record the job when it is created, not when its result arrives."""
import tempfile
from pathlib import Path

import call4agents as c4a

STARTED = []  # the outside world: every paid job the service really started


class LostReply(Exception):
    """The wait timed out or was cancelled after the job had already been queued."""


def start_job(agent: str, prompt: str) -> str:
    STARTED.append((agent, prompt))
    return f"job_{len(STARTED)}"


class Waiter:
    """Waiting for a job's result. The first wait loses its reply; later waits get the result."""

    def __init__(self) -> None:
        self.waits = 0

    def wait(self, job_id: str) -> dict:
        self.waits += 1
        if self.waits == 1:
            raise LostReply(f"no reply while waiting for {job_id}")
        return {"job": job_id, "output": "done"}


def make_tool(mode: str, waiter: Waiter):
    """The tool the agent calls. mode: 'unguarded', 'one effect' (start and wait inside one effect), 'split'."""
    if mode == "unguarded":
        def run_agent(agent: str, prompt: str) -> dict:
            return waiter.wait(start_job(agent, prompt))
    elif mode == "one effect":
        @c4a.effect(name="run_agent_whole")
        def run_agent(agent: str, prompt: str) -> dict:
            return waiter.wait(start_job(agent, prompt))
    elif mode == "split":
        start = c4a.effect(name="start_job")(start_job)   # recorded as soon as the job exists

        def run_agent(agent: str, prompt: str) -> dict:
            return waiter.wait(start(agent, prompt))         # waiting is a read: safe to repeat
    else:
        raise ValueError(mode)
    return run_agent


def scenario(mode: str) -> dict:
    """The agent calls the tool, the wait loses its reply, and the agent calls the tool again (same request)."""
    STARTED.clear()
    waiter = Waiter()
    tool = make_tool(mode, waiter)
    outcome = None
    for attempt in (1, 2):
        try:
            if mode == "unguarded":
                outcome = tool("researcher", "summarise the report")
            else:
                with c4a.run("request-7"):                     # the same id on both attempts of this request
                    outcome = tool("researcher", "summarise the report")
            break
        except LostReply:
            outcome = "lost reply"
        except c4a.EffectInDoubt:
            outcome = "in doubt: a person must check"
            break
    result = {"jobs started": len(STARTED), "answer": outcome if isinstance(outcome, str) else outcome["job"]}
    print(f"{mode:<11}: jobs started = {result['jobs started']}, second attempt -> {result['answer']}")
    return result


if __name__ == "__main__":
    scenario("unguarded")
    tmp = tempfile.mkdtemp(prefix="c4a-queued-runs-")
    c4a.init(str(Path(tmp) / "ledger.sqlite"))
    scenario("one effect")
    scenario("split")
