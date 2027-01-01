# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""call4agents canretry <path> - experimental. Finds calls to known services and says if a repeat is safe.

It reads Python source with the standard library, runs nothing and sends nothing. For each call that pays, sends or
creates something at a service on the "Can I retry?" list, it prints what the official documentation says about sending
the same request again, and whether this call already passes the key. LIMITS is printed with every report.
"""
import ast
import json
import re
import sys
import warnings
from pathlib import Path

from ._retry_data import CHECKED, SERVICES
from .scan import _dotted, python_files

PAGE = "https://salahmakboul.github.io/call4agents/retry/"
LIMITS = ("It reads Python only and leaves out test files. It knows the services on the list, and misses calls through other libraries, MCP servers, "
          "command lines, or addresses built at runtime. A clean result is not a proof of safety.")

# (service, module the file must import or None, pattern on the end of the dotted call name)
CALLS = [(s, m, re.compile(p)) for s, m, p in [
    ("stripe", "stripe", r"(?:^|\.)(?:PaymentIntent|Refund|Charge|Transfer|Payout|Invoice|InvoiceItem|Subscription|Customer|PaymentLink|"
                         r"payment_intents|refunds|charges|transfers|payouts|invoices|invoice_items|subscriptions|customers|payment_links|"
                         r"checkout\.Session|checkout\.sessions)\.(?:create|create_async)$"),
    ("square", "square", r"\.payments\.(?:create|create_payment)$"),
    ("resend", "resend", r"(?:^|\.)Emails\.send(?:_async)?$"),
    ("sendgrid", "sendgrid", r"(?:^|\.)(?:client\.mail\.send\.post|(?:sg|sendgrid|sendgrid_client|SendGridAPIClient)\.send)$"),
    ("twilio-sms", "twilio", r"\.messages\.(?:create|create_async)$"),
    ("slack", None, r"\.chat_postMessage$"),
    ("gmail", None, r"\.users\.messages\.send$"),
    ("google-calendar", None, r"\.events\.insert$"),
    ("notion", "notion_client", r"\.pages\.create$"),
    ("amazon-ses", "boto3", r"\.(?:send_email|send_raw_email)$"),
    ("amazon-ec2", "boto3", r"\.run_instances$"),
    ("github-comments", "github", r"\.(?:create_comment|create_issue_comment)$"),
    ("gitlab-issues", "gitlab", r"\.issues\.create$"),
    ("telegram", "telegram", r"(?:^|\.)(?:bot|_bot)\.send_message$"),
    ("discord", "discord", r"(?:^|\.)(?:channel|ctx|thread)\.send$"),
    ("airtable", "pyairtable", r"(?:^|\.)table\.(?:create|batch_create)$"),
    ("postmark", "postmarker", r"\.emails\.send$"),
    ("trello", "trello", r"\.add_card$"),
    ("asana", "asana", r"\.(?:create_task|create_in_workspace)$"),
    ("e2b", "e2b", r"(?:^|\.)(?:Async)?Sandbox\.create$"), ("e2b", "e2b_code_interpreter", r"(?:^|\.)(?:Async)?Sandbox\.create$"),
]]
# (service, pattern on the web address of a POST or PUT request)
ADDRESSES = [(s, re.compile(p)) for s, p in [
    ("stripe", r"api\.stripe\.com/v1/(?!.*search)"), ("paypal", r"api-m(?:\.sandbox)?\.paypal\.com/(?!v1/oauth2)"),
    ("square", r"connect\.squareup(?:sandbox)?\.com/v2/payments"), ("mollie", r"api\.mollie\.com/v2/"),
    ("resend", r"api\.resend\.com/emails"), ("sendgrid", r"api\.sendgrid\.com/v3/mail/send"),
    ("brevo", r"api\.brevo\.com/v3/smtp/email"), ("mailgun", r"api(?:\.eu)?\.mailgun\.net/v3/.*messages"),
    ("postmark", r"api\.postmarkapp\.com/email"), ("telnyx", r"api\.telnyx\.com/v2/messages"),
    ("twilio-sms", r"api\.twilio\.com/.*Messages"), ("slack", r"slack\.com/api/chat\.postMessage"),
    ("telegram", r"api\.telegram\.org/.*/send[A-Z]"), ("line", r"api\.line\.me/v2/bot/message/(?:push|multicast|broadcast|narrowcast)"),
    ("discord", r"discord(?:app)?\.com/api/.*messages$"), ("notion", r"api\.notion\.com/v1/pages$"),
    ("gmail", r"gmail\.googleapis\.com/.*messages/send"), ("google-calendar", r"googleapis\.com/calendar/v3/.*events$"),
    ("outlook-mail", r"graph\.microsoft\.com/.*sendMail$"), ("outlook-calendar", r"graph\.microsoft\.com/.*events$"),
    ("microsoft-teams", r"graph\.microsoft\.com/.*(?:chats|channels)/.*messages$"),
    ("github-comments", r"api\.github\.com/repos/.*issues/.*comments$"), ("gitlab-issues", r"gitlab\.com/api/v4/projects/.*issues$"),
    ("zendesk", r"zendesk\.com/api/v2/tickets(?:\.json)?$"), ("trello", r"api\.trello\.com/1/cards$"),
    ("asana", r"app\.asana\.com/api/1\.0/tasks$"), ("clickup", r"api\.clickup\.com/api/v2/list/.*task$"),
    ("hubspot", r"api\.hubapi\.com/crm/v3/objects/contacts$"), ("onesignal", r"onesignal\.com/(?:api/v1/)?notifications"),
    ("monday", r"api\.monday\.com/v2"), ("nylas", r"api\.(?:us|eu)\.nylas\.com/v3/.*send$"), ("agentmail", r"api\.agentmail\.to/.*send$"),
    ("modern-treasury", r"app\.moderntreasury\.com/api/(?:payment_orders|counterparties|expected_payments|ledger_transactions)$"),
    ("lithic", r"(?:api|sandbox)\.lithic\.com/v1/(?:cards|financial_accounts)$"), ("loops", r"app\.loops\.so/api/v1/transactional$"),
    ("knock", r"api\.knock\.app/v1/workflows/.*trigger$"),
    ("nango", r"api\.nango\.dev/connections/.*/tools/.*/calls$"), ("svix", r"api(?:\.[a-z]{2})?\.svix\.com/api/v1/app/.*msg$"),
    ("e2b", r"api\.e2b\.app/(?:v\d+/)?sandboxes$"),
]]
TEST_FILE = re.compile(r"^(?:test_.*|.*_test|conftest)\.py$")
KEY = re.compile(r"idempoten|request-id|retry-key|dedup.?key|enforce_nonce|client_?token|transactionid", re.I)
# A file without one of these words cannot hold a call from the two tables above, so it is not parsed.
HINT = re.compile(r"stripe|square|resend|sendgrid|twilio|slack|chat_postMessage|messages|events|notion|boto3|github|gitlab|telegram|"
                  r"discord|airtable|postmark|trello|asana|paypal|mollie|brevo|telnyx|api\.line\.me|graph\.microsoft|zendesk|"
                  r"clickup|hubapi|onesignal|monday\.com|nylas|agentmail|moderntreasury|lithic|loops\.so|knock\.app|e2b|nango|svix")
LABEL = {"key": "yes, with a key", "partly": "for some requests, with a key", "own_id": "only with an ID that your app chooses",
         "unclear": "unclear", "none": "nothing found in the documentation", "no": "no, the service has no key"}


def _imports(nodes) -> set:
    out = set()
    for n in nodes:
        if isinstance(n, ast.Import):
            out.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            out.add(n.module.split(".")[0])
    return out


def _constants(nodes) -> dict:
    """NAME = "text" anywhere in the file, for addresses kept in a name. A name with two values is left out."""
    seen = {}
    for n in nodes:
        if isinstance(n, ast.Assign) and len(n.targets) == 1:
            t = n.targets[0]
            name = t.id if isinstance(t, ast.Name) else t.attr if isinstance(t, ast.Attribute) else None
            if name:
                seen.setdefault(name, []).append(n.value)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def _address(node, names, depth=0) -> str:
    """The text of an address. A part that is only known at runtime becomes {}."""
    if depth > 4:
        return "{}"
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else "{}"
    if isinstance(node, ast.JoinedStr):
        return "".join(_address(v.value if isinstance(v, ast.FormattedValue) else v, names, depth + 1) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _address(node.left, names, depth + 1) + _address(node.right, names, depth + 1)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return re.sub(r"\{[^}]*\}", "{}", _address(node.func.value, names, depth + 1))
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
    return _address(names[name], names, depth + 1) if name in names else "{}"


def _http_address(call, names) -> str:
    """The address of an HTTP write, or an empty text."""
    last = _dotted(call.func).rsplit(".", 1)[-1]
    if last in ("post", "put", "apost"):
        first = call.args[:1]
    elif last == "request":
        method = [k.value for k in call.keywords if k.arg == "method"] or call.args[:1]
        if not any(isinstance(m, ast.Constant) and str(m.value).upper() in ("POST", "PUT") for m in method):
            return ""
        first = call.args[:1] if any(k.arg == "method" for k in call.keywords) else call.args[1:2]
    else:
        return ""
    first = first or [k.value for k in call.keywords if k.arg == "url"]
    return _address(first[0], names).split("?")[0].rstrip("/") if first else ""


def _has_key(call, names, slug) -> bool:
    """A key is passed in the call itself, or in a dictionary or name that the call uses."""
    if slug == "discord" and any(k.arg == "nonce" for k in call.keywords):
        return True                               # discord.py adds enforce_nonce itself
    todo, seen = [call], 0
    while todo and seen < 400:
        node = todo.pop()
        seen += 1
        if isinstance(node, ast.keyword) and node.arg and KEY.search(node.arg):
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 60 and KEY.search(node.value):
            return True
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if KEY.search(name):
                return True
            if isinstance(node, ast.Name) and isinstance(names.get(name), (ast.Dict, ast.Call)):
                todo.append(names[name])
        todo.extend(ast.iter_child_nodes(node))
    return False


def find(source: str, filename: str = "<source>") -> list:
    """Raises SyntaxError, ValueError or RecursionError for a file that cannot be read."""
    if not HINT.search(source):
        return []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")           # warnings about the code we read are not ours to print
        nodes = list(ast.walk(ast.parse(source)))
    imports, names, out = _imports(nodes), _constants(nodes), []
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        dotted = _dotted(node.func)
        slug = next((s for s, module, p in CALLS if (module is None or module in imports) and p.search(dotted)), None)
        if slug is None:
            address = _http_address(node, names)
            slug = next((s for s, p in ADDRESSES if p.search(address)), None) if address else None
        if slug is None:
            continue
        service, action, answer, how, kept = SERVICES[slug]
        keyed = answer in ("key", "partly", "own_id", "unclear") and _has_key(node, names, slug)
        out.append({"file": filename, "line": node.lineno, "call": dotted, "service": service, "slug": slug, "answer": answer,
                    "how": how, "kept": kept, "key_seen": keyed, "page": f"{PAGE}{slug}/"})
    return sorted(out, key=lambda f: f["line"])


def canretry(path) -> dict:
    root = Path(path)
    files = [f for f in python_files(root) if f == root or not TEST_FILE.match(f.name)]
    findings, unreadable = [], []
    for f in files:
        try:
            source = f.read_text(encoding="utf-8", errors="replace")
            findings += find(source, str(f))
        except (OSError, SyntaxError, ValueError, RecursionError) as e:
            unreadable.append(f"{f}: {type(e).__name__}")   # named, never counted as clean
    return {"files": len(files), "checked": CHECKED, "findings": findings, "unreadable": unreadable}


def main(argv) -> int:
    paths = [a for a in argv if not a.startswith("--")]
    if not paths or not Path(paths[0]).exists():
        print("usage: call4agents canretry <file or folder> [--json]")
        return 2
    result = canretry(paths[0])
    open_calls = [f for f in result["findings"] if not f["key_seen"]]
    code = 1 if open_calls or result["unreadable"] else 0
    if "--json" in argv:
        print(json.dumps(result, indent=1))
        return code
    print(f"call4agents canretry (experimental): {result['files']} Python files, list of {CHECKED}, from official documentation")
    for u in result["unreadable"]:
        print(f"  could not read: {u}")
    for f in result["findings"]:
        print(f"\n  {f['file']}:{f['line']}  {f['call']}  ({f['service']})")
        print(f"    safe to repeat?  {LABEL[f['answer']]}")
        if f["key_seen"]:
            print(f"    this call:       a key is passed. Keep the same key after a crash. Kept for: {f['kept'] or 'not stated'}")
        elif f["how"]:
            print(f"    this call:       no key seen. Add: {f['how']} (kept for: {f['kept']})")
        else:
            print("    this call:       after a timeout, look in the service or ask a person before you send it again")
        print(f"    more:            {f['page']}")
    n = len(result["findings"])
    print(f"\n{n} call(s) found, {len(open_calls)} without a key." if n else "\nNo call to a service on the list was found.")
    print(LIMITS)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
