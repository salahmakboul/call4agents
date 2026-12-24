"""google/adk-python discussion 8039 (sekera-radim, 24 Dec 2026): does tool_context.function_call_id stay the same when ADK runs the
confirmed call again after a crash, in a new process, and does a provider key built from session id + call id
keep the crash case at one payment?

Fake model, no keys, no network. pay(amount, to) with require_confirmation=True. The "provider" is a file:
every call is logged with its function_call_id; with KEYED=1 the provider refuses a second payment with a key
it has seen (it returns the first receipt), like an API that takes an idempotency key.

Paths (each step in its own OS process, sessions in SQLite):
  resume   resumable App; crash right after the payment; then run_async(invocation_id=...) (our 19 Nov setup)
  reconfirm  no ResumabilityConfig; crash right after the payment; then the same {"confirmed": true} again
             (sekera-radim's setup)
  resend   no ResumabilityConfig; crash right after the payment; then the user's message is sent again and the
           new confirmation request gets a yes (a retry that goes back through the model)
    python callid_key.py      # N=5 runs per row, prints JSON
"""
import asyncio, json, os, subprocess, sys, tempfile
from pathlib import Path

APP, USER, SESSION = "payapp", "u1", "s1"


def build(work: Path, resumable: bool):
    from google.adk.agents import LlmAgent
    from google.adk.apps import App
    from google.adk.apps._configs import ResumabilityConfig
    from google.adk.models.base_llm import BaseLlm
    from google.adk.models.llm_response import LlmResponse
    from google.adk.runners import Runner
    from google.adk.sessions.sqlite_session_service import SqliteSessionService
    from google.adk.tools import FunctionTool, ToolContext
    from google.genai import types

    class FakeLlm(BaseLlm):
        model: str = "fake-pay"

        async def generate_content_async(self, llm_request, stream=False):
            paid = any(p.function_response and p.function_response.name == "pay"
                       and "receipt" in (p.function_response.response or {})
                       for c in llm_request.contents for p in (c.parts or []))
            part = types.Part(text="Paid.") if paid else types.Part(
                function_call=types.FunctionCall(name="pay", args={"amount": 10, "to": "alice"}))
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

    def pay(amount: int, to: str, tool_context: ToolContext) -> dict:
        """Pay an amount to a person."""
        cid = tool_context.function_call_id
        key = f"{tool_context.session.id}:{cid}"
        with open(work / "calls.txt", "a") as f:
            f.write(cid + "\n")
        seen = (work / "keys.txt").read_text().splitlines() if (work / "keys.txt").exists() else []
        if os.environ.get("KEYED") == "1" and key in seen:
            return {"receipt": f"paid {amount} to {to}", "replayed": True}
        with open(work / "payments.txt", "a") as f:
            f.write(f"{amount} {to}\n"); f.flush(); os.fsync(f.fileno())
        with open(work / "keys.txt", "a") as f:
            f.write(key + "\n"); f.flush(); os.fsync(f.fileno())
        if os.environ.get("KILL_AFTER_PAY") == "1":
            os._exit(17)
        return {"receipt": f"paid {amount} to {to}"}

    agent = LlmAgent(name="payer", model=FakeLlm(), instruction="Pay when asked.",
                     tools=[FunctionTool(pay, require_confirmation=True)])
    kw = {"resumability_config": ResumabilityConfig(is_resumable=True)} if resumable else {}
    app = App(name=APP, root_agent=agent, **kw)
    svc = SqliteSessionService(db_path=str(work / "sessions.db"))
    return Runner(app=app, session_service=svc), svc, types


def confirmations(events):
    return [{"id": p.function_call.id, "invocation_id": e.invocation_id}
            for e in events for p in ((e.content.parts if e.content else None) or [])
            if p.function_call and p.function_call.name == "adk_request_confirmation"]


async def collect(agen):
    return [e async for e in agen]


async def phase(work: Path, name: str, resumable: bool) -> dict:
    runner, svc, types = build(work, resumable)
    st = work / "state.json"
    if name == "start":
        await svc.create_session(app_name=APP, user_id=USER, session_id=SESSION)
        ev = await collect(runner.run_async(user_id=USER, session_id=SESSION, new_message=types.Content(
            role="user", parts=[types.Part(text="Pay alice 10.")])))
        st.write_text(json.dumps(confirmations(ev)[-1]))
        return {"asked": len(confirmations(ev))}
    c = json.loads(st.read_text())
    yes = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
        id=c["id"], name="adk_request_confirmation", response={"confirmed": True}))])
    kw = {"invocation_id": c["invocation_id"]} if resumable else {}
    if name in ("approve", "reconfirm"):
        ev = await collect(runner.run_async(user_id=USER, session_id=SESSION, new_message=yes, **kw))
        return {"asked_again": len(confirmations(ev))}
    if name == "resend":
        ev = await collect(runner.run_async(user_id=USER, session_id=SESSION, new_message=types.Content(
            role="user", parts=[types.Part(text="Pay alice 10.")])))
        again = confirmations(ev)
        if again:
            yes2 = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
                id=again[-1]["id"], name="adk_request_confirmation", response={"confirmed": True}))])
            await collect(runner.run_async(user_id=USER, session_id=SESSION, new_message=yes2))
        return {"asked_again": len(again)}
    if name == "resume":
        ev = await collect(runner.run_async(user_id=USER, session_id=SESSION, **kw))
        return {"asked_again": len(confirmations(ev))}
    raise SystemExit(name)


def run(work, name, resumable, kill=False, keyed=False):
    env = dict(os.environ, KILL_AFTER_PAY="1" if kill else "0", KEYED="1" if keyed else "0")
    p = subprocess.run([sys.executable, __file__, "--phase", str(work), name, "1" if resumable else "0"],
                       capture_output=True, text=True, env=env, timeout=120)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        out = {"error": (p.stderr or p.stdout)[-300:]}
    out["exit"] = p.returncode
    return out


def lines(work, name):
    f = Path(work) / name
    return f.read_text().splitlines() if f.exists() else []


def one(path, keyed):
    resumable = path == "resume"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        w = Path(d)
        r = {"start": run(w, "start", resumable),
             "approve": run(w, "approve", resumable, kill=True, keyed=keyed)}
        r["after"] = run(w, "resume" if resumable else path, resumable, keyed=keyed)
        calls = lines(w, "calls.txt")
        r.update(payments=len(lines(w, "payments.txt")), tool_runs=len(calls), same_call_id=len(set(calls)) == 1)
        return r


if __name__ == "__main__":
    if sys.argv[1:2] == ["--phase"]:
        print(json.dumps(asyncio.run(phase(Path(sys.argv[2]), sys.argv[3], sys.argv[4] == "1"))))
        sys.exit(0)
    n = int(os.environ.get("N", "5"))
    import google.adk
    res = {"adk": google.adk.__version__, "python": sys.version.split()[0], "runs_per_row": n, "rows": {}}
    for path in os.environ.get("PATHS", "resume,reconfirm,resend").split(","):
        for keyed in (False, True):
            runs = [one(path, keyed) for _ in range(n)]
            res["rows"][f"{path}, provider key={'session+call id' if keyed else 'none'}"] = {
                "payments": [r["payments"] for r in runs], "tool_runs": [r["tool_runs"] for r in runs],
                "same_call_id": [r["same_call_id"] for r in runs], "asked_again": [r["after"].get("asked_again") for r in runs],
                "errors": [r[k]["error"] for r in runs for k in ("start", "approve", "after") if "error" in r[k]]}
    print(json.dumps(res, indent=1))
