"""بخش ۸: احراز هویت صاحب بار، منطقی بودن داده و نشانه‌های کلاهبرداری."""
import re
from datetime import timedelta

from .extract import national_id_valid
from .normalize import kw_union, norm_text
from .util import parse_iso

# کشورهایی که از ایران/اوراسیا مسیر زمینی ندارند (حمل جاده‌ای به آن‌ها ناسازگار است)
NO_LAND_ROUTE = {"US", "CA", "MX", "BR", "AR", "CL", "AU", "NZ", "JP", "KR", "LK", "ID", "PH", "TW", "MG", "CU",
                 "IS", "GB", "IE", "MT", "CY", "BH"}

RISK_PREPAY = kw_union(["پیش پرداخت", "پیش‌پرداخت", "حق ثبت", "هزینه عضویت", "ودیعه", "کارت به کارت", "واریز وجه",
                        "حق اشتراک", "prepayment", "advance payment", "membership fee", "registration fee",
                        "предоплат*", "оплата вперед", "ön ödeme", "kapora", "دفعة مقدمة", "رسوم تسجيل"])
RISK_URGENCY = kw_union(["فوری", "خیلی فوری", "فوری فوری", "اضطراری", "urgent", "asap", "срочно", "acil", "عاجل"])
GOV_CLAIM = re.compile(r"(?:وزارت|سازمان|شرکت ملی|اداره کل|استانداری|پتروشیمی|فولاد مبارکه|ذوب آهن|ministry|"
                       r"national company|government|министерств\w*|bakanlığı)")
FREE_MAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "mail.ru", "yandex.ru", "yandex.com", "ymail.com",
             "live.com", "protonmail.com", "icloud.com", "chmail.ir", "mail.com"}


def _v(fields, name, key=None):
    v = (fields.get(name) or {}).get("value")
    return v.get(key) if (key and isinstance(v, dict)) else v


def consistency(fields: dict, published_at=None) -> dict:
    """Consistency = 1 − violated / applicable (فقط قواعدی که فیلدهایشان موجود است شمرده می‌شوند)."""
    viol, appl = [], 0
    mode, tons = _v(fields, "mode"), _v(fields, "quantity", "tons")
    if mode == "air" and tons is not None:
        appl += 1
        if tons > 100:
            viol.append("حمل هوایی با وزن بیش از ۱۰۰ تن")
    dc = _v(fields, "destination", "country")
    oc = _v(fields, "origin", "country")
    if mode == "road" and (dc or oc):
        appl += 1
        if dc in NO_LAND_ROUTE or oc in NO_LAND_ROUTE:
            viol.append("حمل جاده‌ای به مقصدی بدون مسیر زمینی")
    eq = _v(fields, "equipment") or {}
    if eq.get("type") == "container" and str(eq.get("size", "")).startswith("20") and tons:
        appl += 1
        if tons / max(1, eq.get("count") or 1) > 28:
            viol.append("کانتینر ۲۰ فوت با وزن بیش از حدود ۲۸ تن")
    hs, hp = _v(fields, "hs_code"), _v(fields, "commodity", "hs_prefix")
    if hs and hp:
        appl += 1
        p = hp[:min(len(hp), 4)]
        if not (hs.startswith(p) or p.startswith(hs[:len(p)])):
            viol.append(f"کد HS {hs} با شرح کالا (سرفصل {hp}) سازگار نیست")
    pub = parse_iso(published_at)
    for name, label in (("ready_date", "تاریخ آمادگی بار"), ("deadline", "مهلت")):
        d = parse_iso(_v(fields, name))
        if d and pub:
            appl += 1
            if d < pub - timedelta(days=1):
                viol.append(f"{label} قبل از تاریخ انتشار است")
    o, d = _v(fields, "origin", "code"), _v(fields, "destination", "code")
    if o and d:
        appl += 1
        if o == d:
            viol.append("مبدأ و مقصد یکسان")
    score = 1.0 if appl == 0 else round(1 - len(viol) / appl, 4)
    return {"score": score, "violations": viol, "applicable": appl}


def risk_flags(norm: str, fields: dict, ctx: dict = None, cfg: dict = None) -> list:
    """هر مورد یک پرچم: (کد، توضیح فارسی)."""
    ctx, cfg = ctx or {}, cfg or {}
    flags = []
    if RISK_PREPAY.search(norm):
        flags.append(("prepayment", "درخواست پیش‌پرداخت/حق ثبت/هزینه عضویت برای دریافت بار"))
    rk = cfg.get("risk", {})
    if ctx.get("system_age_days", 0) >= rk.get("warmup_days", 60):
        for p, first_seen in (ctx.get("phone_first_seen") or {}).items():
            pub, fs = parse_iso(ctx.get("published_at")), parse_iso(first_seen)
            if pub and fs and (pub - fs).days < rk.get("new_phone_days", 30):
                flags.append(("new_phone", f"شماره تماس تازه یا بدون سابقه در سامانه ({p})"))
                break
    emails = (_v(fields, "contact") or {}).get("emails", [])
    claim = GOV_CLAIM.search(norm_text(str(_v(fields, "issuer_name") or ""))) or GOV_CLAIM.search(norm)
    if claim and any(e.split("@")[-1] in FREE_MAIL for e in emails):
        flags.append(("generic_email", "ایمیل عمومی برای سازمانی که خود را دولتی/شرکت بزرگ معرفی می‌کند"))
    urg = len(RISK_URGENCY.findall(norm))
    if urg >= rk.get("urgency_min_hits", 2) or re.search(r"(?:فوری|urgent|срочно|acil)[!！]{2,}", norm):
        flags.append(("urgency", "فوریت غیرعادی"))
    rate, market = ctx.get("rate_offered"), ctx.get("market_rate")
    if rate and market and rate > 1.5 * market:
        flags.append(("rate_too_high", "نرخ پیشنهادی خیلی بالاتر از نرخ بازار همان مسیر"))
    for code, msg in ctx.get("issuer_flags", []):
        flags.append((code, msg))
    return flags


def _name_sim(a: str, b: str) -> float:
    strip = re.compile(r"(?:شرکت|سهامی|عام|خاص|مسئولیت محدود|\(|\)|«|»|\"|co\.?|ltd\.?|llc|company|\s|\u200c)")
    a, b = strip.sub("", norm_text(a or "")), strip.sub("", norm_text(b or ""))
    if not a or not b:
        return 0.0
    if a == b or a in b or b in a:
        return 1.0
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio()


def issuer_checks(fields: dict, org_lookup, tender_verified: bool = False, cfg: dict = None) -> dict:
    """V_issuer = 1.0 if tender_verified else min(1, Σ امتیاز بررسی‌ها).
    org_lookup(national_id=None, name=None) → dict سازمان از ثبت سازمان‌ها (روزنامه رسمی/ثبت شرکت‌ها) یا None."""
    cfg = cfg or {}
    checks, flags, total = [], [], 0.0
    nid, name = _v(fields, "national_id"), _v(fields, "issuer_name")
    if nid and cfg.get("national_id_checksum") and not national_id_valid(nid):
        flags.append(("nid_invalid", "رقم کنترل شناسه ملی نامعتبر است"))
        checks.append(("national_id_checksum", "invalid"))
    org = None
    if nid:
        org = org_lookup(national_id=nid)
    if not org and name:
        org = org_lookup(name=name)
    if org:
        if name and nid and org.get("national_id") == nid and _name_sim(name, org.get("name")) < 0.8:
            checks.append(("legal_existence", "mismatch"))
            flags.append(("identity_mismatch", "ناهمخوانی نام شرکت و شناسه ملی"))
        else:
            checks.append(("legal_existence", "found")); total += 0.4
        hist = (0.4 if org.get("codal_member") else 0) + (0.3 if org.get("chamber_member") else 0) + \
            0.3 * min(1.0, float(org.get("domain_age_years") or 0) / 5)
        checks.append(("history", round(hist, 3))); total += 0.2 * hist
        off_ph = set(org.get("official_phones") or [])
        off_em = {e.lower() for e in (org.get("official_emails") or [])}
        dom = (org.get("domain") or "").lower()
        c = _v(fields, "contact") or {}
        ph, em = set(c.get("phones", [])), {e.lower() for e in c.get("emails", [])}
        if (off_ph or off_em or dom) and (ph or em):
            match = bool(ph & off_ph) or bool(em & off_em) or any(dom and e.endswith("@" + dom) for e in em)
            if match:
                checks.append(("contact_match", "match")); total += 0.2
            else:
                checks.append(("contact_match", "mismatch"))
                flags.append(("contact_mismatch", "تلفن/ایمیل آگهی با اطلاعات رسمی شرکت منطبق نیست"))
    elif nid or name:
        checks.append(("legal_existence", "not_found"))
    if tender_verified:
        checks.append(("tender_authenticity", "verified"))
    V = 1.0 if tender_verified else min(1.0, round(total, 4))
    return {"V": V, "checks": checks, "flags": flags, "org": org}
