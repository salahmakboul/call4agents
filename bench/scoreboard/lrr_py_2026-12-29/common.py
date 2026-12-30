"""Shared helpers for the LRR harnesses: start one fresh fake server per run, count effects and wire calls.
Env knobs (all optional): LRR_TIMES=N fault only the first N tools/call (default 1; 0 = every call).
LRR_C4A=session|fixed  our own row, server side: the fake server guards its tool body with Call4Agents (record in a
fresh SQLite file per run; Call4Agents must be importable, e.g. PYTHONPATH=<checkout>) and gives every initialize a
new Mcp-Session-Id. session = run id "mcp:<Mcp-Session-Id>" (our MCP adapter's rule); fixed = one id for the client."""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "lost_reply_server.py")


class Fake:
    def __init__(self, fault, sleep=4.0, times=None):
        times = int(os.environ.get("LRR_TIMES", "1")) if times is None else times   # 0 = fault on every call
        self.times = times
        d = tempfile.mkdtemp(prefix="lrr_")
        self.bank, self.log = os.path.join(d, "bank.txt"), os.path.join(d, "log.jsonl")
        extra = []
        if os.environ.get("LRR_C4A"):
            extra = ["--session-per-init", "--c4a-db", os.path.join(d, "record.sqlite"),
                     "--c4a-key", os.environ["LRR_C4A"]]
        self.proc = subprocess.Popen([sys.executable, SERVER, "--bank", self.bank, "--log", self.log, "--fault", fault,
                                      "--sleep", str(sleep), "--fault-times", str(times)] + extra,
                                     stdout=subprocess.PIPE, text=True)
        line = self.proc.stdout.readline().split()
        assert line and line[0] == "PORT", line
        self.url = f"http://127.0.0.1:{line[1]}/mcp"

    def effects(self):
        return sum(1 for _ in open(self.bank, encoding="utf-8")) if os.path.exists(self.bank) else 0

    def wire_calls(self):
        if not os.path.exists(self.log):
            return 0
        return sum(1 for l in open(self.log, encoding="utf-8") if json.loads(l).get("method") == "tools/call")

    def sessions(self):
        if not os.path.exists(self.log):
            return 0
        return sum(1 for l in open(self.log, encoding="utf-8") if "new_session" in json.loads(l))

    def stop(self):
        self.proc.kill()
        self.proc.wait()


def record(path, line):
    if os.environ.get("LRR_TIMES", "1") != "1":
        line += f" LRR_TIMES={os.environ['LRR_TIMES']} (0 = fault on every call)"
    if os.environ.get("LRR_C4A"):
        line += f" SERVER-GUARDED-BY-CALL4AGENTS key={os.environ['LRR_C4A']}"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)
