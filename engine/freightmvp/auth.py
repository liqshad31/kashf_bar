"""حساب کاربری، نقش و نشست برای استقرار تیمی (v2.6).

مشکل MVP قبلی (server.ts): توکن نشست در خود صفحه اصلی جایگزین می‌شد (__TOKEN__)، پس هر کس نشانی سرویس
عمومی Render را باز می‌کرد توکن کامل مدیریت را می‌گرفت؛ سرور روی 0.0.0.0 بود و هیچ ورود کاربری نداشت.

اینجا:
  • رمز با PBKDF2-HMAC-SHA256 (۲۴۰٬۰۰۰ تکرار، نمک تصادفی ۱۶ بایتی) — فقط کتابخانه استاندارد.
  • نقش‌ها: viewer (مشاهده) < reviewer (برچسب، پردازش، خروجی) < admin (کانال، هشدار، کاربران).
  • نشست: شناسه تصادفی ۳۲ بایتی در کوکی HttpOnly + SameSite=Strict (+Secure پشت TLS)؛ در پایگاه فقط
    هش SHA-256 آن ذخیره می‌شود؛ انقضای مطلق و بی‌کاری؛ توکن CSRF جدا برای هر نشست.
  • قفل حساب: ۵ ورود ناموفق → ۱۵ دقیقه؛ همه ورود/خروج/تغییر نقش در لاگ ممیزی زنجیره‌ای.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from .util import utcnow, iso, parse_iso

ROLES = {"viewer": 1, "reviewer": 2, "admin": 3}
ITER = 240_000
MAX_FAIL, LOCK_MIN = 5, 15

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  username TEXT PRIMARY KEY, pw_hash TEXT, role TEXT, active INTEGER DEFAULT 1, created_at TEXT,
  last_login TEXT, failed_n INTEGER DEFAULT 0, locked_until TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  sid_hash TEXT PRIMARY KEY, username TEXT, csrf TEXT, created_at TEXT, last_seen TEXT, expires_at TEXT, ip TEXT);
"""


def hash_password(pw: str, salt: bytes = None, it: int = ITER) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, it)
    return "pbkdf2_sha256$" + str(it) + "$" + salt.hex() + "$" + dk.hex()


def check_password(pw: str, stored: str) -> bool:
    try:
        algo, it, salt, h = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), h)
    except (ValueError, AttributeError):
        return False


def _sid_hash(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()


class Auth:
    def __init__(self, store, cfg):
        self.store = store
        w = (cfg or {}).get("web") or {}
        self.hours = float(w.get("session_hours", 12))
        self.idle_min = float(w.get("idle_minutes", 120))
        if not store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"):
            with store.lock:
                store.db.executescript(SCHEMA)

    # ------------------------------------------------ کاربران
    def add_user(self, username, password, role="reviewer", actor="cli"):
        username = (username or "").strip().lower()
        if not username or not username.replace("_", "").replace(".", "").isalnum():
            raise ValueError("نام کاربری فقط حرف/عدد/نقطه/زیرخط")
        if role not in ROLES:
            raise ValueError("نقش نامعتبر: " + role)
        if len(password or "") < 10:
            raise ValueError("رمز حداقل ۱۰ نویسه")
        self.store.upsert("users", {"username": username, "pw_hash": hash_password(password), "role": role,
                                    "active": 1, "created_at": iso(utcnow()), "failed_n": 0, "locked_until": None},
                          "username")
        self.store.audit(actor, "user_set", {"username": username, "role": role})
        return username

    def set_active(self, username, active, actor="cli"):
        self.store.x("UPDATE users SET active=? WHERE username=?", (int(bool(active)), username))
        if not active:
            self.store.x("DELETE FROM sessions WHERE username=?", (username,))
        self.store.audit(actor, "user_active", {"username": username, "active": int(bool(active))})

    def users(self):
        return self.store.q("SELECT username, role, active, created_at, last_login, failed_n, locked_until FROM users "
                            "ORDER BY username")

    def has_admin(self):
        return bool(self.store.one("SELECT 1 FROM users WHERE role='admin' AND active=1"))

    # ------------------------------------------------ ورود و نشست
    def login(self, username, password, ip=None):
        """خروجی: (sid, csrf) یا (None, پیام خطا)."""
        username = (username or "").strip().lower()
        u = self.store.one("SELECT * FROM users WHERE username=?", (username,))
        now = utcnow()
        if u and u["locked_until"] and parse_iso(u["locked_until"]) > now:
            self.store.audit("auth", "login_locked", {"username": username, "ip": ip})
            return None, "حساب موقتاً قفل است؛ بعداً دوباره تلاش کنید"
        if not u or not u["active"] or not check_password(password or "", u["pw_hash"]):
            if u:
                n = (u["failed_n"] or 0) + 1
                lock = iso(now + timedelta(minutes=LOCK_MIN)) if n >= MAX_FAIL else None
                self.store.x("UPDATE users SET failed_n=?, locked_until=? WHERE username=?",
                             (0 if lock else n, lock, username))
            else:
                check_password(password or "", hash_password("x", it=1000))   # زمان پاسخ یکسان‌تر
            self.store.audit("auth", "login_failed", {"username": username, "ip": ip})
            return None, "نام کاربری یا رمز نادرست است"
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        self.store.x("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)",
                     (_sid_hash(sid), username, csrf, iso(now), iso(now), iso(now + timedelta(hours=self.hours)), ip))
        self.store.x("UPDATE users SET last_login=?, failed_n=0, locked_until=NULL WHERE username=?", (iso(now), username))
        self.store.x("DELETE FROM sessions WHERE expires_at<?", (iso(now),))
        self.store.audit(username, "login", {"ip": ip})
        return sid, csrf

    def session(self, sid):
        if not sid:
            return None
        s = self.store.one("SELECT s.*, u.role, u.active FROM sessions s JOIN users u ON u.username=s.username "
                           "WHERE s.sid_hash=?", (_sid_hash(sid),))
        now = utcnow()
        if not s or not s["active"] or parse_iso(s["expires_at"]) < now or \
                parse_iso(s["last_seen"]) < now - timedelta(minutes=self.idle_min):
            if s:
                self.store.x("DELETE FROM sessions WHERE sid_hash=?", (s["sid_hash"],))
            return None
        self.store.x("UPDATE sessions SET last_seen=? WHERE sid_hash=?", (iso(now), s["sid_hash"]))
        return s

    def logout(self, sid):
        s = self.store.one("SELECT username FROM sessions WHERE sid_hash=?", (_sid_hash(sid or ""),))
        self.store.x("DELETE FROM sessions WHERE sid_hash=?", (_sid_hash(sid or ""),))
        if s:
            self.store.audit(s["username"], "logout", {})

    @staticmethod
    def allowed(role, need):
        return ROLES.get(role or "", 0) >= ROLES.get(need, 3)


# مجوز هر عمل POST؛ مسیر ناشناخته = admin
POST_ROLE = {"/assign": "reviewer", "/done": "reviewer", "/followup": "reviewer", "/note": "reviewer",
             "/contact/save": "reviewer", "/subs/add": "viewer", "/subs/toggle": "viewer", "/subs/run": "viewer",
             "/logout": "viewer", "/bot/code": "viewer", "/ocr/submit": "reviewer", "/label": "reviewer", "/process": "reviewer", "/rescore": "reviewer", "/export": "reviewer",
             "/channels/add": "admin", "/channels/collect": "admin", "/channels/stop": "admin",
             "/alerts/save": "admin", "/alerts/test": "admin"}
GET_ROLE = {"/download": "viewer", "/users": "admin"}
