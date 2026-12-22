"""ابزارهای مشترک: زمان (UTC/تهران/شمسی)، هش، JSON."""
import hashlib
import json
from datetime import datetime, timezone, timedelta, date

from .jalali import gregorian_to_jalali

try:  # روی ویندوز بدون tzdata ممکن است در دسترس نباشد
    from zoneinfo import ZoneInfo
    TEHRAN = ZoneInfo("Asia/Tehran")
except Exception:  # ایران از ۱۴۰۱ ساعت تابستانی ندارد
    TEHRAN = timezone(timedelta(hours=3, minutes=30), "IRST")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso(s):
    if s is None or s == "":
        return None
    if isinstance(s, datetime):
        return s if s.tzinfo else s.replace(tzinfo=timezone.utc)
    if isinstance(s, date):
        return datetime(s.year, s.month, s.day, tzinfo=timezone.utc)
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s, timezone.utc)
    s = str(s).strip().replace("Z", "+00:00")
    if " " in s and "T" not in s:
        s = s.replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt):
    dt = parse_iso(dt)
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def sha256_hex(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def jdump(o) -> str:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, default=str)


def jload(s, default=None):
    if s is None or s == "":
        return default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


def to_tehran(dt):
    return parse_iso(dt).astimezone(TEHRAN)


def jalali_date_str(dt) -> str:
    if dt is None:
        return ""
    t = to_tehran(dt)
    y, m, d = gregorian_to_jalali(t.year, t.month, t.day)
    return f"{y:04d}/{m:02d}/{d:02d}"


def tehran_time_str(dt) -> str:
    return to_tehran(dt).strftime("%H:%M") if dt else ""


_FA = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")


def fa_num(x, nd=3) -> str:
    if isinstance(x, float):
        x = f"{x:.{nd}f}"
    return str(x).translate(_FA)
