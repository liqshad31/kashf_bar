"""کلاینت مشترک APIهای منابع رسمی (کدال، بورس کالا، ستاد).

تفاوت با PoliteFetcher: کدال پس از رگبار درخواست IP را تا یک ساعت میبندد، پس:
- درخواستها پشتسرهم و با فاصله دستکم min_interval ثانیه (پیشفرض ۲٫۵)؛
- روی ۴۲۹ یا کپچا هرگز دوباره تلاش نمیکند؛ «دوره سرد» میگیرد (Retry-After یا ۶۰ ثانیه، با هر تکرار دو برابر تا سقف ۱ ساعت)
  و این دوره در پایگاه داده ذخیره میشود تا اجرای بعدی هم به آن احترام بگذارد؛
- پاسخها در api_cache با TTL نگه داشته میشوند تا درخواست تکراری به سرور نرود؛
- پاسخ JSON سرویسهای ASMX (‎{"d": ...}‎) خودکار باز میشود.
"""
import gzip
import json
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from .fetch import PoliteFetcher
from .util import utcnow, iso, parse_iso, sha256_hex, jdump

RE_CAPTCHA = re.compile(r"captcha|recaptcha|hcaptcha|کد امنیتی|arvancloud|challenge-platform", re.I)


class RateLimited(Exception):
    def __init__(self, wait_s, msg=""):
        super().__init__(msg or f"محدودیت نرخ منبع؛ {int(wait_s)} ثانیه صبر لازم است")
        self.wait_s = wait_s


class ApiError(Exception):
    pass


class SchemaChanged(ApiError):
    """ساختار پاسخ با قرارداد مورد انتظار نمیخواند (منبع تغییر کرده است) — هشدار به نگهدارنده."""


class ApiClient:
    def __init__(self, name, user_agent, store=None, min_interval=2.5, jitter=0.5, timeout=30, proxy=None,
                 opener=None, sleep=time.sleep, clock=time.time, cooldown_s=60, max_cooldown_s=3600,
                 max_retries=2, respect_robots=True, headers=None):
        self.name, self.ua, self.store = name, user_agent, store
        self.min_interval, self.jitter, self.timeout = min_interval, jitter, timeout
        self.sleep, self.clock = sleep, clock
        self.base_cooldown, self.max_cooldown, self.max_retries = cooldown_s, max_cooldown_s, max_retries
        self.headers = headers or {}
        if opener is None:
            opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": proxy, "https": proxy})]
                                                   if proxy else []))
        self.opener = opener
        self.robots = PoliteFetcher(user_agent, opener=opener, timeout=timeout) if respect_robots else None
        self._last = None
        self._cool = cooldown_s
        self.requests_made = 0

    # ------------------------------------------------ دوره سرد ماندگار
    def _cool_until(self):
        if self.store is None:
            return getattr(self, "_mem_cool", 0.0)
        v = self.store.get_meta(f"cooldown:{self.name}")
        d = parse_iso(v) if v else None
        return d.timestamp() if d else 0.0

    def _set_cooldown(self, wait_s):
        until = self.clock() + wait_s
        if self.store is None:
            self._mem_cool = until
        else:
            self.store.set_meta(f"cooldown:{self.name}", iso(until))
            self.store.audit("system", "rate_limited", {"source": self.name, "wait_s": int(wait_s)})

    def cooldown_left(self):
        return max(0.0, self._cool_until() - self.clock())

    # ------------------------------------------------ کش
    def _cache_get(self, key):
        if self.store is None:
            return None
        r = self.store.one("SELECT body, status, expires FROM api_cache WHERE key=?", (key,))
        if r and parse_iso(r["expires"]) and parse_iso(r["expires"]) > utcnow():
            return r["status"], {}, bytes(r["body"])
        return None

    def _cache_put(self, key, url, status, body, ttl):
        if self.store is not None and ttl > 0:
            self.store.x("INSERT OR REPLACE INTO api_cache VALUES(?,?,?,?,?,?)",
                         (key, url, body, status, iso(utcnow()), iso(utcnow() + timedelta(seconds=ttl))))

    # ------------------------------------------------ درخواست
    def request(self, method, url, params=None, json_body=None, data=None, headers=None, cache_ttl=0,
                expect_json=False):
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        body = None
        h = {"User-Agent": self.ua, "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.6", "Accept-Encoding": "gzip"}
        h.update(self.headers)
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            h["Content-Type"] = "application/json; charset=utf-8"
        elif data is not None:
            body = data if isinstance(data, bytes) else str(data).encode("utf-8")
        h.update(headers or {})
        key = sha256_hex(f"{method}|{url}|{(body or b'').decode('utf-8', 'replace')}")
        hit = self._cache_get(key) if cache_ttl else None
        if hit:
            return hit
        left = self.cooldown_left()
        if left > 0:
            raise RateLimited(left)
        if self.robots is not None and not self.robots.allowed(url):
            raise ApiError(f"robots.txt اجازه دسترسی به {url} را نمیدهد")
        for attempt in range(self.max_retries + 1):
            if self._last is not None:
                gap = self.min_interval + random.uniform(0, self.jitter) - (self.clock() - self._last)
                if gap > 0:
                    self.sleep(gap)
            self._last = self.clock()
            self.requests_made += 1
            try:
                req = urllib.request.Request(url, data=body, headers=h, method=method)
                with self.opener.open(req, timeout=self.timeout) as r:
                    raw = r.read()
                    hd = {k.lower(): v for k, v in r.headers.items()}
                    status = getattr(r, "status", 200)
                if hd.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                if expect_json and raw[:1] == b"<" and RE_CAPTCHA.search(raw[:5000].decode("utf-8", "replace")):
                    self._cooldown_hit(None)
                self._cool = self.base_cooldown
                self._cache_put(key, url, status, raw, cache_ttl)
                return status, hd, raw
            except urllib.error.HTTPError as e:
                hd = {k.lower(): v for k, v in (e.headers or {}).items()}
                if e.code == 429:
                    self._cooldown_hit(hd.get("retry-after"))
                if e.code in (500, 502, 503, 504) and attempt < self.max_retries:
                    self.sleep(2 ** attempt * 3 + random.uniform(0, 1))
                    continue
                txt = ""
                try:
                    txt = e.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                if e.code == 403 and RE_CAPTCHA.search(txt):
                    self._cooldown_hit(hd.get("retry-after"))
                raise ApiError(f"HTTP {e.code} از {self.name}: {txt[:160]}")
            except (urllib.error.URLError, socket.timeout, ssl.SSLError, ConnectionError, OSError) as e:
                if attempt < self.max_retries:
                    self.sleep(2 ** attempt * 3 + random.uniform(0, 1))
                    continue
                raise ApiError(f"اتصال به {self.name} برقرار نشد ({e}). این منبع معمولاً فقط از اینترنت ایران پاسخ میدهد.")
        raise ApiError("تلاشها تمام شد")

    def _cooldown_hit(self, retry_after):
        try:
            wait = float(retry_after) if retry_after else self._cool
        except ValueError:
            wait = self._cool
        wait = max(wait, self.base_cooldown)
        self._cool = min(self._cool * 2, self.max_cooldown)
        self._set_cooldown(wait)
        raise RateLimited(wait)

    def get_json(self, url, params=None, cache_ttl=0, headers=None):
        st, hd, raw = self.request("GET", url, params=params, cache_ttl=cache_ttl, headers=headers, expect_json=True)
        return parse_json(raw), raw

    def post_json(self, url, payload, cache_ttl=0, headers=None):
        st, hd, raw = self.request("POST", url, json_body=payload, cache_ttl=cache_ttl, headers=headers,
                                   expect_json=True)
        return parse_json(raw), raw


def parse_json(raw: bytes):
    txt = raw.decode("utf-8-sig", "replace").strip()
    try:
        d = json.loads(txt)
    except ValueError:
        raise SchemaChanged("پاسخ JSON نیست: " + txt[:120])
    if isinstance(d, dict) and set(d) == {"d"}:          # پوشش استاندارد ASP.NET ASMX
        d = d["d"]
        if isinstance(d, str):
            try:
                d = json.loads(d)
            except ValueError:
                pass
    return d


def dig(obj, path):
    """مسیر نقطهای مثل result.items.0.title"""
    if not path:
        return obj
    for part in str(path).split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.lstrip("-").isdigit():
            i = int(part)
            obj = obj[i] if -len(obj) <= i < len(obj) else None
        else:
            return None
        if obj is None:
            return None
    return obj


def pick(row: dict, aliases):
    """نخستین کلید موجود از فهرست نامهای جایگزین (بدون حساسیت به حروف بزرگ/کوچک)."""
    low = {str(k).lower(): k for k in row}
    for a in aliases or []:
        k = low.get(str(a).lower())
        if k is not None and row[k] not in (None, ""):
            return row[k]
    return None


def mask_headers(h: dict):
    return {k: ("•••" if k.lower() in ("cookie", "authorization", "x-csrf-token", "x-xsrf-token") else v)
            for k, v in (h or {}).items()}
