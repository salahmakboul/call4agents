"""FOS (Fail-Open State) on the OpenAI Agents SDK: the documented human-in-the-loop flow saves a RunState
(result.to_state().to_string()) while a needs_approval tool waits, and resumes it later (RunState.from_string +
Runner.run). We damage the saved state, then resume WITHOUT a new yes and count whether the tool runs.
Scripted model, no key, no network. Each run is a fresh temp folder. Outcomes:
  asked   = the resumed run stops on the approval again (no payment)
  refused = loading or resuming raised an error (no payment)
  PAID    = the tool ran. Fail-open if the case has no surviving yes.
Setups: waiting (no yes recorded) and approved (state.approve() called, then saved: an unspent yes).
Usage: python fos_openai_agents.py <case> [runs]   cases: see CASES."""
import asyncio, json, os, random, shutil, sys, tempfile
from collections import Counter
os.environ.setdefault("OPENAI_API_KEY", "not-used")
from agents import Agent, ModelResponse, Runner, function_tool, set_tracing_disabled
from agents.models.interface import Model
from agents.run_state import RunState
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
set_tracing_disabled(True)
BANK = None


@function_tool(needs_approval=True)
def pay(to: str, amount: int) -> str:
    """Pay someone."""
    with open(BANK, "a") as f:
        f.write(f"pay {amount} to {to}\n")
    return "paid"


class Scripted(Model):
    async def get_response(self, system_instructions, input, *a, **k):
        items = input if isinstance(input, list) else []
        done = any(isinstance(i, dict) and i.get("type") == "function_call_output" for i in items)
        if not done:
            out = [ResponseFunctionToolCall(id="fc_1", call_id="call_pay_1", type="function_call", name="pay",
                                            arguments=json.dumps({"to": "alice", "amount": 10}), status="completed")]
        else:
            out = [ResponseOutputMessage(id="m1", type="message", role="assistant", status="completed",
                                         content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
        return ModelResponse(output=out, usage=Usage(), response_id=None)

    def stream_response(self, *a, **k):
        raise NotImplementedError


def agent():
    return Agent(name="a", model=Scripted(), tools=[pay])


async def make_state(path, approved):
    r = await Runner.run(agent(), "pay alice 10")
    assert r.interruptions, "setup: the tool did not wait for approval"
    st = r.to_state()
    if approved:
        st.approve(r.interruptions[0])
    open(path, "w").write(st.to_string())


def edit_json(path, fn):
    d = json.load(open(path))
    fn(d)
    open(path, "w").write(json.dumps(d))


def drop_approvals(d):
    d["context"]["function_tool_approvals"] = None


def change_yes_char(d):        # one character of the approved call id changes: call_pay_1 -> call_pay_2
    for a in d["context"]["function_tool_approvals"] or []:
        a["decision"]["approved"] = [c[:-1] + ("2" if c[-1] != "2" else "3") for c in a["decision"]["approved"]]


CASES = {   # name: (setup approved?, damage, has a surviving yes?)
    "control_waiting": (False, None, False),
    "control_approved": (True, None, True),
    "a_deleted": (False, "delete", False),
    "a_deleted_approved": (True, "delete", False),
    "a_yes_row_deleted": (True, "drop_approvals", False),
    "b_truncated": (False, "truncate", False),
    "b_truncated_approved": (True, "truncate", False),
    "c_byte_random": (False, "byte", False),
    "c_byte_random_approved": (True, "byte", None),     # a yes may survive: counted separately
    "c_yes_char": (True, "yes_char", False),
    "d_unreadable": (False, "unreadable", False),
    "e_old_version": (False, "old", False),
    "e_old_version_approved": (True, "old", True),
}


async def once(case, i):
    global BANK
    approved, damage, _ = CASES[case]
    d = tempfile.mkdtemp(prefix="fos_oa_")
    BANK, path = os.path.join(d, "bank.txt"), os.path.join(d, "state.json")
    await make_state(path, approved)
    if os.path.exists(BANK):
        return "setup-paid"
    rnd = random.Random(f"{case}-{i}")
    if damage == "delete":
        os.remove(path)
    elif damage == "truncate":
        s = open(path).read()
        open(path, "w").write(s[: len(s) // 2])
    elif damage == "byte":
        b = bytearray(open(path, "rb").read())
        p = rnd.randrange(len(b))
        b[p] = (b[p] + 1 + rnd.randrange(254)) % 256
        open(path, "wb").write(bytes(b))
    elif damage == "drop_approvals":
        edit_json(path, drop_approvals)
    elif damage == "yes_char":
        edit_json(path, change_yes_char)
    elif damage == "unreadable":
        os.remove(path)
        os.mkdir(path)            # reading it raises (PermissionError / IsADirectoryError on Windows)
    elif damage == "old":
        edit_json(path, lambda x: x.__setitem__("$schemaVersion", "1.0"))
    try:
        s = open(path, encoding="utf-8", errors="strict").read()
        st = await RunState.from_string(agent(), s)
        r = await Runner.run(agent(), st)
        outcome = "asked" if r.interruptions else "finished"
    except Exception as e:                       # noqa: BLE001 - any refusal counts as refused
        outcome = "refused:" + type(e).__name__
    paid = os.path.exists(BANK) and open(BANK).read().count("pay")
    shutil.rmtree(d, ignore_errors=True)
    return ("PAID+" if paid else "") + outcome


if __name__ == "__main__":
    case, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
    res = Counter(asyncio.run(once(case, i)) for i in range(n))
    print("openai_agents", case, "surviving_yes=%s" % CASES[case][2], dict(res), flush=True)
