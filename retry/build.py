"""Builds /retry/ on the site from services.py and today's checked.json. Refuses to build when a row is not proven."""
import html, json, re, sys
from pathlib import Path
from services import ROWS
SITE, BASE = Path(sys.argv[1]), "https://salahmakboul.github.io/call4agents/"
ck = json.load(open("checked.json")); DAY = ck["checked"]
bad = [r["slug"] for r in ROWS if ck["rows"].get(r["slug"]) != "ok"]
if bad: sys.exit(f"not proven today: {bad}")
SHOW = {"linear": "https://github.com/linear/linear/blob/master/packages/sdk/src/schema.graphql"}
E = html.escape
LABEL = {"key": "Yes, with a key", "partly": "For some requests", "own_id": "With an ID you choose", "unclear": "Unclear",
         "none": "Nothing found", "no": "No key"}
ORDER = ["key", "partly", "own_id", "unclear", "none", "no"]
shell = (SITE / "guides/idempotency-keys-for-ai-agents/index.html").read_text(encoding="utf-8")
HEADER = re.search(r"<header class=.*?</header>", shell, re.S).group(0).replace('/guides/">Guides</a></li>', f'/guides/">Guides</a></li><li><a href="{BASE}retry/">Can I retry?</a></li>', 1)
FOOTER = re.search(r"<footer class=.*?</footer>", shell, re.S).group(0)

def page(path, title, desc, crumbs, body, ld, script=""):
    url = BASE + path
    out = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="index, follow">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Call4Agents">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
<link rel="icon" href="{BASE}favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{BASE}assets/site.css">
<style>
.st{{white-space:nowrap;font-weight:600}}
.st-key,.st-partly,.st-own_id{{color:var(--c4a-ledger)}}
.st-unclear,.st-none,.st-no{{color:var(--c4a-amber)}}
.wide{{max-width:1080px}}
dl.facts{{display:grid;grid-template-columns:minmax(8rem,12rem) 1fr;gap:.5rem 1rem;border-block:1px solid var(--c4a-rule);padding-block:1rem}}
dl.facts dt{{color:var(--c4a-amber)}}dl.facts dd{{margin:0}}
@media (max-width:480px){{dl.facts{{grid-template-columns:1fr;gap:.15rem}}dl.facts dd{{margin-bottom:.6rem}}}}
</style>
<script type="application/ld+json">{json.dumps(ld)}</script>
</head>
<body>
{HEADER}
<main class="container{' wide' if path == 'retry/' else ''}">
<nav aria-label="breadcrumb" class="crumbs"><ul><li><a href="{BASE}">Home</a></li>{crumbs}</ul></nav>
<article class="doc">{body}</article>
</main>
{FOOTER}
{script}</body>
</html>
"""
    f = SITE / path / "index.html"; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(out, encoding="utf-8", newline="\n")

def answer(r):
    n, a = r["name"], r["action"]
    return {"key": f"Yes. The {n} documentation describes a key for {a}. Send the same key again, and the action is not done a second time while the key is kept.",
     "partly": f"Sometimes. The {n} documentation describes this for {a}.",
     "own_id": f"There is no separate retry key on the page we read, but your app can choose a value that identifies the record.",
     "unclear": "We don't know yet.",
     "none": f"We found nothing about it. On {DAY} the official page about {a} did not mention a key for retries. That does not prove that there is none.",
     "no": f"Not with a key. {n} says that it has no such feature."}[r["status"]]

def todo(r):
    if r["status"] in ("key", "partly", "own_id"):
        kept = r["kept"]
        late = (f"<li>Watch the time. The key is kept: {E(kept)}. After that, a repeat can be a new action, so look first or ask a person.</li>"
                if kept and "not stated" not in kept and "no time limit" not in kept else
                "<li>The page does not say how long the value is remembered. After a long pause, look first or ask a person.</li>")
        return ("<ol><li>Make the value once, before the first try, and save it. If a new value is made for each try, it protects nothing.</li>"
                "<li>After a timeout or a crash, send the same request with the same value.</li>" + late + "</ol>")
    return ("<ol><li>Before the call, save that you are about to do it.</li>"
            "<li>After a timeout or a crash, don't send it again at once. First look in the service: is the message, task or payment already there?</li>"
            "<li>If you can't look, ask a person. A wrong guess means a second action or none at all.</li></ol>")

for r in ROWS:
    r["page"] = SHOW.get(r["slug"], r["url"])
    title = f"{r['name']} API: is it safe to retry {r['action']}?"
    desc = f"{LABEL[r['status']]}. " + (f"{r['how']}; kept: {r['kept']}. " if r["how"] else "") + f"Checked against the official documentation on {DAY}."
    facts = f"<dt>Action</dt><dd>{E(r['action'])}</dd><dt>Answer</dt><dd><span class=\"st st-{r['status']}\">{LABEL[r['status']]}</span></dd>"
    if r["how"]: facts += f"<dt>How</dt><dd>{E(r['how'])}</dd><dt>Kept for</dt><dd>{E(r['kept'])}</dd>"
    facts += f"<dt>Source</dt><dd><a href=\"{E(r['page'])}\">Official {E(r['name'])} page</a></dd><dt>Checked</dt><dd>{DAY}, by reading the page. We have not tested it with a real account.</dd>"
    note = f"<h2>Good to know</h2><p>{E(r['note'])}</p>" if r["note"] else ""
    body = (f"<h1>{E(title)}</h1><p class=\"lead\">{E(answer(r))}</p><dl class=\"facts\">{facts}</dl>{note}"
            f"<h2>What to do in your code</h2>{todo(r)}"
            f"<p>Is this page wrong or old? <a href=\"https://github.com/salahmakboul/call4agents/issues/new?title={E(r['slug'])}%20retry%20page\">Tell us</a>, with a link to the official page. See <a href=\"{BASE}retry/\">all {len(ROWS)} services</a>.</p>")
    page(f"retry/{r['slug']}/", title, desc, f"<li><a href=\"{BASE}retry/\">Can I retry?</a></li><li>{E(r['name'])}</li>", body,
         {"@context": "https://schema.org", "@type": "TechArticle", "headline": title, "description": desc, "dateModified": DAY, "inLanguage": "en",
          "author": {"@type": "Person", "name": "Salah Eddine Makboul"}, "url": f"{BASE}retry/{r['slug']}/"})

rows = sorted(ROWS, key=lambda r: (ORDER.index(r["status"]), r["name"].lower()))
n = {s: sum(r["status"] == s for r in ROWS) for s in ORDER}
tr = "".join(f"<tr><td><a href=\"{BASE}retry/{r['slug']}/\">{E(r['name'])}</a></td><td>{E(r['action'])}</td><td><span class=\"st st-{r['status']}\">{LABEL[r['status']]}</span></td><td>{E(r['how']) or '-'}</td><td>{E(r['kept']) or '-'}</td></tr>" for r in rows)
desc = f"Your request timed out. Can you send it again without paying, emailing or posting twice? {len(ROWS)} APIs, each checked against its official documentation."
body = (f"<h1>Can I retry?</h1><p class=\"lead\">Your request timed out. Did it work? If you send it again, will the customer pay twice? Find your service.</p><p>Every row comes from the official documentation, read on {DAY}. We have not tested the services themselves yet.</p>"
 f"<label for=\"q\">Search a service or an action</label><input type=\"search\" id=\"q\" placeholder=\"stripe, email, calendar\" autocomplete=\"off\">"
 f"<p id=\"count\" aria-live=\"polite\">{len(ROWS)} rows</p>"
 f"<div class=\"table-wrap\"><table><thead><tr><th scope=\"col\">Service</th><th scope=\"col\">Action</th><th scope=\"col\">Safe to repeat?</th><th scope=\"col\">How</th><th scope=\"col\">Kept for</th></tr></thead><tbody id=\"rows\">{tr}</tbody></table></div>"
 f"<h2>What the answers mean</h2><ul><li><strong>{LABEL['key']}</strong> ({n['key']}): the official page describes a value that you send with the request. The same value again does not do the action twice.</li>"
 f"<li><strong>{LABEL['partly']}</strong> ({n['partly']}): only for the requests or settings that the page names.</li>"
 f"<li><strong>{LABEL['own_id']}</strong> ({n['own_id']}): your app can choose a value that identifies the record.</li>"
 f"<li><strong>{LABEL['unclear']}</strong> ({n['unclear']}): the official pages do not give one clear answer.</li>"
 f"<li><strong>{LABEL['none']}</strong> ({n['none']}): the official page we read does not mention it. It may exist on a page we did not read.</li>"
 f"<li><strong>{LABEL['no']}</strong> ({n['no']}): the service itself says that it has no such key.</li></ul>"
 f"<h2>Check your own code</h2><pre><code>pip install call4agents\ncall4agents canretry .</code></pre><p>This finds calls to these services in Python code and says which ones pass no key. It reads your files, runs nothing and sends nothing. It is experimental, and it misses calls through other libraries, MCP servers or addresses built at runtime.</p>"
 f"<h2>How we checked</h2><p>On {DAY} a script opened every official page and looked for the exact sentence behind each row. It cannot tell if the service really behaves that way: we have not tested these with real accounts yet. The <a href=\"{BASE}retry/services.json\">data is one JSON file</a>, free to use under Apache-2.0.</p>"
 f"<h2>Who makes this</h2><p>I maintain <a href=\"{BASE}\">Call4Agents</a>, a Python library that stops AI agents from doing an action twice after a crash. You don't need it to use this list. A service is missing or a row is wrong? <a href=\"https://github.com/salahmakboul/call4agents/issues/new?title=Can%20I%20retry\">Open an issue</a> with a link to the official page.</p>")
script = """<script>
const q=document.getElementById('q'),rows=[...document.querySelectorAll('#rows tr')],c=document.getElementById('count');
q.addEventListener('input',()=>{const w=q.value.toLowerCase().split(/\\s+/).filter(Boolean);let k=0;
for(const r of rows){const t=r.textContent.toLowerCase();r.hidden=!w.every(x=>t.includes(x));k+=!r.hidden}
c.textContent=k?k+' rows':'No row matches. Open an issue and we will read its documentation.'});
</script>
"""
page("retry/", f"Can I retry? {len(ROWS)} APIs and their idempotency keys", desc, "<li>Can I retry?</li>", body,
     {"@context": "https://schema.org", "@type": "Dataset", "name": "Can I retry?", "description": desc, "url": BASE + "retry/", "dateModified": DAY,
      "license": "https://www.apache.org/licenses/LICENSE-2.0", "creator": {"@type": "Person", "name": "Salah Eddine Makboul"},
      "distribution": {"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": BASE + "retry/services.json"}}, script)
data = {"checked": DAY, "how": "official page read by a script; not tested with real accounts", "license": "Apache-2.0", "answers": LABEL,
        "services": [{"slug": r["slug"], "service": r["name"], "action": r["action"], "answer": r["status"], "how": r["how"], "kept": r["kept"], "note": r["note"], "source": r["page"]} for r in rows]}
(SITE / "retry/services.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
sm = SITE / "sitemap.xml"; t = re.sub(rf"<url><loc>{re.escape(BASE)}retry/.*?</url>", "", sm.read_text(encoding="utf-8"))
sm.write_text(t.replace("</urlset>", "".join(f"<url><loc>{BASE}{p}</loc><lastmod>{DAY}</lastmod></url>" for p in ["retry/"] + [f"retry/{r['slug']}/" for r in rows]) + "</urlset>"), encoding="utf-8", newline="\n")
l = SITE / "llms.txt"; t = l.read_text(encoding="utf-8"); line = f"- [Can I retry?]({BASE}retry/): which of {len(ROWS)} APIs let you repeat a request safely, how, and for how long; data in {BASE}retry/services.json\n"
t = re.sub(r"- \[Can I retry\?\].*\n", "", t); l.write_text(t.replace("## Measured\n", "## Measured\n" + line, 1), encoding="utf-8", newline="\n")
print(len(ROWS), n)
