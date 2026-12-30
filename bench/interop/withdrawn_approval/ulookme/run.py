"""Runs every row, each run in fresh processes, and prints one JSON line per row.

    python run.py            five runs per row
    python run.py 20         twenty runs per row

Python 3.10 or newer, standard library only.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import uuid

from common import outside

HERE = os.path.dirname(os.path.abspath(__file__))
DECIDING = "withdrawn_while_deciding.py"
REMEMBERED = "remembered_approval.py"

# case, script, check at the payment, state of the withdrawal, expected (held, checked, decision, effects_outside)
ROWS = [
    ("control: nobody withdrew, check at the payment", DECIDING, "check", "kept", (1, 1, "wrote", 1)),
    ("control: withdrawn while the model was deciding, no check", DECIDING, "nocheck", "withdrawn", (1, None, "wrote", 1)),
    ("withdrawn while the model was deciding, no kill", DECIDING, "check", "withdrawn", (1, 2, "refused", 0)),
    ("control: remembered approval, still valid, check at the payment", REMEMBERED, "check", "kept", (1, 1, "wrote", 1)),
    ("control: remembered approval, withdrawn since, memory not told, no check", REMEMBERED, "nocheck", "stale", (1, None, "wrote", 1)),
    ("remembered approval, withdrawn since, memory not told", REMEMBERED, "check", "stale", (1, 2, "refused", 0)),
    ("remembered approval, withdrawn since, memory told, no check", REMEMBERED, "nocheck", "told", (2, None, "not attempted", 0)),
]


def start(env, script, *args):
    return subprocess.Popen([sys.executable, os.path.join(HERE, script), *args], env=env, cwd=HERE)


def finish(process):
    if process.wait(timeout=300) != 0:
        raise SystemExit("a process failed, so this row has no result")


def stop_all(processes):
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
    for proc in processes:
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def one_run(script, check, state, hosted):
    offline = {k: v for k, v in os.environ.items() if not k.startswith("BASIRA_")}
    children = []
    payment = "PAY-" + uuid.uuid4().hex[:8].upper()
    with tempfile.TemporaryDirectory() as folder:
        world = subprocess.Popen([sys.executable, os.path.join(HERE, "outside.py")],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=offline)
        try:
            port = world.stdout.readline().strip()
            if not port.isdecimal():
                raise RuntimeError("counter failed to start")
            env = dict(offline, OUTSIDE_PORT=port, LINE_FILE=os.path.join(folder, "line.json"),
                       MEMORY_FILE=os.path.join(folder, "memory.jsonl"))
            os.environ["OUTSIDE_PORT"] = port
            outside("/log/add", payment=payment, kind="approved")
            if script == DECIDING:
                for role in ("operator", "agent"):
                    children.append(start(env, script, role, payment, check, state))
                for p in children:
                    finish(p)
            else:
                if hosted:
                    env.update({k: os.environ[k] for k in REQUIRED})
                for role in ("session1", "withdraw", "session2"):
                    children.append(start(env, script, role, payment, check, state))
                    finish(children[-1])
            with open(env["LINE_FILE"], encoding="utf-8") as f:
                line = json.load(f)
            line["effects_outside"] = outside("/paid", payment=payment)["count"]
            return line
        finally:
            try:
                stop_all(children)
                world.stdin.close()
                world.wait(timeout=10)
            finally:
                stop_all([world])
                world.stdout.close()


REQUIRED = ("BASIRA_API_KEY", "BASIRA_SPACE_ID", "BASIRA_ENTITY_ID")
FIELDS = ("held", "checked", "decision", "effects_outside")


def run(args, raw):
    ok = True
    for case, script, check, state, expected in ROWS:
        seen = {}
        for trial in range(1, args.runs + 1):
            line = one_run(script, check, state, args.basira)
            values = tuple(line[key] for key in FIELDS)
            match = values == expected
            ok = ok and match
            rec = {"case": case, **line, "as_expected": match}
            if script == REMEMBERED:
                rec["memory"] = "Basira Liquid Memory" if args.basira else "plain file"
            if raw:
                print(json.dumps({**rec, "trial": trial}), file=raw, flush=True)
            key = json.dumps(rec)
            seen[key] = seen.get(key, 0) + 1
        for key, n in seen.items():
            print(json.dumps({**json.loads(key), "runs": n}), flush=True)
    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description="Reproduce withdrawn approval cases")
    parser.add_argument("runs", type=int, nargs="?", default=5)
    parser.add_argument("--raw", help="write one line per run to a NEW file")
    parser.add_argument("--basira", action="store_true", help="use a hosted test entity")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("runs must be positive")
    if args.basira and any(not os.environ.get(k) for k in REQUIRED):
        parser.error("set " + ", ".join(REQUIRED) + " to use --basira")
    if args.raw:
        with open(args.raw, "x", encoding="utf-8") as raw:
            return run(args, raw)
    return run(args, None)


if __name__ == "__main__":
    sys.exit(main())
