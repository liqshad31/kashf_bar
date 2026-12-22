"""تحلیل کریدور و بازدهی کانال (v2.6).

۱) lanes(): سطح ۲ سند «راهبرد سیگنال‌های پیش‌بینی‌کننده» (§۷) — حجم هفتگی هر کریدور به «تن» و تعداد،
   به تفکیک کشور مبدأ/مقصد و گذرگاه مرزی؛ تشخیص تغییر رژیم با CUSUM دوطرفه روی تعداد هفتگی.
   هفته‌های «داده گمشده» (خاموشی اینترنت، cfg["data_gaps"]) از خط پایه حذف و در خروجی علامت می‌خورند.
۲) channel_yield(): بازدهی واقعی هر کانال تلگرام از روی پست‌های ذخیره‌شده: سهم پست بار، سهم بار
   بین‌المللی، تازگی آخرین پست → اولویت جمع‌آوری (high/medium/low/dormant). این همان چیزی است که در داده
   مخزن kashf دیده شد: از ۱۱٬۳۴۰ پست bijack فقط ۱۵ مسیر بین‌المللی بود، اما ۶۰ پست shahabtir ۱۰۸ مسیر داشت.
"""
import math
from collections import defaultdict
from datetime import timedelta

from .util import utcnow, iso, parse_iso, jload


def _fv(F, k, sub=None):
    v = (F.get(k) or {}).get("value")
    return v.get(sub) if isinstance(v, dict) and sub else v


def corridor_of(F: dict) -> str:
    oc = _fv(F, "origin", "country") or ("IR" if _fv(F, "route_text") else None) or "?"
    dc = _fv(F, "destination", "country") or ("IR" if (_fv(F, "route_text") or {}).get("destination") else None) or "?"
    b = _fv(F, "customs_or_border", "name")
    if _fv(F, "destination", "kind") == "border" and dc == oc:
        return oc + "→مرز " + _fv(F, "destination", "name")
    return oc + "→" + dc + ((" از " + b) if b else "")


def _tons(F):
    q = _fv(F, "quantity") or {}
    if q.get("tons"):
        return float(q["tons"]), False
    e = _fv(F, "quantity_est") or {}
    return (float(e["tons"]), True) if e.get("tons") else (0.0, False)


def _week(d):
    d = d.date()
    return (d - timedelta(days=d.weekday())).isoformat()


def cusum(xs, k=0.5, h=4.0, base_n=None):
    """CUSUM دوطرفه استانداردشده؛ خط پایه = نیمه نخست سری (یا base_n نقطه). خروجی: (جهت، اندیس) یا (None, None)."""
    pts = [x for x in xs if x is not None]
    if len(pts) < 6:
        return None, None
    nb = base_n or max(3, len(pts) // 2)
    base = pts[:nb]
    mu = sum(base) / len(base)
    sd = math.sqrt(sum((x - mu) ** 2 for x in base) / max(1, len(base) - 1)) or max(1.0, mu ** 0.5)
    sp = sn = 0.0
    j = -1
    for i, x in enumerate(xs):
        if x is None:
            continue
        j += 1
        if j < nb:
            continue
        z = (x - mu) / sd
        sp, sn = max(0.0, sp + z - k), max(0.0, sn - z - k)
        if sp > h:
            return "up", i
        if sn > h:
            return "down", i
    return None, None


def _in_gap(week_start, gaps):
    ws = parse_iso(week_start + "T00:00:00+00:00")
    we = ws + timedelta(days=7)
    for g in gaps or []:
        a, b = parse_iso(g.get("from")), parse_iso(g.get("to"))
        if a and b and a < we and b > ws:
            return True
    return False


def lanes(store, cfg=None, weeks=12, now=None, include_domestic=False, min_n=2):
    now = parse_iso(now) or utcnow()
    t0 = now - timedelta(weeks=weeks)
    sts = ("demand", "closed_by_source") + (("domestic",) if include_domestic else ())
    rows = store.q("SELECT fields_json, published_at, publisher_id, international, status FROM evidence WHERE status IN (%s) "
                   "AND published_at>=?" % ",".join("?" * len(sts)), sts + (iso(t0),))
    wk_all = []
    d = t0
    while d <= now:
        wk_all.append(_week(d))
        d += timedelta(days=7)
    wk_all = sorted(set(wk_all))
    gaps = (cfg or {}).get("data_gaps") or []
    agg = defaultdict(lambda: {"n": 0, "tons": 0.0, "est_tons": 0.0, "reefer": 0, "recurring": 0, "closed": 0,
                               "pubs": set(), "weeks": defaultdict(lambda: [0, 0.0]), "routes": defaultdict(int)})
    for r in rows:
        F = jload(r["fields_json"], {}) or {}
        c = corridor_of(F)
        a = agg[c]
        a["n"] += 1
        t, est = _tons(F)
        a["est_tons" if est else "tons"] += t
        if (_fv(F, "vehicle") or {}).get("reefer"):
            a["reefer"] += 1
        if _fv(F, "recurring"):
            a["recurring"] += 1
        if r["status"] == "closed_by_source":
            a["closed"] += 1
        a["pubs"].add(r["publisher_id"])
        w = a["weeks"][_week(parse_iso(r["published_at"]))]
        w[0] += 1
        w[1] += t
        o = _fv(F, "origin", "name") or (_fv(F, "route_text") or {}).get("origin") or "?"
        de = _fv(F, "destination", "name") or (_fv(F, "route_text") or {}).get("destination") or "?"
        a["routes"][o + " → " + de] += 1
    out = []
    for c, a in agg.items():
        if a["n"] < min_n:
            continue
        series = [None if _in_gap(w, gaps) else a["weeks"].get(w, [0, 0])[0] for w in wk_all]
        dirn, idx = cusum(series)
        out.append({"corridor": c, "n": a["n"], "tons": round(a["tons"], 1), "est_tons": round(a["est_tons"], 1),
                    "publishers": len(a["pubs"]), "reefer_share": round(a["reefer"] / a["n"], 2),
                    "recurring": a["recurring"], "closed": a["closed"],
                    "weekly": [{"week": w, "n": a["weeks"].get(w, [0, 0])[0], "tons": round(a["weeks"].get(w, [0, 0.0])[1], 1),
                                "gap": _in_gap(w, gaps)} for w in wk_all],
                    "change": None if not dirn else {"direction": dirn, "week": wk_all[idx]},
                    "top_routes": sorted(a["routes"].items(), key=lambda x: -x[1])[:5]})
    out.sort(key=lambda x: (-x["n"], -x["tons"]))
    return out


def channel_yield(store, days=30, now=None):
    now = parse_iso(now) or utcnow()
    t0 = iso(now - timedelta(days=days))
    out = []
    for ch in store.q("SELECT username, title, status FROM telegram_channels"):
        s = store.one("SELECT COUNT(*) n, SUM(CASE WHEN post_kind='load' THEN 1 ELSE 0 END) loads, "
                      "SUM(CASE WHEN international=1 THEN 1 ELSE 0 END) intl, SUM(COALESCE(segments_n,0)) segs, "
                      "SUM(COALESCE(intl_segments,0)) iseg, "
                      "MAX(date) last FROM telegram_posts WHERE channel=?", (ch["username"],))
        r = store.one("SELECT COUNT(*) n, SUM(CASE WHEN international=1 THEN 1 ELSE 0 END) intl FROM telegram_posts "
                      "WHERE channel=? AND date>=?", (ch["username"], t0))
        n = s["n"] or 0
        last = parse_iso(s["last"]) if s["last"] else None
        age = (now - last).days if last else None
        intl_share = (s["intl"] or 0) / n if n else 0.0
        load_share = (s["loads"] or 0) / n if n else 0.0
        if not n:
            prio = "unknown"
        elif age is not None and age > 60:
            prio = "dormant"
        elif intl_share >= 0.2 or (r["intl"] or 0) >= 5:
            prio = "high"
        elif load_share >= 0.3:
            prio = "medium"
        else:
            prio = "low"
        out.append({"channel": ch["username"], "title": ch["title"], "posts": n, "load_share": round(load_share, 3),
                    "intl_share": round(intl_share, 3), "intl_posts": s["intl"] or 0, "segments": s["segs"] or 0,
                    "intl_segments": s["iseg"] or 0,
                    "recent_posts": r["n"] or 0, "recent_intl": r["intl"] or 0, "last_post": s["last"],
                    "days_since_last": age, "priority": prio})
    order = {"high": 0, "medium": 1, "low": 2, "unknown": 3, "dormant": 4}
    out.sort(key=lambda x: (order[x["priority"]], -x["intl_segments"], -x["posts"]))
    return out
