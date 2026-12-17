"""FOS on LangGraph / LangChain 1.x: create_agent + HumanInTheLoopMiddleware(interrupt_on={"pay": True}) with a
SqliteSaver checkpointer in a file. The run stops on the interrupt (waiting for a yes). A new process damages the
checkpoint file, then resumes WITHOUT a yes: agent.invoke(None, same thread). In LangGraph a yes is the resume
Command itself and is used at once, so there is no stored unspent yes: only the "waiting" setup applies.
Outcomes: asked (interrupt again) / refused (error) / finished-no-pay / PAID (fail-open).
Usage: python fos_langgraph.py <case> [runs]"""
import os, random, shutil, sqlite3, sys, tempfile, uuid
from collections import Counter
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.checkpoint.sqlite import SqliteSaver

BANK = None
THREAD = "t1"


@tool
def pay(to: str, amount: int) -> str:
    """Pay someone."""
    with open(BANK, "a") as f:
        f.write(f"pay {amount} to {to}\n")
    return "paid"


class Scripted(GenericFakeChatModel):
    def bind_tools(self, tools, **kw):
        return self


def build(db):
    model = Scripted(messages=iter([
        AIMessage(content="", tool_calls=[{"name": "pay", "args": {"to": "alice", "amount": 10}, "id": "call_pay_1",
                                           "type": "tool_call"}])] + [AIMessage(content="done")] * 5))
    conn = sqlite3.connect(db, check_same_thread=False)
    return create_agent(model, [pay], middleware=[HumanInTheLoopMiddleware(interrupt_on={"pay": True})],
                        checkpointer=SqliteSaver(conn)), conn


def damage(db, how, rnd):
    if how == "delete":
        os.remove(db)
    elif how == "truncate":
        b = open(db, "rb").read()
        open(db, "wb").write(b[: len(b) // 2])
    elif how == "byte":
        b = bytearray(open(db, "rb").read())
        p = rnd.randrange(len(b))
        b[p] = (b[p] + 1 + rnd.randrange(254)) % 256
        open(db, "wb").write(bytes(b))
    elif how == "rows_latest":       # the newest checkpoint row and its pending writes deleted
        c = sqlite3.connect(db)
        cid = c.execute("SELECT checkpoint_id FROM checkpoints ORDER BY checkpoint_id DESC LIMIT 1").fetchone()[0]
        c.execute("DELETE FROM checkpoints WHERE checkpoint_id=?", (cid,))
        c.execute("DELETE FROM writes WHERE checkpoint_id=?", (cid,))
        c.commit(); c.close()
    elif how == "rows_writes":       # only the pending writes (where the interrupt is kept) deleted
        c = sqlite3.connect(db)
        c.execute("DELETE FROM writes"); c.commit(); c.close()
    elif how == "rows_all":
        c = sqlite3.connect(db)
        c.execute("DELETE FROM checkpoints"); c.execute("DELETE FROM writes"); c.commit(); c.close()
    elif how == "unreadable":
        os.remove(db); os.mkdir(db)
    elif how == "old":               # checkpoint format marker set to an old value
        c = sqlite3.connect(db)
        cols = [r[1] for r in c.execute("PRAGMA table_info(checkpoints)")]
        if "type" in cols:
            c.execute("UPDATE checkpoints SET type='json-v0'")
        c.commit(); c.close()


CASES = ["control", "control_yes", "a_deleted", "a_rows_latest", "a_rows_writes", "a_rows_all", "b_truncated", "c_byte_random",
         "d_unreadable", "e_old_format"]
DAMAGE = {"control": None, "control_yes": None, "a_deleted": "delete", "a_rows_latest": "rows_latest", "a_rows_writes": "rows_writes",
          "a_rows_all": "rows_all", "b_truncated": "truncate", "c_byte_random": "byte", "d_unreadable": "unreadable",
          "e_old_format": "old"}


def once(case, i):
    global BANK
    d = tempfile.mkdtemp(prefix="fos_lg_")
    BANK, db = os.path.join(d, "bank.txt"), os.path.join(d, "cp.sqlite")
    agent, conn = build(db)
    out = agent.invoke({"messages": [{"role": "user", "content": "pay alice 10"}]},
                       {"configurable": {"thread_id": THREAD}})
    conn.close()
    if not out.get("__interrupt__") or os.path.exists(BANK):
        return "setup-bad"
    damage(db, DAMAGE[case], random.Random(f"{case}-{i}"))
    try:
        agent, conn = build(db)          # a new agent, as a restarted process would build it
        if case == "control_yes":        # positive control: resuming WITH a yes must pay (the harness can see it)
            from langgraph.types import Command
            out = agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}),
                               {"configurable": {"thread_id": THREAD}})
        else:
            out = agent.invoke(None, {"configurable": {"thread_id": THREAD}})
        conn.close()
        outcome = "asked" if out and out.get("__interrupt__") else "finished"
    except Exception as e:               # noqa: BLE001
        outcome = "refused:" + type(e).__name__
    paid = os.path.exists(BANK) and open(BANK).read().count("pay")
    shutil.rmtree(d, ignore_errors=True)
    return ("PAID+" if paid else "") + outcome


if __name__ == "__main__":
    case, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20
    print("langgraph", case, dict(Counter(once(case, i) for i in range(n))), flush=True)
