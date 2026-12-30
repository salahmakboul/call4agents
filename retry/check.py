"""Opens every official page and checks our row against it. Exit 1 if one row is not proven today. Reads only."""
import concurrent.futures as F, datetime, html, json, re, sys, urllib.request
from services import ROWS
TALK = re.compile(r"idempot|enforce_nonce|client_msg_id|dedup(?!lication-of-records)|client token|request-id header", re.I)
OK_HITS = {"slack": r"client_msg_id", "notion": r"idempot", "hubspot": r"dedup"}     # looked at by hand, explained in the note
def page(url):
    r = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (docs reader)", "Accept": "text/html,text/markdown,*/*"})
    with urllib.request.urlopen(r, timeout=40) as f: return f.read(15_000_000).decode("utf-8", "replace")
def clean(b): return re.sub(r"[ \t\r\n]+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", b)).replace("\\_", "_"))
def one(r):
    try: raw = page(r["url"])
    except Exception as e: return r["slug"], f"NOT READ {type(e).__name__} {str(e)[:60]}", ""
    t = raw if r["slug"] == "linear" else clean(raw)
    m = re.search(r["proof"], t, re.I | re.S)
    if not m: return r["slug"], "PROOF NOT FOUND", f"{len(t)} chars"
    if r["status"] in ("none", "unclear"):
        hits = [h for h in TALK.findall(t) if not re.fullmatch(OK_HITS.get(r["slug"], "$^") + ".*", h, re.I)]
        if hits: return r["slug"], "PAGE TALKS ABOUT REPEATING", str(hits[:5])
    return r["slug"], "ok", re.sub(r"\s+", " ", t[max(0, m.start()-40): m.end()+60])[-260:]
if __name__ == "__main__":
    with F.ThreadPoolExecutor(12) as p: out = list(p.map(one, ROWS))
    bad = [o for o in out if o[1] != "ok"]
    for o in out: print(*o, sep=" | ") if "-v" in sys.argv or o in bad else None
    json.dump({"checked": datetime.date.today().isoformat(), "rows": {s: v for s, v, _ in out}}, open("checked.json", "w"), indent=1)
    print(len(out), "rows,", len(bad), "not proven"); sys.exit(1 if bad else 0)
