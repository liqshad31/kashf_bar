"""بخش ۲۰: جمع‌آوری کانال‌ها و گروه‌های تلگرام.

روش‌ها: «وب» (t.me/s، بدون حساب، فقط کانال عمومی با پیش‌نمایش) و «API» (Telethon با api_id/api_hash و ورود حساب).
برای هر کانال دو نشانگر max_id/min_id نگه داشته می‌شود که بین آن‌ها هیچ پستی جا نیفتاده است:
  به‌روزرسانی = از جدیدترین پست به پایین تا رسیدن به max_id (اگر نیمه‌کاره بماند از upd_cursor ادامه می‌یابد)
  استخراج کامل = از min_id به سمت اولین پست کانال؛ پس از هر صفحه نقطه توقف ذخیره می‌شود.
"""
import csv
import html as htmlmod
import json
import re
import threading
from datetime import timedelta

from .classify import classify, SUPPLY_OR_OTHER
from .extract import extract, check_fields
from .fetch import PoliteFetcher
from .util import utcnow, iso, parse_iso, sha256_hex, jdump, jload
from .loadboard import enrich as lb_enrich

SOURCE_ID = "telegram"
RE_INVITE = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/(?:joinchat/|\+)([\w\-]+)", re.I)
RE_PUBLIC = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})(?:/\d+)?/?$", re.I)
RE_PRIVATE = re.compile(r"(?:https?://)?t\.me/c/(\d+)", re.I)
RE_BARE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")


def parse_ref(ref: str) -> dict:
    ref = (ref or "").strip()
    m = RE_INVITE.search(ref)
    if m:
        return {"kind": "invite", "username": "+" + m.group(1), "ref": ref}
    m = RE_PRIVATE.search(ref)
    if m:
        return {"kind": "private", "username": "c" + m.group(1), "ref": ref}
    m = RE_PUBLIC.search(ref) or RE_BARE.match(ref)
    if m:
        u = m.group(1).lower()
        return {"kind": "bot" if u.endswith("bot") else "public", "username": u, "ref": ref}
    return {"kind": "invalid", "username": None, "ref": ref}


# ---------------------------------------------------------------- تجزیه صفحه وب
def _div_inner(chunk: str, cls_marker: str):
    i = chunk.find(cls_marker)
    if i < 0:
        return None
    start = chunk.find(">", i) + 1
    depth, pos = 1, start
    for m in re.finditer(r"<(/?)div\b", chunk[start:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return chunk[start:start + m.start()]
    return chunk[start:]


def _inner_text(h: str) -> str:
    h = re.sub(r"<br\s*/?>", "\n", h or "", flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    return htmlmod.unescape(h).strip()


def _views(s):
    if not s:
        return None
    s = s.strip().upper().replace(",", "")
    mult = 1000 if s.endswith("K") else (1_000_000 if s.endswith("M") else 1)
    try:
        return int(float(s.rstrip("KM")) * mult)
    except ValueError:
        return None


def parse_web_page(html: str, channel: str):
    title = None
    m = re.search(r'class="tgme_channel_info_header_title"[^>]*>\s*(?:<span[^>]*>)?([^<]+)', html)
    if not m:
        m = re.search(r'<meta property="og:title" content="([^"]*)"', html)
    if m:
        title = htmlmod.unescape(m.group(1)).strip()
    posts = []
    for chunk in html.split('<div class="tgme_widget_message_wrap')[1:]:
        m = re.search(r'data-post="([^"/]+)/(\d+)"', chunk)
        if not m:
            continue
        mid = int(m.group(2))
        dt = re.search(r'<time[^>]*datetime="([^"]+)"', chunk)
        body = _div_inner(chunk, "js-message_text")
        text = _inner_text(body) if body else ""
        fwd = re.search(r'class="tgme_widget_message_forwarded_from_name"[^>]*?(?:href="([^"]*)")?[^>]*>(.*?)</(?:a|span)>',
                        chunk, re.S)
        author = re.search(r'class="tgme_widget_message_from_author"[^>]*>(.*?)</', chunk, re.S)
        reply = re.search(r'class="tgme_widget_message_reply"[^>]*href="[^"]*/(\d+)', chunk)
        views = re.search(r'class="tgme_widget_message_views"[^>]*>([^<]+)<', chunk)
        media = [k for k, mk in (("photo", "message_photo"), ("video", "message_video"), ("document", "message_document"),
                                 ("voice", "message_voice"), ("sticker", "message_sticker"), ("poll", "message_poll"),
                                 ("roundvideo", "message_roundvideo")) if mk in chunk]
        posts.append({
            "msg_id": mid, "date": iso(dt.group(1)) if dt else None, "text": text,
            "views": _views(views.group(1)) if views else None,
            "forwarded_from": _inner_text(fwd.group(2)) if fwd else None,
            "forwarded_link": fwd.group(1) if fwd and fwd.group(1) else None,
            "author": _inner_text(author.group(1)) if author else None,
            "reply_to": int(reply.group(1)) if reply else None,
            "edited": bool(re.search(r">\s*edited\s*<|message_edited", chunk)),
            "media": ",".join(media),
            "photo_url": (re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", chunk) or
                          [None, None])[1],
            "service": "service_message" in chunk[:400],
            "links": ",".join(sorted(set(re.findall(r'href="(https?://[^"]+)"', body or "")))),
            "hashtags": ",".join(sorted(set(re.findall(r"#[\w\u200c]+", text)))),
        })
    has_history = "tgme_channel_history" in html or bool(posts)
    return title, sorted(posts, key=lambda p: p["msg_id"]), has_history


# ---------------------------------------------------------------- ذخیره پست
def analyze_post(text: str, date, post_type: str = None):
    ex = extract(text or "", date)
    fields, _ = check_fields(text or "", ex["fields"], date)
    cls = classify(ex["norm"], fields)
    lbr = lb_enrich(text or "", fields, cls, "D", post_type)       # v2.6: تجزیه‌گر اعلام بار فارسی
    fields, cls = lbr["fields"], lbr["cls"]
    oc = ((fields.get("origin") or {}).get("value") or {}).get("country")
    dc = ((fields.get("destination") or {}).get("value") or {}).get("country")
    intl = None if not (oc and dc) else int(oc != dc)
    if lbr["kind"] == "load":     # پست چندمسیره: بین‌المللی اگر حتی یک مسیر بین‌المللی باشد
        intl = 1 if lbr["intl_segments"] else (None if lbr["intl"] is None else int(lbr["intl"]))
    has_route = bool(fields.get("origin") or fields.get("destination") or fields.get("route_text"))
    is_cargo = cls["label"] != SUPPLY_OR_OTHER and has_route and bool(
        fields.get("quantity") or fields.get("commodity") or fields.get("equipment") or fields.get("vehicle")
        or lbr["kind"] == "load")
    return {"is_cargo": int(is_cargo), "cls": cls["label"], "fields": fields, "lang": ex["lang"],
            "international": intl, "iran_related": int("IR" in (oc, dc) or bool(fields.get("route_text"))),
            "post_kind": lbr["kind"], "segments": lbr["segments_n"], "intl_reason": lbr["intl_reason"],
            "intl_segments": lbr["intl_segments"],
            "intl_first": None if lbr["kind"] != "load" or lbr["intl"] is None else int(lbr["intl"])}


def post_type_of(p: dict) -> str:
    m = (p.get("media") or "").split(",")[0]
    return "service" if p.get("service") else (m or "text")


def save_post(store, channel, p, run_id):
    """درج/به‌روزرسانی با تشخیص ویرایش؛ خروجی: 'new' | 'edited' | 'same'."""
    old = store.one("SELECT text, edited FROM telegram_posts WHERE channel=? AND msg_id=?", (channel, p["msg_id"]))
    if old and (old["text"] or "") == (p.get("text") or ""):
        return "same"
    a = analyze_post(p.get("text"), p.get("date"), post_type_of(p))
    row = {"channel": channel, "msg_id": p["msg_id"], "date": p.get("date"), "text": p.get("text"),
           "views": p.get("views"), "forwarded_from": p.get("forwarded_from"), "author": p.get("author"),
           "reply_to": p.get("reply_to"), "edited": int(bool(p.get("edited")) or bool(old)),
           "edit_date": p.get("edit_date") or (iso(utcnow()) if old else None), "hashtags": p.get("hashtags"),
           "links": p.get("links"), "media": p.get("media"), "prev_text": old["text"] if old else None,
           "fetched_at": iso(utcnow()), "sha256": sha256_hex(p.get("text") or ""), "is_cargo": a["is_cargo"],
           "cls": a["cls"], "fields_json": jdump(a["fields"]), "lang": a["lang"], "international": a["international"],
           "iran_related": a["iran_related"], "run_id": run_id, "post_kind": a["post_kind"],
           "segments_n": a["segments"], "intl_reason": a["intl_reason"], "origin_src": p.get("origin_src") or "web",
           "intl_segments": a["intl_segments"]}
    store.upsert("telegram_posts", row, ("channel", "msg_id"))
    return "edited" if old else "new"


def _to_pipeline(store, cfg, channel, p, now):
    """پست تازه (پیش‌فرض ۱۴ روز اخیر) = شاهد رده D در موتور امتیازدهی (قاعده سخت‌گیرانه پیام‌رسان برقرار است)."""
    from .pipeline import ingest
    d = parse_iso(p.get("date"))
    if not p.get("text") or not d or d < now - timedelta(days=cfg["telegram"]["recent_days"]):
        return None
    return ingest(store, cfg, source_id=SOURCE_ID, source_name="کانال‌های تلگرام", tier="D",
                  text=p["text"], published_at=d, url=f"https://t.me/{channel}/{p['msg_id']}",
                  publisher_id=f"tg:{channel}",
                  meta=_media_meta(store, cfg, channel, p), kind="telegram_post")


def _media_meta(store, cfg, channel, p):
    """فراداده پست + تصویر: نشانی CDN تلگرام چند روزه منقضی میشود، پس تصویر همان لحظه بایگانی میشود (SHA-256)."""
    meta = {"channel": channel, "msg_id": p["msg_id"], "forwarded_from": p.get("forwarded_from"),
            "author": p.get("author"), "views": p.get("views"), "type": post_type_of(p)}
    o = cfg.get("ocr") or {}
    if p.get("photo_sha"):
        meta["photo_sha"] = p["photo_sha"]
    elif p.get("photo_bytes") and o.get("archive_images", True):
        meta["photo_sha"] = store.archive_raw("telegram_media", f"tg://{channel}/{p['msg_id']}", p["photo_bytes"],
                                              kind="image")[1]
    elif p.get("photo_url"):
        meta["photo_url"] = p["photo_url"]
        if o.get("archive_images", True) and o.get("enabled", True):
            try:
                from .ocr import archive_photo
                meta["photo_sha"] = archive_photo(store, p["photo_url"])
            except Exception as ex:               # شبکه/انقضا → OCR بعداً دوباره تلاش میکند یا صف انسانی
                meta["photo_error"] = str(ex)[:120]
    return meta


def _refresh_channel_stats(store, u):
    s = store.one("SELECT COUNT(*) n, SUM(is_cargo) c, MIN(date) f, MAX(date) l FROM telegram_posts WHERE channel=?", (u,))
    store.x("UPDATE telegram_channels SET posts_n=?, cargo_n=?, first_post_at=?, last_post_at=? WHERE username=?",
            (s["n"] or 0, s["c"] or 0, s["f"], s["l"], u))


class TelegramCollector:
    def __init__(self, store, cfg, fetcher=None, api=None, stop_event=None, progress=None):
        tg = cfg["telegram"]
        self.store, self.cfg = store, cfg
        self.stop = stop_event or threading.Event()
        self.fetcher = fetcher or PoliteFetcher(cfg["user_agent"], min_interval=tg["delay_s"], jitter=tg["jitter_s"],
                                                proxy=tg.get("proxy") or None, stop_event=self.stop)
        self.api = api
        self.progress = progress or (lambda msg: None)
        store.ensure_source(SOURCE_ID, tier="D", name="کانال‌های تلگرام", cfg=cfg, access_method="telegram")

    # ------------------------------------------------ فهرست کانال‌ها
    def add(self, refs):
        added = []
        for ref in refs:
            r = parse_ref(ref)
            if not r["username"]:
                continue
            st = {"public": "new", "invite": "needs_api", "private": "needs_api", "bot": "unsupported_bot"}[r["kind"]]
            self.store.x("INSERT OR IGNORE INTO telegram_channels(username, ref, kind, status) VALUES(?,?,?,?)",
                         (r["username"], r["ref"], r["kind"], st))
            added.append(r["username"])
        return added

    def import_list(self, path):
        refs = []
        if path.lower().endswith((".xlsx", ".xlsm")):
            from openpyxl import load_workbook
            ws = load_workbook(path, read_only=True).active
            for row in ws.iter_rows(values_only=True):
                refs += [str(c) for c in row if c and ("t.me" in str(c) or str(c).startswith("@"))]
        else:
            with open(path, encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f):
                    refs += [c for c in row if c and ("t.me" in c or c.strip().startswith("@") or RE_BARE.match(c.strip()))]
        return self.add(refs)

    # ------------------------------------------------ اجرا
    def collect(self, username=None, mode="update", max_pages=None):
        chans = self.store.q("SELECT * FROM telegram_channels" + (" WHERE username=?" if username else ""),
                             (username,) if username else ())
        run_id = iso(utcnow())
        report = []
        for ch in chans:
            if self.stop.is_set():
                break
            if ch["kind"] == "bot":
                report.append({"channel": ch["username"], "status": "unsupported_bot"})
                continue
            use_api = ch["kind"] in ("invite", "private") or ch["status"] in ("no_web_preview",)
            method = self.cfg["telegram"].get("mode", "auto")
            try:
                if method == "api" or (method == "auto" and use_api):
                    if not self.api or not self.api.ready():
                        self._status(ch["username"], "needs_telegram_login", "برای این کانال/گروه ورود به API تلگرام لازم است")
                        report.append({"channel": ch["username"], "status": "needs_telegram_login"})
                        continue
                    r = self.api.collect(self, ch, mode, run_id)
                else:
                    r = self._collect_web(ch, mode, max_pages or self.cfg["telegram"]["max_pages_per_run"], run_id)
            except Exception as e:  # خطای یک کانال کل اجرا را متوقف نمی‌کند
                self._status(ch["username"], "error", str(e)[:300])
                r = {"channel": ch["username"], "status": "error", "error": str(e)[:300]}
            report.append(r)
        self.store.audit("system", "telegram_collect", {"mode": mode, "run_id": run_id, "channels": len(report)})
        return report

    def _status(self, u, status, err=None):
        self.store.x("UPDATE telegram_channels SET status=?, last_error=?, last_update_at=? WHERE username=?",
                     (status, err, iso(utcnow()), u))

    def _page(self, u, before=None):
        url = f"https://t.me/s/{u}" + (f"?before={before}" if before else "")
        res = self.fetcher.get(url)
        if res.error:
            raise RuntimeError(res.error)
        self.store.archive_raw(SOURCE_ID, url, res.body, kind="telegram_page", status=res.status)
        return parse_web_page(res.text, u)

    def _save_batch(self, u, posts, run_id, now):
        new = 0
        with self.store.batch():          # یک تراکنش برای هر صفحه (۲۰ پست)
            for p in posts:
                st = save_post(self.store, u, p, run_id)
                if st in ("new", "edited"):
                    new += st == "new"
                    _to_pipeline(self.store, self.cfg, u, p, now)
        return new

    def _collect_web(self, ch, mode, max_pages, run_id):
        u, now = ch["username"], utcnow()
        st = dict(ch)
        pages = new = 0
        # ---- فاز ۱: به‌روزرسانی (از جدیدترین به پایین)
        before = st["upd_cursor"]
        upd_hi = st["upd_hi"]
        while pages < max_pages and not self.stop.is_set():
            title, posts, has = self._page(u, before)
            pages += 1
            if not posts:
                if pages == 1 and not has and before is None:
                    self._status(u, "no_web_preview", "کانال پیش‌نمایش وب ندارد؛ روش API لازم است")
                    return {"channel": u, "status": "no_web_preview"}
                break
            if title:
                self.store.x("UPDATE telegram_channels SET title=? WHERE username=?", (title, u))
            new += self._save_batch(u, posts, run_id, now)
            ids = [p["msg_id"] for p in posts]
            upd_hi = max(upd_hi or 0, max(ids))
            if st["max_id"] is None:            # اولین اجرا: این صفحه نقطه شروع پیوسته است
                st["max_id"], st["min_id"] = max(ids), min(ids)
                self.store.x("UPDATE telegram_channels SET max_id=?, min_id=?, upd_hi=NULL, upd_cursor=NULL WHERE username=?",
                             (st["max_id"], st["min_id"], u))
                upd_hi = None
                break
            if min(ids) <= st["max_id"] + 1:     # به بازه پیوسته قبلی رسیدیم
                st["max_id"] = max(st["max_id"], upd_hi)
                self.store.x("UPDATE telegram_channels SET max_id=?, upd_hi=NULL, upd_cursor=NULL WHERE username=?",
                             (st["max_id"], u))
                upd_hi = None
                break
            before = min(ids)                    # نقطه توقف به‌روزرسانی نیمه‌کاره
            self.store.x("UPDATE telegram_channels SET upd_hi=?, upd_cursor=? WHERE username=?", (upd_hi, before, u))
        # ---- فاز ۲: استخراج کامل (از min_id به سمت اولین پست)
        if mode == "full" and not st["reached_start"]:
            before = st["min_id"]
            while pages < max_pages and not self.stop.is_set() and before and before > 1:
                _, posts, _ = self._page(u, before)
                pages += 1
                posts = [p for p in posts if p["msg_id"] < before]
                if not posts:
                    st["reached_start"] = 1
                    break
                new += self._save_batch(u, posts, run_id, now)
                before = min(p["msg_id"] for p in posts)
                st["min_id"] = before
                self.store.x("UPDATE telegram_channels SET min_id=? WHERE username=?", (before, u))
            if before is not None and before <= 1:
                st["reached_start"] = 1
            self.store.x("UPDATE telegram_channels SET reached_start=? WHERE username=?", (st["reached_start"], u))
        status = "ok" if upd_hi is None else "partial_update"
        if self.stop.is_set():
            status = "stopped"
        self.store.x("UPDATE telegram_channels SET status=?, last_error=NULL, last_update_at=?, last_run_new=? "
                     "WHERE username=?", (status, iso(utcnow()), new, u))
        _refresh_channel_stats(self.store, u)
        return {"channel": u, "status": status, "pages": pages, "new": new, "max_id": st["max_id"],
                "min_id": st["min_id"], "reached_start": bool(st["reached_start"])}


# ---------------------------------------------------------------- API تلگرام (Telethon)
class TelethonAPI:
    """نیازمند: pip install telethon ، api_id/api_hash از my.telegram.org و ورود یک‌باره با فرمان tg-login.
    عضویت در لینک دعوت فقط وقتی allow_join_invites=true باشد انجام می‌شود (حساب را تغییر می‌دهد)."""

    def __init__(self, cfg):
        self.cfg = cfg["telegram"]
        self.ocr_cfg = cfg.get("ocr") or {}
        self.client = None
        try:
            from telethon.sync import TelegramClient  # noqa
            self._tc = TelegramClient
        except ImportError:
            self._tc = None

    def ready(self):
        if not self._tc or not self.cfg.get("api_id") or not self.cfg.get("api_hash"):
            return False
        if self.client is None:
            proxy = None
            if self.cfg.get("proxy"):
                m = re.match(r"(socks5|http)://(?:([^:@]+):([^@]+)@)?([^:]+):(\d+)", self.cfg["proxy"])
                if m:
                    proxy = (m.group(1), m.group(4), int(m.group(5)), True, m.group(2), m.group(3))
            self.client = self._tc(self.cfg["session"], int(self.cfg["api_id"]), self.cfg["api_hash"], proxy=proxy)
            self.client.connect()
        return self.client.is_user_authorized()

    def login(self):
        self.ready()
        self.client.start()
        return self.client.is_user_authorized()

    def _entity(self, ch):
        from telethon.tl.functions.messages import ImportChatInviteRequest, CheckChatInviteRequest
        if ch["kind"] == "invite":
            h = ch["username"].lstrip("+")
            info = self.client(CheckChatInviteRequest(h))
            if getattr(info, "chat", None):
                return info.chat
            if not self.cfg.get("allow_join_invites"):
                raise PermissionError("عضویت در لینک دعوت مجاز نشده است (allow_join_invites=false)")
            return self.client(ImportChatInviteRequest(h)).chats[0]
        return self.client.get_entity(ch["username"])

    def _photo(self, m):
        """تصویر پیام (فقط عکس، حداکثر ۳ مگابایت) برای OCR؛ خطا = بدون تصویر."""
        if not getattr(m, "photo", None) or not self.ocr_cfg.get("archive_images", True):
            return None
        try:
            data = self.client.download_media(m, file=bytes)
            return data if data and len(data) <= 3_000_000 else None
        except Exception:
            return None

    def collect(self, col, ch, mode, run_id):
        from telethon.errors import FloodWaitError
        import time
        u, st, now, new = ch["username"], dict(ch), utcnow(), 0
        ent = self._entity(ch)

        def conv(m):
            fwd = None
            if m.fwd_from:
                fwd = getattr(m.fwd_from, "from_name", None) or str(getattr(m.fwd_from, "from_id", "") or "")
            return {"msg_id": m.id, "date": iso(m.date), "text": m.message or "", "views": m.views,
                    "forwarded_from": fwd, "author": m.post_author, "reply_to": m.reply_to_msg_id,
                    "edited": bool(m.edit_date), "edit_date": iso(m.edit_date) if m.edit_date else None,
                    "media": re.sub(r"^.*\.|'>$", "", str(type(m.media))) if m.media else "", "links": "",
                    "hashtags": ",".join(sorted(set(re.findall(r"#[\w\u200c]+", m.message or "")))),
                    "photo_bytes": self._photo(m)}
        try:
            batch = [conv(m) for m in self.client.iter_messages(ent, min_id=st["max_id"] or 0,
                                                                  limit=None if st["max_id"] else 200)]
            new += col._save_batch(u, batch, run_id, now)
            if batch:
                st["max_id"] = max([st["max_id"] or 0] + [b["msg_id"] for b in batch])
                st["min_id"] = st["min_id"] or min(b["msg_id"] for b in batch)
            if mode == "full" and not st["reached_start"]:
                chunk = []
                for m in self.client.iter_messages(ent, offset_id=st["min_id"] or 0):
                    chunk.append(conv(m))
                    if len(chunk) >= 100:
                        new += col._save_batch(u, chunk, run_id, now)
                        st["min_id"] = min(c["msg_id"] for c in chunk)
                        col.store.x("UPDATE telegram_channels SET min_id=? WHERE username=?", (st["min_id"], u))
                        chunk = []
                    if col.stop.is_set():
                        break
                if chunk:
                    new += col._save_batch(u, chunk, run_id, now)
                    st["min_id"] = min(c["msg_id"] for c in chunk)
                if not col.stop.is_set():
                    st["reached_start"] = 1
        except FloodWaitError as e:
            col._status(u, "flood_wait", f"محدودیت FloodWait تلگرام: {e.seconds} ثانیه صبر لازم است")
            time.sleep(min(e.seconds, 120))
        col.store.x("UPDATE telegram_channels SET max_id=?, min_id=?, reached_start=?, status='ok', "
                    "last_update_at=?, last_run_new=? WHERE username=?",
                    (st["max_id"], st["min_id"], st["reached_start"], iso(utcnow()), new, u))
        _refresh_channel_stats(col.store, u)
        return {"channel": u, "status": "ok", "new": new, "method": "api"}


# ---------------------------------------------------------------- خروجی JSON تلگرام دسکتاپ (۱۵-۲)
def _flatten_text(t):
    if isinstance(t, str):
        return t
    return "".join(x if isinstance(x, str) else x.get("text", "") for x in (t or []))


def import_desktop_export(store, cfg, path, channel=None):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    u = (channel or data.get("name") or f"export_{data.get('id', '')}").replace(" ", "_").lower()
    store.x("INSERT OR IGNORE INTO telegram_channels(username, ref, kind, status, title) VALUES(?,?,?,?,?)",
            (u, path, "export", "imported", data.get("name")))
    run_id, n, now = iso(utcnow()), 0, utcnow()
    for m in data.get("messages", []):
        if m.get("type") != "message":
            continue
        d = parse_iso(m.get("date_unixtime") and int(m["date_unixtime"])) or parse_iso(m.get("date"))
        p = {"msg_id": int(m["id"]), "date": iso(d), "text": _flatten_text(m.get("text")),
             "forwarded_from": m.get("forwarded_from"), "author": m.get("from") or m.get("author"),
             "reply_to": m.get("reply_to_message_id"), "edited": bool(m.get("edited")), "edit_date": m.get("edited"),
             "media": m.get("media_type") or ("photo" if m.get("photo") else ""), "links": "", "hashtags": ""}
        if save_post(store, u, p, run_id) == "new":
            n += 1
            _to_pipeline(store, cfg, u, p, now)
    ids = [r["msg_id"] for r in store.q("SELECT msg_id FROM telegram_posts WHERE channel=?", (u,))]
    if ids:
        store.x("UPDATE telegram_channels SET max_id=?, min_id=? WHERE username=?", (max(ids), min(ids), u))
    _refresh_channel_stats(store, u)
    return {"channel": u, "imported": n}
