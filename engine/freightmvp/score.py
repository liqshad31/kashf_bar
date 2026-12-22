"""بخش ۹ و ۱۰-۱: مدل امتیازدهی Score = P_valid × F × Value و قواعد ارجاع."""
import hashlib
import math

from .util import parse_iso, utcnow, fa_num

COMPLETENESS_W = {"origin": 0.2, "destination": 0.2, "commodity": 0.15, "quantity": 0.15, "mode": 0.1,
                  "issuer_name": 0.1, "contact": 0.1}


def logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def reliability(alpha, beta, verified=0.0, reviewed=0.0) -> float:
    """R = (α + verified) / (α + β + total_reviewed)"""
    return (alpha + verified) / (alpha + beta + reviewed)


def completeness(fields: dict) -> float:
    return round(sum(w for k, w in COMPLETENESS_W.items() if k in fields), 4)


def p_valid(R, V, N, C, Cons, risk, w) -> tuple:
    terms = {
        "w0": w["w0"],
        "w1·logit(R)": w["w1"] * logit(R),
        "w2·V_issuer": w["w2"] * V,
        "w3·ln(1+N)": w["w3"] * math.log(1 + N),
        "w4·Completeness": w["w4"] * C,
        "w5·Consistency": w["w5"] * Cons,
        "−w6·RiskFlags": -w["w6"] * risk,
    }
    z = sum(terms.values())
    return sigmoid(z), z, terms


def freshness(mode, published_at, now=None, deadline=None, closed=False, is_tender=False, half_life=None) -> float:
    now = parse_iso(now) or utcnow()
    hl = half_life or {}
    if closed:
        return 0.0
    dl = parse_iso(deadline)
    if dl is not None and now > dl.replace(hour=23, minute=59, second=59):
        return 0.0
    if is_tender:
        if dl is not None:
            return 1.0
        mode = "tender_no_deadline"
    pub = parse_iso(published_at) or now
    age = max(0.0, (now - pub).total_seconds() / 86400.0)
    h = hl.get(mode or "unknown") or hl.get("unknown", 3.0)
    return math.exp(-math.log(2) * age / h)


def value(fields: dict, cfg: dict) -> dict:
    """Value = volume_norm × route_margin × capability_fit (هر کدام در [0,1]).
    حجم: تن نسبت به سقف روش حمل (۲۰-۹)؛ بار کانتینری بر پایه TEU نسبت به volume_cap_teu؛
    روش نامعلوم با وزن ≤ ۳۰ تن = محموله کامیونی (سقف جاده‌ای)."""
    mode = ((fields.get("mode") or {}).get("value")) or "unknown"
    q = (fields.get("quantity") or {}).get("value") or {}
    tons = q.get("tons")
    est = None
    if tons is None and not q:   # v2.6: برآورد از نوع و تعداد خودرو (فقط برای ارزش؛ با ضریب احتیاط ۰٫۸)
        est = ((fields.get("quantity_est") or {}).get("value") or {}).get("tons")
    eq = (fields.get("equipment") or {}).get("value") or {}
    teu = None
    if q.get("unit") == "teu":
        teu = q.get("amount")
    elif eq.get("type") == "container" and tons is None:
        teu = (eq.get("count") or 1) * (1 if str(eq.get("size", "")).startswith("20") else 2)
    if teu is not None:
        vol = min(1.0, teu / cfg.get("volume_cap_teu", 10))
    else:
        cap_mode = "road" if mode == "unknown" and tons is not None and tons <= 30 else mode
        cap = cfg["volume_cap_ton"].get(cap_mode, cfg["volume_cap_ton"]["unknown"])
        if tons is None and est:
            cap = cfg["volume_cap_ton"].get("road" if mode == "unknown" else mode, cfg["volume_cap_ton"]["unknown"])
            vol = 0.8 * min(1.0, est / cap)
        else:
            vol = 0.5 if tons is None else min(1.0, tons / cap)
    comp = cfg["company"]
    oc = ((fields.get("origin") or {}).get("value") or {}).get("country")
    dc = ((fields.get("destination") or {}).get("value") or {}).get("country")
    lane = f"{oc}-{dc}" if oc and dc else None
    lm = comp.get("lane_margin", {})
    margin = lm.get(lane, lm.get(f"{dc}-{oc}", comp.get("default_margin", 0.7)))
    if mode == "unknown":
        fit = 0.7
    elif mode in comp.get("modes", []) or (mode == "multimodal" and comp.get("modes")):
        fit = 1.0
    else:
        fit = 0.3
    if comp.get("lanes") and lane and lane not in comp["lanes"]:
        fit *= 0.6
    return {"value": round(vol * margin * fit, 4), "volume_norm": round(vol, 4), "route_margin": margin,
            "capability_fit": round(fit, 3), "tons": tons}


def route(opp: dict, cfg: dict) -> str:
    """direct / human / legal / audit / archive / blocked (بخش ۱۰-۱ + قاعده سخت‌گیرانه پیام‌رسان ۱۵-۳)."""
    r = cfg["routing"]
    sanc = opp.get("sanctions", "clear")
    label = opp.get("label")
    if label == "FAKE":
        return "archive"
    if sanc == "blocked":
        return "blocked"
    if sanc == "needs_review":
        return "legal"
    P, V = opp["p_valid"], opp["value"]
    tiers = set(opp.get("tiers") or [])
    messenger_only = tiers and tiers <= {"D"}
    if P >= r["direct"]:
        if messenger_only and label != "VALID_CURRENT":
            return "human"
        return "direct"
    if label == "VALID_CURRENT" and P >= r["human"]:
        return "direct"
    if P >= r["human"]:
        return "human" if V >= r.get("min_value_human", 0.15) else "archive"
    h = int(hashlib.sha1(opp["opp_id"].encode()).hexdigest(), 16) % 100
    return "audit" if h < r.get("audit_sample_pct", 5) else "archive"


ROUTE_FA = {"direct": "نمایش مستقیم", "human": "صف بررسی انسانی", "legal": "صف بررسی حقوقی",
            "audit": "نمونه تصادفی کنترل کیفیت", "archive": "بایگانی", "blocked": "مسدود (تحریم)"}


def explain(opp: dict, now=None) -> str:
    """بخش ۱۱: متن خوانای توضیح امتیاز."""
    parts = [f"امتیاز {fa_num(opp['score'])}", f"{fa_num(opp['n_independent'])} منبع مستقل"]
    for ct, res in opp.get("checks", []):
        if ct == "tender_authenticity" and res == "verified":
            parts.append("شماره مناقصه در سامانه رسمی یافت شد")
        elif ct == "legal_existence":
            parts.append({"found": "صاحب بار در ثبت سازمان‌ها تأیید شد", "mismatch": "ناهمخوانی نام و شناسه ملی",
                          "not_found": "صاحب بار در ثبت سازمان‌ها یافت نشد"}.get(res, ""))
        elif ct == "contact_match":
            parts.append("تلفن آگهی با تلفن رسمی شرکت منطبق است" if res == "match" else "تلفن آگهی با اطلاعات رسمی منطبق نیست")
    flags = opp.get("risk_flags") or []
    parts.append("پرچم خطر: " + ("ندارد" if not flags else "، ".join(m for _, m in flags)))
    if opp.get("violations"):
        parts.append("ناسازگاری: " + "، ".join(opp["violations"]))
    dl = parse_iso(opp.get("deadline"))
    if dl:
        days = (dl - (parse_iso(now) or utcnow())).days
        parts.append(f"مهلت: {fa_num(days)} روز دیگر" if days >= 0 else "مهلت گذشته")
    parts.append(f"تحریم: {opp.get('sanctions', 'clear')}")
    parts.append(f"اقدام: {ROUTE_FA.get(opp.get('route'), opp.get('route'))}")
    return "؛ ".join(p for p in parts if p) + "."
