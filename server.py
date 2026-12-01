"""Job Finder: a local web app that searches Welcome to the Jungle and Working Nomads.

Run:  python server.py        then open http://localhost:8765
"""
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import drafting
import outreach
import seen
from sources import workingnomads, wttj

PORT = int(os.environ.get("PORT", 8765))
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SOURCES = {"wttj": wttj, "wn": workingnomads}
pool = ThreadPoolExecutor(max_workers=4)


def parse(qs):
    one = lambda k, d="": (qs.get(k) or [d])[0].strip()
    many = lambda k: [v for x in qs.get(k, []) for v in x.split(",") if v]
    num = lambda k: float(one(k)) if one(k) else None
    return {
        "q": one("q"),
        "title_only": one("title_only", "1") == "1",
        "sources": many("sources") or list(SOURCES),
        "country": one("country").upper(),
        "city": one("city"),
        "category": one("category"),
        "language": one("language"),
        # "@country" means: follow the country picked for WTTJ, using its English name.
        "wn_location": one("country_name") if one("wn_location", "@country") == "@country" else one("wn_location"),
        "wn_category": one("wn_category"),
        "include_worldwide": one("include_worldwide", "1") == "1",
        "contracts": many("contracts"),
        "remote": many("remote"),
        "max_exp": num("max_exp"),
        "include_unspecified_exp": one("include_unspecified_exp", "1") == "1",
        "posted_days": num("posted_days"),
        "sort": one("sort", "newest"),
        "only_new": one("only_new", "0") == "1",
        "page": int(one("page", "0") or 0),
    }


SEEN_DELAY = 3  # seconds a search must stay on screen before it moves the "newest seen" mark
_pending = {}
_pending_lock = threading.Lock()


def _record_newest_later(name, ts):
    """Record ts unless another search replaces this one within SEEN_DELAY (e.g. while typing)."""
    timer = threading.Timer(SEEN_DELAY, lambda: seen.record(name, ts))
    timer.daemon = True
    with _pending_lock:
        old = _pending.get(name)
        if old:
            old.cancel()
        _pending[name] = timer
    timer.start()


def search_source(name, p):
    mod = SOURCES[name]
    mark = seen.baseline(name)
    if p["only_new"] and mark:
        p = {**p, "after_ts": mark}
    page = mod.search(p, p["page"])
    seen.annotate(name, page["hits"])
    if p["page"] == 0:
        page["new"] = page["total"] if not mark or p.get("after_ts") else mod.count_newer(p, mark)
        _record_newest_later(name, mod.newest(p))
    return page


def safe(fn, *a):
    try:
        return fn(*a)
    except workingnomads.SourceUnavailable as e:
        return {"error": str(e)}
    except Exception as e:
        traceback.print_exc()
        return {"error": f"{type(e).__name__}: {e}"}


# ---------- Outreach tab (seed-funded startups + companies added by hand) ----------

store_lock = threading.Lock()
refresh = {"running": False, "error": "", "found": None}
APPLIED = os.path.join(outreach.DATA, "applied.txt")


def outreach_state():
    with store_lock:
        store = outreach.load_store()
    return {**store, "refresh": refresh, "linkedin": outreach.linkedin_searches()}


def run_refresh(days):
    try:
        rows = outreach.scan(days)
        with store_lock:
            outreach.save_store(outreach.merge(outreach.load_store(), rows, "seed"))
        refresh.update(error="", found=len(rows))
    except Exception as e:
        traceback.print_exc()
        refresh["error"] = f"{type(e).__name__}: {e}"
    finally:
        refresh["running"] = False


def add_applied(company):
    try:
        with open(APPLIED, encoding="utf-8") as f:
            names = [l.strip().lower() for l in f if l.strip() and not l.startswith("#")]
    except OSError:
        names = []
    if not any(n in company.lower() for n in names):
        with open(APPLIED, "a", encoding="utf-8") as f:
            f.write(company + "\n")


def set_status(body):
    with store_lock:
        store = outreach.load_store()
        c = store["companies"].get(body.get("key", ""))
        if not c:
            return {"error": "unknown company"}
        if "draft" in body:
            c["draft"] = {k: str(body["draft"].get(k, ""))[:20000] for k in ("to", "subject", "body")}
        if body.get("status") in outreach.STATUSES:
            c["status"] = body["status"]
            if body["status"] == "contacted":
                c.setdefault("contacted_at", time.strftime("%Y-%m-%d"))
                add_applied(c["company"])
        outreach.save_store(store)
        return c


def company_notes(key):
    with store_lock:
        c = outreach.load_store()["companies"].get(key)
    if not c:
        return {"error": "unknown company"}
    if "about" in c or not c.get("site"):
        return c
    _, home = outreach.get("https://" + c["site"])
    extra = outreach.site_about(home)
    with store_lock:
        store = outreach.load_store()
        store["companies"][key].update(extra)
        outreach.save_store(store)
        return store["companies"][key]


def draft_email(body):
    with store_lock:
        c = outreach.load_store()["companies"].get(body.get("key", ""))
    if not c:
        return {"error": "unknown company"}
    return drafting.draft(c, to=body.get("to", ""), notes=body.get("notes", ""), language=body.get("language", ""))


def add_company(body):
    site = (body.get("site") or "").strip()
    note = (body.get("note") or "").strip()[:5000]
    if not site:
        return {"error": "Give the company's website"}
    domain = re.sub(r"^https?://(www\.)?", "", site).strip("/").split("/")[0]
    name = (body.get("company") or "").strip() or domain.split(".")[0].capitalize()
    found = outreach.lookup(domain, name)
    post_emails = sorted({e.lower().rstrip(".") for e in outreach.EMAIL.findall(note)})
    link = (re.findall(r"https?://\S+", note) or [""])[0]
    row = {"company": name, "date": time.strftime("%Y-%m-%d"), "news": note[:300], "link": link,
           **found, "post_emails": post_emails}
    with store_lock:
        store = outreach.merge(outreach.load_store(), [row], "manual")
        outreach.save_store(store)
    return store["companies"][name.lower()]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def log_message(self, fmt, *args):
        if "/api/" in str(args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(url.query)
        if url.path == "/api/meta":
            seen.start_visit()  # opening the page starts a visit: freeze what counts as seen
            futs = {k: pool.submit(safe, m.meta) for k, m in SOURCES.items()}
            return self.send_json({k: f.result() for k, f in futs.items()})
        if url.path == "/api/cities":
            return self.send_json(safe(wttj.cities, (qs.get("country") or [""])[0].upper()))
        if url.path == "/api/search":
            p = parse(qs)
            futs = {k: pool.submit(safe, search_source, k, p) for k in p["sources"] if k in SOURCES}
            return self.send_json({k: f.result() for k, f in futs.items()})
        if url.path == "/api/outreach/notes":
            return self.send_json(safe(company_notes, (qs.get("key") or [""])[0]))
        if url.path == "/api/outreach":
            return self.send_json(safe(outreach_state))
        return super().do_GET()

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")  # always pick up a new index.html after an update
        super().end_headers()

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path == "/api/seen/clear":
            seen.clear()
            return self.send_json({"ok": True})
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/outreach/refresh":
            body = self.read_json()
            if not refresh["running"]:
                refresh.update(running=True, error="", found=None)
                days = max(1, min(30, int(body.get("days") or 7)))
                threading.Thread(target=run_refresh, args=(days,), daemon=True).start()
            return self.send_json({"refresh": refresh})
        if path == "/api/outreach/status":
            return self.send_json(safe(set_status, self.read_json()))
        if path == "/api/outreach/draft":
            return self.send_json(safe(draft_email, self.read_json()))
        if path == "/api/outreach/add":
            return self.send_json(safe(add_company, self.read_json()))
        self.send_error(404)


if __name__ == "__main__":
    threading.Thread(target=lambda: safe(workingnomads.jobs), daemon=True).start()  # warm the cache
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"Job Finder running at {url}  (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
