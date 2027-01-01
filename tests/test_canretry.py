# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""CR1-CR9: call4agents canretry. Run: python -m tests.test_canretry"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from call4agents._retry_data import SERVICES
from call4agents.canretry import ADDRESSES, CALLS, HINT, LABEL, find

FAILED = []


def check(name, ok, got=""):
    print(f"  {'ok   ' if ok else 'FAIL '} {name}" + ("" if ok else f"  -> {got}"))
    if not ok:
        FAILED.append(name)


def one(source):
    return [(f["slug"], f["key_seen"]) for f in find(source)]


POSITIVE = [
    ("CR1 stripe without a key", "import stripe\nstripe.Refund.create(charge='c')", [("stripe", False)]),
    ("CR1 stripe client style", "import stripe\nclient.v1.payment_intents.create(params=p)", [("stripe", False)]),
    ("CR2 stripe with a key", "import stripe\nstripe.Refund.create(charge='c', idempotency_key=k)", [("stripe", True)]),
    ("CR2 a key in a headers dictionary", "import requests\nh = {'Idempotency-Key': k}\nrequests.post('https://api.resend.com/emails', headers=h)", [("resend", True)]),
    ("CR2 other headers are not a key", "import requests\nh = {'Authorization': t}\nrequests.post('https://api.resend.com/emails', headers=h)", [("resend", False)]),
    ("CR3 an address in an f-string", "import requests\nrequests.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage', json=d)", [("telegram", False)]),
    ("CR3 an address kept in a name", "import httpx\nBASE = 'https://slack.com/api'\nclient.post(BASE + '/chat.postMessage')", [("slack", False)]),
    ("CR3 an address kept on self", "class A:\n def __init__(self): self.url = 'https://api.notion.com/v1'\n def f(self): requests.post(f'{self.url}/pages')", [("notion", False)]),
    ("CR3 request('POST', address)", "requests.request('POST', 'https://api.trello.com/1/cards')", [("trello", False)]),
    ("CR4 gmail through chained calls", "service.users().messages().send(userId='me', body=b).execute()", [("gmail", False)]),
    ("CR4 twilio", "from twilio.rest import Client\nClient(a, b).messages.create(to=t, body=b)", [("twilio-sms", False)]),
]
POSITIVE += [
    ("CR2 discord.py with a nonce", "import discord\nchannel.send(text, nonce=n)", [("discord", True)]),
    ("CR2 discord.py without a nonce", "import discord\nchannel.send(text)", [("discord", False)]),
]
POSITIVE += [
    ("CR10 Modern Treasury", "requests.post('https://app.moderntreasury.com/api/payment_orders', json=d)", [("modern-treasury", False)]),
    ("CR10 Lithic with a key", "requests.post('https://api.lithic.com/v1/cards', json=d, headers={'Idempotency-Key': k})", [("lithic", True)]),
    ("CR10 Loops", "requests.post('https://app.loops.so/api/v1/transactional', json=d)", [("loops", False)]),
    ("CR10 Knock", "requests.post(f'https://api.knock.app/v1/workflows/{w}/trigger', json=d)", [("knock", False)]),
    ("CR11 E2B", "from e2b import Sandbox\ns = Sandbox.create(timeout=60)", [("e2b", False)]),
    ("CR11 E2B with a key", "from e2b import Sandbox\ns = Sandbox.create(timeout=60, idempotency_key=k)", [("e2b", True)]),
    ("CR11 Nango", "requests.post(f'https://api.nango.dev/connections/{c}/tools/create-issue/calls', json=d)", [("nango", False)]),
    ("CR11 Nango with its key", "requests.post(f'https://api.nango.dev/connections/{c}/tools/create-issue/calls', json=d, headers={'Nango-Dedup-Key': k})", [("nango", True)]),
    ("CR11 Svix", "requests.post(f'https://api.eu.svix.com/api/v1/app/{a}/msg', json=d)", [("svix", False)]),
]
NEGATIVE = [
    ("CR11 another library's Sandbox is not E2B", "from modal import Sandbox   # moved from e2b\nSandbox.create(image=i)"),
    ("CR10 a Lithic action without key support is not reported as one", "requests.post('https://api.lithic.com/v1/disputes', json=d)"),
    ("CR5 a language model call is not Twilio", "import anthropic\nclient.messages.create(model=m, messages=x)"),
    ("CR5 a read is not an action", "import stripe\nstripe.Refund.list()\nstripe.Refund.retrieve('r')"),
    ("CR5 an HTTP GET", "import requests\nrequests.get('https://api.notion.com/v1/pages')"),
    ("CR5 request('GET', address)", "requests.request('GET', 'https://api.trello.com/1/cards')"),
    ("CR5 a Slack read by POST", "requests.post('https://slack.com/api/conversations.list')"),
    ("CR5 a Notion query by POST", "requests.post(f'https://api.notion.com/v1/databases/{d}/query')"),
    ("CR5 a PayPal login", "requests.post('https://api-m.paypal.com/v1/oauth2/token')"),
    ("CR5 an unknown address", "requests.post(url, json=d)"),
    ("CR5 an own table.create", "table.create(engine)"),
]


def main():
    for name, source, want in POSITIVE:
        check(name, one(source) == want, one(source))
    for name, source in NEGATIVE:
        check(name, one(source) == [], one(source))
    slugs = {s for s, _, _ in CALLS} | {s for s, _ in ADDRESSES}
    check("CR6 every rule names a service on the list", slugs <= set(SERVICES), slugs - set(SERVICES))
    words = "stripe square resend sendgrid twilio chat_postMessage messages events notion_client boto3 github gitlab telegram discord".split()
    lost = [p.pattern for _, m, p in CALLS if m and not HINT.search(m)] + [p.pattern for _, p in ADDRESSES if not HINT.search(p.pattern.replace("\\", ""))]
    check("CR6 the quick look skips no file that a rule could match", not lost and all(HINT.search(w) for w in words), lost)
    check("CR6 every answer has words", {v[2] for v in SERVICES.values()} <= set(LABEL))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retry"))
    from services import ROWS
    same = {r["slug"]: (r["name"], r["action"], r["status"], r["how"], r["kept"]) for r in ROWS}
    check("CR7 the packaged list is retry/services.py", same == SERVICES, set(same) ^ set(SERVICES))
    with tempfile.TemporaryDirectory() as d:
        run = lambda *a: subprocess.run([sys.executable, "-m", "call4agents", "canretry", *a], capture_output=True, text=True, encoding="utf-8")
        marker = Path(d, "ran.txt")
        Path(d, "a.py").write_text(f"import stripe\nopen({str(marker)!r}, 'w')\nstripe.Refund.create(charge='c')\n", encoding="utf-8")
        r = run(d)
        check("CR8 exit 1 and the place when a key is missing", r.returncode == 1 and "a.py:3" in r.stdout and "Idempotency-Key" in r.stdout, r)
        check("CR8 the limits are printed", "not a proof of safety" in r.stdout)
        check("CR8 the code that is read never runs", not marker.exists())
        check("CR8 --json", json.loads(run(d, "--json").stdout)["findings"][0]["slug"] == "stripe")
        Path(d, "a.py").write_text("import stripe\nstripe.Refund.create(charge='c', idempotency_key=k)\n", encoding="utf-8")
        check("CR9 exit 0 when every call has its key", run(d).returncode == 0)
        Path(d, "b.py").write_text("import stripe\ndef broken(:\n", encoding="utf-8")
        r = run(d)
        check("CR9 a file that cannot be read is named, not clean", r.returncode == 1 and "could not read" in r.stdout and "b.py" in r.stdout, r)
        Path(d, "b.py").unlink()
        Path(d, "pay_test.py").write_text("import stripe\nstripe.Refund.create(charge='c')\n", encoding="utf-8")
        check("CR9 a test file in a folder is left out", run(d).returncode == 0)
        check("CR9 a test file named directly is read", run(str(Path(d, "pay_test.py"))).returncode == 1)
        check("CR9 no path: exit 2", run().returncode == 2)
    print(f"{len(FAILED)} canretry check(s) failed" if FAILED else "all canretry checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
