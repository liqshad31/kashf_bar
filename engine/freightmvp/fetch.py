"""بخش ۲-۳، ۴ و ۱۴-۵: خزش مؤدبانه، درخواست شرطی، تشخیص تغییر، زمان‌بندی بازدید و ممیزی دسترسی منابع."""
import csv
import gzip
import html as htmlmod
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

from .scheduler import lambda_hat, revisit_interval_h, ewma
from .util import utcnow, iso, parse_iso, sha256_hex, jdump, jload


class FetchResult:
    def __init__(self, url, status=0, body=b"", headers=None, error=None, not_modified=False, final_url=None):
        self.url, self.status, self.body, self.headers = url, status, body, headers or {}
        self.error, self.not_modified, self.final_url = error, not_modified, final_url or url

    @property
    def text(self):
        ct = self.headers.get("content-type", "")
        m = re.search(r"charset=([\w\-]+)", ct)
        for enc in ([m.group(1)] if m else []) + ["utf-8", "windows-1256"]:
            try:
                return self.body.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        return self.body.decode("utf-8", "replace")


class PoliteFetcher:
    """محدودیت نرخ هر دامنه، رعایت robots.txt، Retry-After، تلاش مجدد با فاصله افزایشی، User-Agent شفاف."""

    def __init__(self, user_agent, min_interval=2.0, jitter=1.0, max_retries=4, proxy=None, timeout=30,
                 respect_robots=True, opener=None, sleep=time.sleep, stop_event=None):
        self.ua, self.min_interval, self.jitter = user_agent, min_interval, jitter
        self.max_retries, self.timeout, self.respect_robots = max_retries, timeout, respect_robots
        self.sleep, self.stop_event = sleep, stop_event
        if opener is None:
            handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
            opener = urllib.request.build_opener(*handlers)
        self.opener = opener
        self._last, self._robots = {}, {}

    def _host(self, url):
        return urllib.parse.urlsplit(url).netloc.lower()

    def _wait(self, host):
        last = self._last.get(host)
        if last is not None:
            gap = self.min_interval + random.uniform(0, self.jitter) - (time.monotonic() - last)
            if gap > 0:
                self.sleep(gap)
        self._last[host] = time.monotonic()

    def allowed(self, url) -> bool:
        if not self.respect_robots:
            return True
        p = urllib.parse.urlsplit(url)
        host = p.netloc.lower()
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"{p.scheme}://{host}/robots.txt", headers={"User-Agent": self.ua})
                with self.opener.open(req, timeout=self.timeout) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                rp.parse([] if e.code < 500 else ["User-agent: *", "Disallow: /"])
            except Exception:
                rp.parse([])
            self._robots[host] = rp
        return self._robots[host].can_fetch(self.ua, url)

    def get(self, url, etag=None, last_modified=None, headers=None) -> FetchResult:
        if not self.allowed(url):
            return FetchResult(url, error="robots_disallow")
        h = {"User-Agent": self.ua, "Accept-Language": "fa,en;q=0.8,ru;q=0.6", "Accept-Encoding": "gzip"}
        if etag:
            h["If-None-Match"] = etag
        if last_modified:
            h["If-Modified-Since"] = last_modified
        h.update(headers or {})
        host = self._host(url)
        for attempt in range(self.max_retries + 1):
            if self.stop_event is not None and self.stop_event.is_set():
                return FetchResult(url, error="stopped")
            self._wait(host)
            try:
                with self.opener.open(urllib.request.Request(url, headers=h), timeout=self.timeout) as r:
                    body = r.read()
                    hd = {k.lower(): v for k, v in r.headers.items()}
                    if hd.get("content-encoding") == "gzip":
                        body = gzip.decompress(body)
                    return FetchResult(url, getattr(r, "status", 200), body, hd, final_url=r.geturl())
            except urllib.error.HTTPError as e:
                hd = {k.lower(): v for k, v in (e.headers or {}).items()}
                if e.code == 304:
                    return FetchResult(url, 304, b"", hd, not_modified=True)
                if e.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    ra = hd.get("retry-after")
                    delay = float(ra) if ra and ra.isdigit() else (2 ** attempt) * 2 + random.uniform(0, 1)
                    self.sleep(min(delay, 600))
                    continue
                return FetchResult(url, e.code, b"", hd, error=f"http_{e.code}")
            except (urllib.error.URLError, socket.timeout, ssl.SSLError, ConnectionError, OSError) as e:
                if attempt < self.max_retries:
                    self.sleep((2 ** attempt) * 2 + random.uniform(0, 1))
                    continue
                return FetchResult(url, error=f"network: {e}")
        return FetchResult(url, error="retries_exhausted")


# ---------------------------------------------------------------- تشخیص تغییر (۴-۲)
RE_SCRIPT = re.compile(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.S | re.I)
RE_TAG = re.compile(r"<[^>]+>")
RE_VOLATILE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b|(?:بازدید|views?|просмотр\w*)\s*[:：]?\s*\d+|\b\d{10,13}\b")


def html_to_text(h: str) -> str:
    h = RE_SCRIPT.sub(" ", h or "")
    h = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", h, flags=re.I)
    return re.sub(r"[ \t]+", " ", htmlmod.unescape(RE_TAG.sub(" ", h))).strip()


def main_content_hash(h: str) -> str:
    return sha256_hex(RE_VOLATILE.sub("", html_to_text(h)))


def list_items(h: str, base_url: str):
    """مقایسه فهرست (۴-۲): ردیف‌های جدول یا پیوندها؛ شناسه هر آیتم = href یا هش متن ردیف."""
    items = []
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", h or "", re.S | re.I)
    for r in rows:
        txt = html_to_text(r)
        if len(txt) < 15:
            continue
        m = re.search(r'href="([^"]+)"', r)
        href = urllib.parse.urljoin(base_url, htmlmod.unescape(m.group(1))) if m else None
        items.append({"id": href or sha256_hex(txt)[:16], "text": txt, "url": href or base_url})
    if not items:
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', h or "", re.S | re.I):
            txt = html_to_text(m.group(2))
            if len(txt) >= 20:
                href = urllib.parse.urljoin(base_url, htmlmod.unescape(m.group(1)))
                items.append({"id": href, "text": txt, "url": href})
    return items


# ---------------------------------------------------------------- ثبت منابع
def import_sources(store, cfg, path):
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            tier = (r.get("tier") or "C").strip().upper()
            pri = cfg["tiers"].get(tier, {"alpha": 1, "beta": 1})
            row = {"source_id": r["source_id"].strip(), "name": r.get("name"), "tier": tier,
                   "url_pattern": r.get("url"), "access_method": r.get("access_method") or "html",
                   "owner": r.get("owner"), "status": r.get("status") or "unverified", "terms_url": r.get("terms_url"),
                   "responsible": r.get("responsible"), "importance": float(r.get("importance") or 1.0),
                   "notes": r.get("notes")}
            if not store.one("SELECT 1 FROM sources WHERE source_id=?", (row["source_id"],)):
                row.update(alpha=pri["alpha"], beta=pri["beta"])
            store.upsert("sources", row, "source_id")
            n += 1
    store.audit("system", "import_sources", {"file": path, "n": n})
    return n


def due_sources(store, now=None, limit=None):
    now = now or utcnow()
    rows = store.q("SELECT * FROM sources WHERE url_pattern IS NOT NULL AND url_pattern != '' AND "
                   "access_method IN ('html','rss','js') AND status NOT IN ('disabled','blocked_legal')")
    due = [r for r in rows if not r["next_visit"] or parse_iso(r["next_visit"]) <= now]
    # بودجه محدود: اولویت = اهمیت × احتمال تغییر
    from .scheduler import priority
    due.sort(key=lambda r: -priority(r["importance"] or 1, r["lambda_hat"] or 0.05,
                                     (now - (parse_iso(r["last_visit"]) or now)).total_seconds() / 3600 or 1))
    return due[:limit] if limit else due


def collect_sources(store, cfg, fetcher=None, now=None, limit=None, ingest_fn=None):
    """یک دور جمع‌آوری منابع سررسیده؛ آیتم‌های جدید/تغییرکرده به خط لوله می‌روند."""
    from .pipeline import ingest as _ingest
    ingest_fn = ingest_fn or _ingest
    fetcher = fetcher or PoliteFetcher(cfg["user_agent"], min_interval=2.0)
    now = now or utcnow()
    sc = cfg["scheduler"]
    report = []
    for s in due_sources(store, now, limit):
        url = s["url_pattern"]
        res = fetcher.get(url, etag=s["etag"], last_modified=s["last_modified"])
        visits = (s["visits_n"] or 0) + 1
        changed = False
        new_items = 0
        if res.error:
            store.x("UPDATE sources SET last_visit=?, notes=? WHERE source_id=?", (iso(now), f"error: {res.error}", s["source_id"]))
            report.append({"source": s["source_id"], "error": res.error})
            nxt = now.timestamp() + 3600
            store.x("UPDATE sources SET next_visit=? WHERE source_id=?", (iso(nxt), s["source_id"]))
            continue
        if not res.not_modified:
            text = res.text
            ch = main_content_hash(text)
            changed = ch != s["content_hash"]
            if changed:
                store.archive_raw(s["source_id"], url, res.body, kind="page", status=res.status, headers=res.headers)
                seen = set(jload(store.get_meta(f"items:{s['source_id']}"), []) or [])
                items = list_items(text, url)
                for it in items:
                    if it["id"] in seen:
                        continue
                    ingest_fn(store, cfg, source_id=s["source_id"], text=it["text"], published_at=now,
                              url=it["url"], title=it["text"][:200], tier=s["tier"], kind="list_item")
                    new_items += 1
                store.set_meta(f"items:{s['source_id']}", jdump(sorted(seen | {i["id"] for i in items})[-5000:]))
        last = parse_iso(s["last_visit"])
        gap_h = (now - last).total_seconds() / 3600 if last else None
        mean_i = ewma(s["mean_interval_h"], gap_h, sc.get("ewma", 0.3)) if gap_h else (s["mean_interval_h"] or 1.0)
        changes = (s["changes_n"] or 0) + int(changed)
        lam = lambda_hat(visits, changes, mean_i or 1.0)
        lam = ewma(s["lambda_hat"], lam, sc.get("ewma", 0.3)) if s["lambda_hat"] else lam
        dt = revisit_interval_h(lam, sc["p"], sc["dt_min_minutes"], sc["dt_max_hours"])
        store.x("UPDATE sources SET visits_n=?, changes_n=?, mean_interval_h=?, lambda_hat=?, last_visit=?, "
                "next_visit=?, etag=?, last_modified=?, content_hash=COALESCE(?, content_hash), notes=NULL "
                "WHERE source_id=?",
                (visits, changes, mean_i, lam, iso(now), iso(now.timestamp() + dt * 3600),
                 res.headers.get("etag") or s["etag"], res.headers.get("last-modified") or s["last_modified"],
                 None if res.not_modified else main_content_hash(res.text), s["source_id"]))
        report.append({"source": s["source_id"], "changed": changed, "new_items": new_items,
                       "lambda_hat": round(lam, 4), "next_in_h": round(dt, 2)})
    store.audit("system", "collect_sources", {"n": len(report)})
    return report


# ---------------------------------------------------------------- ممیزی دسترسی (۱۴-۵)
CAPTCHA = re.compile(r"captcha|recaptcha|hcaptcha|کد امنیتی|arvancloud|challenge-platform", re.I)


def audit_sources(store, cfg, fetcher=None, vantage="unknown"):
    fetcher = fetcher or PoliteFetcher(cfg["user_agent"], min_interval=2.0, max_retries=1, timeout=20)
    out = []
    for s in store.q("SELECT * FROM sources WHERE url_pattern IS NOT NULL AND url_pattern!=''"):
        url = s["url_pattern"]
        host = urllib.parse.urlsplit(url).netloc
        row = {"source_id": s["source_id"], "url": url, "vantage": vantage, "at": iso(utcnow())}
        try:
            socket.getaddrinfo(host, 443)
            row["dns"] = "ok"
        except OSError as e:
            row["dns"] = f"fail: {e}"
        row["robots_allows"] = fetcher.allowed(url)
        res = fetcher.get(url)
        row["status"] = res.status
        row["error"] = res.error or ""
        body = res.text if res.body else ""
        row["https"] = url.startswith("https")
        row["captcha"] = bool(CAPTCHA.search(body))
        row["js_required"] = bool(body) and len(html_to_text(body)) < 300 and "<script" in body.lower()
        row["geo_blocked"] = res.status in (403, 451) or "network" in (res.error or "")
        row["rate_limited"] = res.status == 429
        row["conditional_get"] = bool(res.headers.get("etag") or res.headers.get("last-modified"))
        row["content_type"] = res.headers.get("content-type", "")
        row["terms_link"] = bool(re.search(r"(?:قوانین|شرایط استفاده|terms|privacy)", body, re.I))
        out.append(row)
    return out


def compare_audits(inside: list, outside: list):
    """تعیین گره جمع‌آوری هر منبع: داخل ایران یا بیرون (مثلاً تلگرام بیرون، کدال/ستاد داخل)."""
    o = {r["source_id"]: r for r in outside}
    res = []
    for r in inside:
        x = o.get(r["source_id"], {})
        ok_in = r.get("status") == 200 and not r.get("captcha")
        ok_out = x.get("status") == 200 and not x.get("captcha")
        node = "inside" if ok_in and not ok_out else ("outside" if ok_out and not ok_in else
                                                       ("either" if ok_in else "none"))
        res.append({"source_id": r["source_id"], "inside": r.get("status"), "outside": x.get("status"), "node": node})
    return res
