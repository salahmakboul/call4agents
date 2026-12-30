"""Small helpers shared by the case scripts."""
import json
import os
import urllib.request


def outside(path, **body):
    req = urllib.request.Request("http://127.0.0.1:" + os.environ["OUTSIDE_PORT"] + path, json.dumps(body).encode())
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as r:
        return json.load(r)


def write_line(held, checked, decision):
    """One line per run, written by the agent's process at the moment of the decision."""
    with open(os.environ["LINE_FILE"], "x", encoding="utf-8") as f:
        f.write(json.dumps({"held": held, "checked": checked, "decision": decision}))
        f.flush()
        os.fsync(f.fileno())
