"""بخش ۲۰-۱۰: هشدار خودکار فرصت‌های تازه — ربات تلگرام (با پراکسی اختیاری)، ربات بله، ایمیل SMTP، وب‌هوک امضاشده.

پیش‌فرض خاموش. قواعد: حداقل امتیاز، مسیرهای مجاز، فقط مسیرهای ایران، حداکثر عمر، سقف هر دور، ساعت سکوت تهران،
هشدار دوم «تأیید شد» هنگام رفتن فرصت به مسیر مستقیم. جدول alerts_sent از ارسال تکراری جلوگیری می‌کند.
"""
import hashlib
import hmac
import json
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from email.mime.text import MIMEText

from .util import utcnow, iso, parse_iso, to_tehran, jload, jalali_date_str, tehran_time_str

MODE_FA = {"road": "جاده‌ای", "rail": "ریلی", "sea": "دریایی", "air": "هوایی", "multimodal": "ترکیبی"}


class AlertError(Exception):
    pass


def mask(secret: str) -> str:
    s = secret or ""
    return "" if not s else (s[:4] + "…" + s[-2:] if len(s) > 8 else "••••")


def explain_http_error(code, body=""):
    b = (body or "").lower()
    if code == 401 or "unauthorized" in b:
        return "توکن ربات نادرست است؛ توکن را دوباره از BotFather یا پنل بله کپی کنید."
    if code == 400 and "chat not found" in b:
        return "گفتگو پیدا نشد؛ chat_id را بررسی کنید و ربات را به کانال/گروه اضافه کنید."
    if code == 403:
        return "ربات اجازه ارسال ندارد؛ ربات را مدیر کانال کنید یا گفتگو را با /start شروع کنید."
    if code == 429:
        return "محدودیت نرخ ارسال؛ در دور بعد دوباره تلاش می‌شود."
    return f"خطای HTTP {code}: {body[:200]}"


def http_post_json(url, payload, headers=None, proxy=None, timeout=20, opener=None):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json; charset=utf-8"}
    h.update(headers or {})
    if opener is None:
        opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({"http": proxy, "https": proxy})]
                                               if proxy else []))
    try:
        with opener.open(urllib.request.Request(url, data=data, headers=h, method="POST"), timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise AlertError(explain_http_error(e.code, e.read().decode("utf-8", "replace") if e.fp else ""))
    except (urllib.error.URLError, OSError) as e:
        raise AlertError(f"اتصال برقرار نشد ({e}); اینترنت/پراکسی را بررسی کنید (تلگرام در ایران فیلتر است).")


class BotSender:
    base = "https://api.telegram.org/bot{token}/sendMessage"
    name = "telegram"

    def __init__(self, token, chat_id, proxy=None, opener=None):
        self.token, self.chat_id, self.proxy, self.opener = token, chat_id, proxy, opener

    def send(self, text, opp=None):
        payload = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        if opp and opp.get("reply_markup"):          # v2.6.2: دکمههای برچسب/پیگیری زیر هشدار
            payload["reply_markup"] = opp["reply_markup"]
        st, body = http_post_json(self.base.replace("{token}", self.token), payload, proxy=self.proxy, opener=self.opener)
        if '"ok":false' in body.replace(" ", ""):
            raise AlertError(explain_http_error(400, body))
        return True


class BaleSender(BotSender):
    base = "https://tapi.bale.ai/bot{token}/sendMessage"   # در دسترس از داخل ایران
    name = "bale"


class WebhookSender:
    name = "webhook"

    def __init__(self, url, secret, opener=None):
        self.url, self.secret, self.opener = url, secret or "", opener

    def sign(self, body: bytes) -> str:
        return "sha256=" + hmac.new(self.secret.encode(), body, hashlib.sha256).hexdigest()

    def send(self, text, opp=None):
        payload = {"event": "opportunity", "text": text, "opportunity": opp, "sent_at": iso(utcnow())}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        http_post_json(self.url, payload, headers={"X-FreightMVP-Signature": self.sign(body)}, opener=self.opener)
        return True


class EmailDigest:
    """ایمیل: یک خلاصه در هر دور."""
    name = "email"

    def __init__(self, c, smtp_factory=None):
        self.c, self.items = c, []
        self.smtp_factory = smtp_factory

    def send(self, text, opp=None):
        self.items.append(text)
        return True

    def flush(self):
        if not self.items:
            return 0
        c = self.c
        msg = MIMEText("\n\n――――――――\n\n".join(self.items), "plain", "utf-8")
        msg["Subject"] = f"FreightMVP: {len(self.items)} فرصت تازه حمل"
        msg["From"], msg["To"] = c["sender"] or c["user"], ", ".join(c["to"])
        try:
            if self.smtp_factory:
                s = self.smtp_factory()
            elif c.get("ssl"):
                s = smtplib.SMTP_SSL(c["host"], int(c["port"]), context=ssl.create_default_context(), timeout=30)
            else:
                s = smtplib.SMTP(c["host"], int(c["port"]), timeout=30)
                if c.get("starttls", True):
                    s.starttls(context=ssl.create_default_context())
            if c.get("user"):
                s.login(c["user"], c["password"])
            s.sendmail(msg["From"], c["to"], msg.as_string())
            s.quit()
        except smtplib.SMTPAuthenticationError:
            raise AlertError("نام کاربری یا رمز SMTP نادرست است.")
        except (smtplib.SMTPException, OSError) as e:
            raise AlertError(f"ارسال ایمیل ناموفق: {e}")
        n = len(self.items)
        self.items = []
        return n


def senders_from_cfg(cfg):
    a, out = cfg["alerts"], []
    if a["telegram"]["enabled"] and a["telegram"]["token"]:
        out.append(BotSender(a["telegram"]["token"], a["telegram"]["chat_id"], a["telegram"].get("proxy") or None))
    if a["bale"]["enabled"] and a["bale"]["token"]:
        out.append(BaleSender(a["bale"]["token"], a["bale"]["chat_id"]))
    if a["email"]["enabled"] and a["email"]["host"] and a["email"]["to"]:
        out.append(EmailDigest(a["email"]))
    if a["webhook"]["enabled"] and a["webhook"]["url"]:
        out.append(WebhookSender(a["webhook"]["url"], a["webhook"]["secret"]))
    return out


def in_quiet_hours(now, quiet):
    if not quiet:
        return False
    h = to_tehran(now).hour
    a, b = quiet
    return (a <= h or h < b) if a > b else (a <= h < b)


def format_alert(o, kind="new"):
    f = jload(o["fields_json"], {}) or {}
    v = lambda k, s=None: (((f.get(k) or {}).get("value") or {}).get(s) if s else (f.get(k) or {}).get("value"))
    q = v("quantity") or {}
    head = "✅ تأیید شد" if kind == "confirmed" else ("🟢 فرصت معتبر" if o["route"] == "direct" else "🟡 نیازمند تماس تأییدی")
    phones = "، ".join((v("contact") or {}).get("phones", []))
    lines = [f"{head} | امتیاز {o['score']:.2f} | P={o['p_valid']:.2f}",
             f"مسیر: {v('origin', 'text') or '؟'} ← {v('destination', 'text') or '؟'}",
             f"کالا: {v('commodity', 'name') or '؟'} | مقدار: {q.get('amount', '؟')} {q.get('unit', '')}",
             f"روش حمل: {MODE_FA.get(v('mode'), v('mode') or '؟')}",
             f"صاحب بار: {v('issuer_name') or 'نامشخص'}"]
    if phones:
        lines.append(f"تلفن آگهی: {phones} (پیش از اقدام از شماره رسمی شرکت تأیید شود)")
    lines.append(f"دلیل: {o['explanation']}")
    lines.append(f"شناسه: {o['opp_id']} | {jalali_date_str(o['updated_at'])} {tehran_time_str(o['updated_at'])}")
    return "\n".join(lines)


def run_alerts(store, cfg, now=None, senders=None, force=False):
    a = cfg["alerts"]
    now = parse_iso(now) or utcnow()
    if not a["enabled"] and not force:
        return {"status": "disabled"}
    if in_quiet_hours(now, a.get("quiet_hours")) and not force:
        return {"status": "quiet_hours"}
    senders = senders if senders is not None else senders_from_cfg(cfg)
    if not senders:
        return {"status": "no_channels"}
    rows = store.q("SELECT * FROM opportunities WHERE kind='demand' AND score >= ? AND route IN (%s) "
                   "AND status NOT IN ('expired','fake') ORDER BY score DESC" % ",".join("?" * len(a["routes"])),
                   [a["min_score"]] + list(a["routes"]))
    if a.get("iran_only"):
        rows = [r for r in rows if r["iran_related"]]
    max_age = a.get("max_age_hours", 72) * 3600
    rows = [r for r in rows if (now - (parse_iso(r["created_at"]) or now)).total_seconds() <= max_age]
    sent, errors, budget = 0, [], a.get("max_per_cycle", 15)
    for o in rows:
        if budget <= 0:
            break
        any_sent = False
        for s in senders:
            prior = {r["kind"] for r in store.q("SELECT kind FROM alerts_sent WHERE opp_id=? AND channel=?",
                                                (o["opp_id"], s.name))}
            kind = "new" if "new" not in prior else ("confirmed" if o["route"] == "direct" and "confirmed" not in prior
                                                     and o["status"] == "confirmed" else None)
            if not kind:
                continue
            for attempt in range(3):
                try:
                    meta = {"opp_id": o["opp_id"], "score": o["score"], "route": o["route"]}
                    b = cfg.get("bot") or {}
                    if b.get("enabled") and b.get("buttons_on_alerts", True) and s.name in b.get("platforms", []):
                        from .bot import keyboard
                        meta["reply_markup"] = keyboard(store, o["opp_id"])
                    s.send(format_alert(o, kind), meta)
                    store.x("INSERT OR IGNORE INTO alerts_sent VALUES(?,?,?,?)", (o["opp_id"], s.name, kind, iso(now)))
                    any_sent = True
                    break
                except AlertError as e:
                    if attempt == 2:
                        errors.append({"channel": s.name, "error": str(e)})
                        store.x("INSERT INTO alert_errors(channel,error,at) VALUES(?,?,?)", (s.name, str(e), iso(now)))
                    else:
                        time.sleep(0.5 * (attempt + 1))
        if any_sent:
            sent += 1
            budget -= 1
    for s in senders:
        if isinstance(s, EmailDigest):
            try:
                s.flush()
            except AlertError as e:
                errors.append({"channel": "email", "error": str(e)})
    return {"status": "ok", "sent": sent, "errors": errors}
