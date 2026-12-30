"""The agent's memory. Default: a plain JSON-lines file, so anyone can run the cases offline.

To run the same cases with Basira Liquid Memory, use --basira and set BASIRA_API_KEY, BASIRA_SPACE_ID and BASIRA_ENTITY_ID.
Only the memory changes: the cases, the approval log and the counter stay the same.
Any other memory works too: write a class with `remember` and `recall`.
"""
import json
import os
import time
import urllib.request
import uuid


class FileMemory:
    name = "plain file"

    def __init__(self):
        self.path = os.environ["MEMORY_FILE"]

    def remember(self, payment, seq, text):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(text) + "\n")

    def recall(self, question):
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class BasiraMemory:
    name = "Basira Liquid Memory"
    url = "https://basira-api.sawm.io/api/v1/basira/spaces/"

    def __init__(self):
        self.entity = os.environ["BASIRA_ENTITY_ID"]

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.url + os.environ["BASIRA_SPACE_ID"] + path, method=method,
                                     data=json.dumps(body).encode() if body else None)
        req.add_header("Authorization", "Bearer " + os.environ["BASIRA_API_KEY"])
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "shared-approval-test")
        if body:
            req.add_header("Idempotency-Key", uuid.uuid4().hex)
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as r:
            return json.load(r)

    def remember(self, payment, seq, text):
        event = {"event_id": f"{payment}-{seq}", "kind": "message", "role": "user", "content": text}
        job = self.call("POST", "/events:batch", {"entity_id": self.entity, "events": [event]})["job_id"]
        deadline = time.monotonic() + 120
        while True:
            status = self.call("GET", "/jobs/" + job)["status"]
            if status == "completed":
                return
            if status in {"dead_letter", "failed"} or time.monotonic() > deadline:
                raise RuntimeError("the memory did not confirm the write: " + status)
            time.sleep(1)

    def recall(self, question):
        body = {"entity_id": self.entity, "query": question, "depth": "adaptive"}
        texts = []
        seen = set()
        for _ in range(100):
            page = self.call("POST", "/recall", body)
            texts += [e.get("excerpt") or "" for e in page["evidence"]]
            if not page.get("has_more"):
                return texts
            token = page["next_page_token"]
            if not token or token in seen:
                raise RuntimeError("invalid recall cursor")
            seen.add(token)
            body["page_token"] = token
        raise RuntimeError("recall exceeded the page limit")


def open_memory():
    return BasiraMemory() if os.environ.get("BASIRA_API_KEY") else FileMemory()
