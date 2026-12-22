"""بات بله/تلگرام برای کار روزانه بدون باز کردن رابط وب (v2.6.2).

  • اتصال حساب: کد یکبار مصرف ۶ رقمی (۱۰ دقیقه) از صفحه /my یا فرمان bot-link-code → در بات: /link 123456
    اقدامها با نام کاربری همان حساب ثبت میشوند (ممیزی معتبر)؛ کاربر غیرفعال یا بدون اتصال هیچ کاری نمیتواند بکند.
  • دکمه زیر هر هشدار و هر کارت صف: ✅ واقعی · 🔁 واسطه · 📵 جواب نداد · ⌛ منقضی · 🏆 قرارداد · ❌ جعلی (با تأیید دوم،
    چون شماره را مسدود میکند) · 🙋 برداشتم · ⏰ پیگیری فردا ۱۰ · 📝 یادداشت (پیام بعدی شما) · 👤 پروفایل تماس.
    callback_data امضای HMAC کوتاه دارد؛ دادهای که سامانه نساخته پذیرفته نمیشود.
  • فرمانها (گفتوگوی خصوصی): /queue صف من · /stats زمان پاسخ · /contact 0912… · /block 0912… دلیل · /ocr کارت تصویری
    بعدی برای رونویسی · /unlink · /help
  • یادآور: پیگیری سررسیدشده هر کارشناس با دکمهها به گفتوگوی خودش فرستاده میشود.
روش دریافت: long polling (getUpdates) — نشانی عمومی و webhook لازم نیست؛ بله از داخل ایران، تلگرام از گره بیرون.
"""
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import timedelta

from .alerts import AlertError, http_post_json, format_alert
from .util import utcnow, iso, parse_iso, jload, to_tehran, TEHRAN

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_links(platform TEXT, user_id TEXT, chat_id TEXT, username TEXT, linked_at TEXT,
  PRIMARY KEY(platform, user_id));
CREATE TABLE IF NOT EXISTS bot_codes(code TEXT PRIMARY KEY, username TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS bot_pending(platform TEXT, user_id TEXT, action TEXT, ref TEXT, at TEXT,
  PRIMARY KEY(platform, user_id));
CREATE TABLE IF NOT EXISTS bot_reminders(opp_id TEXT, followup_at TEXT, sent_at TEXT, PRIMARY KEY(opp_id, followup_at));
"""
BASES = {"telegram": "https://api.telegram.org/bot{token}/", "bale": "https://tapi.bale.ai/bot{token}/"}
LABEL_ACT = {"v": ("VALID_CURRENT", "✅ واقعی و جاری"), "b": ("BROKER", "🔁 بار واقعی از واسطه"),
             "u": ("UNREACHABLE", "📵 جواب نداد"), "x": ("VALID_EXPIRED", "⌛ منقضی"), "w": ("WON", "🏆 قرارداد")}
HELP = ("فرمانها:\n/queue صف کار من (۵ مورد اول با دکمه) · /queue d بار داخلی\n/stats زمان پاسخ و پیگیریهای عقبافتاده\n"
        "/contact 0912… پروفایل یک شماره\n/block 0912… دلیل — مسدود کردن شماره\n/ocr کارت تصویری بعدی برای رونویسی\n"
        "/unlink قطع اتصال\nزیر هر کارت فرصت دکمههای برچسب، برداشتن، پیگیری و یادداشت هست.")


# ---------------------------------------------------------------- API
class BotAPI:
    def __init__(self, platform, token, proxy=None, transport=None, timeout=40):
        self.platform, self.token, self.proxy, self.transport, self.timeout = platform, token, proxy, transport, timeout
        self.base = BASES[platform].replace("{token}", token or "")

    def call(self, method, **payload):
        if self.transport:
            return self.transport(method, payload)
        st, body = http_post_json(self.base + method, payload, proxy=self.proxy, timeout=self.timeout)
        j = json.loads(body or "{}")
        if not j.get("ok"):
            raise AlertError(f"{self.platform}.{method}: {j.get('description') or body[:200]}")
        return j.get("result")


    def send_photo(self, chat_id, data, caption=""):
        """sendPhoto با multipart (تصویر از بایگانی خود سامانه؛ نشانی CDN لازم نیست)."""
        if self.transport:
            return self.transport("sendPhoto", {"chat_id": chat_id, "caption": caption[:1000], "photo_bytes": len(data)})
        import urllib.request
        bnd = "----fmvp" + secrets.token_hex(8)
        parts = []
        for k, v in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
            parts.append(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
        parts.append(f"--{bnd}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"card.jpg\"\r\n"
                     f"Content-Type: image/jpeg\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{bnd}--\r\n".encode())
        op = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})]
                                           if self.proxy else []))
        req = urllib.request.Request(self.base + "sendPhoto", data=b"".join(parts),
                                     headers={"Content-Type": "multipart/form-data; boundary=" + bnd})
        try:
            with op.open(req, timeout=self.timeout) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
        except Exception as ex:
            raise AlertError(f"{self.platform}.sendPhoto: {ex}")
        if not j.get("ok"):
            raise AlertError(f"{self.platform}.sendPhoto: {j.get('description')}")
        return j.get("result")


def apis_from_cfg(cfg, transport=None):
    out = []
    a = cfg["alerts"]
    for pf in (cfg.get("bot") or {}).get("platforms", ["bale"]):
        tok = (a.get(pf) or {}).get("token")
        if tok:
            out.append(BotAPI(pf, tok, (a.get(pf) or {}).get("proxy") or None, transport=transport))
    return out


# ---------------------------------------------------------------- امضا و دکمه
def _secret(store):
    s = store.get_meta("bot_secret")
    if not s:
        s = secrets.token_hex(16)
        store.set_meta("bot_secret", s)
    return s


def sign(store, act, ref):
    return hmac.new(_secret(store).encode(), f"{act}|{ref}".encode(), hashlib.sha256).hexdigest()[:10]


def cb(store, act, opp_id):
    ref = opp_id[4:] if opp_id.startswith("OPP-") else opp_id
    return f"{act}|{ref}|{sign(store, act, ref)}"


def keyboard(store, opp_id, confirm_fake=False):
    B = lambda t, a: {"text": t, "callback_data": cb(store, a, opp_id)}
    if confirm_fake:
        return {"inline_keyboard": [[B("⚠️ بله، جعلی است (شماره مسدود میشود)", "cf")], [B("انصراف", "ca")]]}
    return {"inline_keyboard": [[B(LABEL_ACT["v"][1], "v"), B(LABEL_ACT["b"][1], "b")],
                                [B(LABEL_ACT["u"][1], "u"), B(LABEL_ACT["x"][1], "x"), B(LABEL_ACT["w"][1], "w")],
                                [B("❌ جعلی", "f"), B("🙋 برداشتم", "t"), B("⏰ فردا ۱۰", "fu")],
                                [B("📝 یادداشت", "n"), B("👤 تماس", "c")]]}


def make_code(store, username, minutes=10):
    code = f"{secrets.randbelow(900000) + 100000}"
    store.x("DELETE FROM bot_codes WHERE expires_at<?", (iso(utcnow()),))
    store.x("INSERT OR REPLACE INTO bot_codes VALUES(?,?,?)", (code, username, iso(utcnow() + timedelta(minutes=minutes))))
    store.audit(username, "bot_code", {})
    return code


def tomorrow_10(now=None):
    t = to_tehran(now or utcnow())
    return (t + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0).astimezone(TEHRAN).isoformat()


def short_card(o):
    from .lanes import corridor_of
    f = jload(o["fields_json"], {}) or {}
    v = lambda k, sub=None: (((f.get(k) or {}).get("value") or {}).get(sub) if sub else (f.get(k) or {}).get("value"))
    rt = v("route_text") or {}
    veh = v("vehicle") or {}
    tons = (v("quantity") or {}).get("tons") or (("~" + str((v("quantity_est") or {}).get("tons"))) if v("quantity_est") else "؟")
    cp = v("cargo_profile") or {}
    lines = [f"{'🌍' if o.get('international') == 1 else '🚚'} {v('origin', 'name') or rt.get('origin') or '؟'} → "
             f"{v('destination', 'name') or rt.get('destination') or '؟'}  ({corridor_of(f)})",
             f"خودرو: {veh.get('label', '؟')}{' یخچالدار' if veh.get('reefer') else ''} · تن: {tons} · "
             f"کالا: {v('commodity', 'name') or v('cargo_text') or cp.get('name') or '؟'}",
             f"امتیاز {o['score']:.3f} · P={o['p_valid']:.2f} · تلفن آگهی: {'، '.join((v('contact') or {}).get('phones', [])) or '—'}"]
    if cp.get("hazardous") == "yes":
        lines.append("⚠️ کالای خطرناک: " + (cp.get("documents") or "")[:120])
    rf = jload(o.get("risk_flags_json"), []) or []
    if rf:
        lines.append("🚩 " + "؛ ".join(m for _, m in rf)[:200])
    lines.append(o["opp_id"])
    return "\n".join(lines)


# ---------------------------------------------------------------- بات
class BotApp:
    def __init__(self, store, cfg, api):
        self.store, self.cfg, self.api, self.pf = store, cfg, api, api.platform

    # ------------------------------------------ هویت
    def user_of(self, uid):
        ln = self.store.one("SELECT * FROM bot_links WHERE platform=? AND user_id=?", (self.pf, str(uid)))
        if not ln:
            return None
        role = (self.cfg.get("bot") or {}).get("default_role", "reviewer")
        if (self.cfg.get("web") or {}).get("auth"):
            u = self.store.one("SELECT role, active FROM users WHERE username=?", (ln["username"],))
            if not u or not u["active"]:
                return None
            role = u["role"]
        return {"username": ln["username"], "role": role, "chat_id": ln["chat_id"]}

    def _can(self, u, need="reviewer"):
        from .auth import Auth
        return Auth.allowed(u["role"], need)

    def say(self, chat_id, text, markup=None):
        p = {"chat_id": chat_id, "text": text[:4000]}
        if markup:
            p["reply_markup"] = markup
        return self.api.call("sendMessage", **p)

    # ------------------------------------------ دریافت
    def poll_once(self, timeout=None):
        key = "bot_offset_" + self.pf
        off = int(self.store.get_meta(key) or 0)
        t = (self.cfg.get("bot") or {}).get("poll_timeout_s", 25) if timeout is None else timeout
        ups = self.api.call("getUpdates", offset=off + 1, timeout=t, allowed_updates=["message", "callback_query"]) or []
        for u in ups:
            try:
                self.handle(u)
            except Exception as ex:          # یک پیام خراب نباید بات را متوقف کند
                self.store.audit("bot", "bot_error", {"platform": self.pf, "error": str(ex)[:300]})
            finally:
                off = max(off, int(u.get("update_id", 0)))
                self.store.set_meta(key, str(off))
        return len(ups)

    def handle(self, u):
        if u.get("callback_query"):
            return self.on_callback(u["callback_query"])
        if u.get("message"):
            return self.on_message(u["message"])

    # ------------------------------------------ پیام
    def on_message(self, m):
        chat, frm = m.get("chat") or {}, m.get("from") or {}
        cid, uid = chat.get("id"), str(frm.get("id"))
        text = (m.get("text") or "").strip()
        if chat.get("type") not in (None, "private"):
            return None                                   # فرمانها فقط در گفتوگوی خصوصی
        cmd, _, arg = text.partition(" ")
        cmd = cmd.split("@")[0].lower()
        if cmd in ("/start", "/help"):
            u = self.user_of(uid)
            return self.say(cid, ("سلام " + u["username"] + "\n" + HELP) if u else
                            "برای استفاده، از صفحه «صف کار من» در سامانه کد اتصال بگیرید و بفرستید:\n/link 123456")
        if cmd == "/link":
            return self._link(cid, uid, arg.strip())
        u = self.user_of(uid)
        if not u:
            return self.say(cid, "حساب شما وصل نیست. کد اتصال را از سامانه بگیرید: /link 123456")
        if cmd == "/unlink":
            self.store.x("DELETE FROM bot_links WHERE platform=? AND user_id=?", (self.pf, uid))
            self.store.audit(u["username"], "bot_unlink", {"platform": self.pf})
            return self.say(cid, "اتصال قطع شد.")
        pend = self.store.one("SELECT * FROM bot_pending WHERE platform=? AND user_id=?", (self.pf, uid))
        if pend and not text.startswith("/"):
            return self._pending(cid, uid, u, pend, text)
        if cmd in ("/queue", "/صف"):
            return self._queue(cid, u, kind="domestic" if arg.strip() in ("d", "داخلی", "domestic") else "demand")
        if cmd == "/stats":
            from .crm import response_stats
            r = response_stats(self.store)
            return self.say(cid, f"۷ روز اخیر: {r['opportunities']} فرصت · اقدامشده {r['actioned']} · بیاقدام {r['untouched']}\n"
                                 f"میانه زمان پاسخ: {r['median_response_h'] if r['median_response_h'] is not None else '—'} ساعت\n"
                                 f"پیگیری عقبافتاده: {r['overdue_followups']}")
        if cmd == "/contact":
            return self._contact(cid, arg.strip())
        if cmd == "/block":
            if not self._can(u):
                return self.say(cid, "این عمل برای نقش شما مجاز نیست.")
            ph, _, why = arg.strip().partition(" ")
            key = _e164(ph)
            if not key:
                return self.say(cid, "شماره نامعتبر است. نمونه: /block 09121234567 دلیل")
            from .crm import set_contact
            set_contact(self.store, key, u["username"], blocked=1, block_reason=(why or "مسدود از بات").strip())
            return self.say(cid, f"شماره {key} مسدود شد؛ آگهیهای آن پرچم خطر میگیرند.")
        if cmd == "/ocr":
            return self._ocr_next(cid, uid, u)
        return self.say(cid, HELP)

    def _link(self, cid, uid, code):
        r = self.store.one("SELECT * FROM bot_codes WHERE code=?", (code,))
        if not r or parse_iso(r["expires_at"]) < utcnow():
            self.store.audit("bot", "bot_link_failed", {"platform": self.pf, "user_id": uid})
            return self.say(cid, "کد نامعتبر یا منقضی است.")
        self.store.x("DELETE FROM bot_codes WHERE code=?", (code,))
        self.store.upsert("bot_links", {"platform": self.pf, "user_id": uid, "chat_id": str(cid), "username": r["username"],
                                        "linked_at": iso(utcnow())}, ("platform", "user_id"))
        self.store.audit(r["username"], "bot_link", {"platform": self.pf, "user_id": uid})
        return self.say(cid, f"حساب «{r['username']}» وصل شد.\n" + HELP)

    def _queue(self, cid, u, n=5, kind="demand"):
        from .crm import worklist
        rows = [r for r in worklist(self.store, self.cfg, user=u["username"], kind=kind)
                if r["assignee"] in (u["username"], None)][:n]
        if not rows:
            return self.say(cid, "صف شما خالی است.")
        for o in rows:
            head = ("⏰ پیگیری سررسیده: " + (o["followup_note"] or "") + "\n") if o["overdue"] else ""
            self.say(cid, head + short_card(o) + f"\n⌛ {o['hours_left']} ساعت باقی", keyboard(self.store, o["opp_id"]))
        return len(rows)

    def _contact(self, cid, ph):
        from .crm import profiles
        key = _e164(ph)
        p = profiles(self.store, days=365, key=key) if key else []
        if not p:
            return self.say(cid, "سابقهای برای این شماره نیست.")
        p = p[0]
        rec = "؛ ".join(f"{r['route']} هر ~{r['median_gap_days']} روز، بعدی {r['next_expected']}" for r in p["recurring"][:3])
        return self.say(cid, f"👤 {p['name'] or key} ({p['role']})\n{p['posts']} آگهی · {p['routes_n']} مسیر · بینالمللی {p['intl']}"
                             f"\nمسیرهای اصلی: {'، '.join(a for a, _ in p['top_routes'][:4])}"
                             + (f"\nتکرارشونده: {rec}" if rec else "") + ("\n⛔ مسدود: " + (p['block_reason'] or '') if p["blocked"] else ""))

    def _pending(self, cid, uid, u, pend, text):
        self.store.x("DELETE FROM bot_pending WHERE platform=? AND user_id=?", (self.pf, uid))
        if pend["action"] == "note":
            from .crm import add_note
            add_note(self.store, pend["ref"], text, u["username"])
            return self.say(cid, "📝 یادداشت ثبت شد: " + pend["ref"])
        if pend["action"] == "ocr":
            from .ocr import submit_review
            f = _parse_card_reply(text)
            try:
                cidd = submit_review(self.store, self.cfg, pend["ref"], f, u["username"])
            except ValueError as ex:
                return self.say(cid, "ثبت نشد: " + str(ex) + "\nقالب: مبدا: … / مقصد: … / نوع بار: … / ناوگان: …")
            from .pipeline import process
            process(self.store, self.cfg, actor=u["username"])
            return self.say(cid, "✅ رونویسی ثبت شد (" + cidd + "). برای کارت بعدی: /ocr")
        return None

    def _ocr_next(self, cid, uid, u):
        from .ocr import queue, image_bytes
        if not self._can(u):
            return self.say(cid, "این عمل برای نقش شما مجاز نیست.")
        q = [r for r in queue(self.store, 20) if r["photo_sha"]]
        if not q:
            return self.say(cid, "کارت تصویری در صف رونویسی نیست.")
        r = q[0]
        guess = "\n".join(f"{k}: {v}" for k, v in r["ocr"].items()) or "مبدا: \nمقصد: \nنوع بار: \nناوگان: "
        self.store.upsert("bot_pending", {"platform": self.pf, "user_id": uid, "action": "ocr", "ref": r["evidence_id"],
                                          "at": iso(utcnow())}, ("platform", "user_id"))
        data = image_bytes(self.store, r["photo_sha"])
        cap = "این کارت را رونویسی کنید و در یک پیام بفرستید (هر خط «برچسب: مقدار»):\n" + guess
        if data and hasattr(self.api, "send_photo"):
            return self.api.send_photo(cid, data, cap)
        return self.say(cid, cap + "\n(تصویر در سامانه: /ocr)")

    # ------------------------------------------ دکمه
    def on_callback(self, q):
        frm, msg = q.get("from") or {}, q.get("message") or {}
        data = q.get("data") or ""
        parts = data.split("|")
        ans = lambda t: self.api.call("answerCallbackQuery", callback_query_id=q["id"], text=t[:190])
        if len(parts) != 3 or not hmac.compare_digest(parts[2], sign(self.store, parts[0], parts[1])):
            self.store.audit("bot", "bot_bad_signature", {"platform": self.pf, "user_id": str(frm.get("id"))})
            return ans("دکمه نامعتبر است.")
        act, ref = parts[0], parts[1]
        opp_id = "OPP-" + ref
        u = self.user_of(frm.get("id"))
        if not u:
            return ans("اول حساب خود را وصل کنید: /link کد")
        if act != "c" and not self._can(u):
            return ans("این عمل برای نقش شما مجاز نیست.")
        o = self.store.one("SELECT * FROM opportunities WHERE opp_id=?", (opp_id,))
        if not o:
            return ans("فرصت پیدا نشد.")
        cid, mid = (msg.get("chat") or {}).get("id"), msg.get("message_id")
        note = None
        if act in LABEL_ACT:
            self._label(opp_id, LABEL_ACT[act][0], u["username"])
            note = LABEL_ACT[act][1]
        elif act == "f":
            self._edit(cid, mid, msg.get("text"), keyboard(self.store, opp_id, confirm_fake=True))
            return ans("مطمئنید؟ شماره آگهی مسدود میشود.")
        elif act == "cf":
            self._label(opp_id, "FAKE", u["username"])
            note = "❌ جعلی (شماره مسدود شد)"
        elif act == "ca":
            self._edit(cid, mid, msg.get("text"), keyboard(self.store, opp_id))
            return ans("لغو شد.")
        elif act == "t":
            from .crm import assign
            assign(self.store, opp_id, u["username"], u["username"])
            note = "🙋 برداشته شد"
        elif act == "fu":
            from .crm import followup
            when = tomorrow_10()
            followup(self.store, opp_id, when, "از بات", u["username"])
            note = "⏰ پیگیری فردا ۱۰:۰۰"
        elif act == "n":
            self.store.upsert("bot_pending", {"platform": self.pf, "user_id": str(frm.get("id")), "action": "note",
                                              "ref": opp_id, "at": iso(utcnow())}, ("platform", "user_id"))
            ans("یادداشت را در پیام بعدی بفرستید.")
            return self.say(u["chat_id"], f"📝 یادداشت برای {opp_id} را بنویسید:")
        elif act == "c":
            ph = ((((jload(o["fields_json"], {}) or {}).get("contact") or {}).get("value") or {}).get("phones") or [None])[0]
            ans("پروفایل تماس فرستاده شد." if ph else "تلفنی در آگهی نیست.")
            return self._contact(u["chat_id"], ph) if ph else None
        else:
            return ans("ناشناخته.")
        stamp = to_tehran(utcnow()).strftime("%H:%M")
        self._edit(cid, mid, (msg.get("text") or "") + f"\n— {note} · {u['username']} {stamp}",
                   None if act in LABEL_ACT or act == "cf" else keyboard(self.store, opp_id))
        return ans(note + " ثبت شد")

    def _label(self, opp_id, label, who):
        from .feedback import apply_label
        from .pipeline import process
        apply_label(self.store, opp_id, label, who, "از بات " + self.pf)
        process(self.store, self.cfg, rescore_only=True, actor=who)

    def _edit(self, cid, mid, text, markup):
        if cid is None or mid is None:
            return
        p = {"chat_id": cid, "message_id": mid, "text": (text or "")[:4000]}
        if markup:
            p["reply_markup"] = markup
        try:
            self.api.call("editMessageText", **p)
        except AlertError:          # پیام قدیمی/غیرقابل ویرایش → پیام تازه
            self.say(cid, p["text"], markup)

    # ------------------------------------------ یادآور
    def remind(self, now=None):
        now = now or utcnow()
        n = 0
        for a in self.store.q("SELECT a.*, l.chat_id FROM assignments a JOIN bot_links l ON l.username=a.assignee AND "
                              "l.platform=? WHERE a.done=0 AND a.followup_at IS NOT NULL AND a.followup_at<=?",
                              (self.pf, iso(now))):
            if self.store.one("SELECT 1 FROM bot_reminders WHERE opp_id=? AND followup_at=?", (a["opp_id"], a["followup_at"])):
                continue
            o = self.store.one("SELECT * FROM opportunities WHERE opp_id=?", (a["opp_id"],))
            if not o:
                continue
            try:
                self.say(a["chat_id"], "⏰ پیگیری: " + (a["followup_note"] or "") + "\n" + short_card(o), keyboard(self.store, o["opp_id"]))
                self.store.x("INSERT OR IGNORE INTO bot_reminders VALUES(?,?,?)", (a["opp_id"], a["followup_at"], iso(now)))
                n += 1
            except AlertError as ex:
                self.store.audit("bot", "bot_remind_error", {"opp_id": a["opp_id"], "error": str(ex)[:200]})
        return n


def _e164(ph):
    from .extract import e164
    try:
        return e164(ph) if ph else None
    except Exception:
        return None


def _parse_card_reply(text):
    from .ocr import parse_page
    return parse_page(text)


def run_bots(store, cfg, once=False, stop=None, transport=None):
    """long polling همه پلتفرمهای فعال + یادآور هر ۶۰ ثانیه. once=True برای cron/آزمون."""
    apps = [BotApp(store, cfg, api) for api in apis_from_cfg(cfg, transport)]
    if not apps:
        return {"status": "no_bot_token"}
    last = 0.0
    while True:
        for b in apps:
            try:
                b.poll_once(0 if once else None)
            except AlertError as ex:
                store.audit("bot", "bot_poll_error", {"platform": b.pf, "error": str(ex)[:200]})
                if not once:
                    time.sleep(5)
        if (cfg.get("bot") or {}).get("remind_followups", True) and time.time() - last >= 60:
            last = time.time()
            for b in apps:
                b.remind()
        if once or (stop is not None and stop.is_set()):
            return {"status": "ok", "platforms": [b.pf for b in apps]}
