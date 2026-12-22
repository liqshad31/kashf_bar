"""بخش ۱۷: سنجش فاصله زمانی و پیشرو بودن سیگنال‌ها نسبت به حمل واقعی.

lift = hit_rate(event, H) / base_rate(همان شرکت، تاریخ‌های تصادفی، H)
پیشرو اگر q ≤ ۰٫۰۵ و lift ≥ ۱٫۲ ؛ «ناکافی» اگر رویداد قابل‌ارزیابی < ۳۰.
توزیع فاصله با Kaplan-Meier (رویداد بدون حمل بعدی سانسور می‌شود، نه حذف)؛ q-value با Benjamini-Hochberg.
"""
import bisect
import csv
import math
import random
from collections import defaultdict
from datetime import timedelta

from .predictive import company_key
from .util import parse_iso, iso


def import_shipments(store, path, source="file"):
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            d = parse_iso(r.get("date"))
            if not d or not r.get("company"):
                continue
            store.x("INSERT INTO shipments VALUES(?,?,?,?,?)", (r["company"], iso(d), r.get("mode"),
                                                                float(r.get("tons") or 0), source))
            n += 1
    return n


def _binom_sf(k, n, p):
    """P(X ≥ k) برای X~Bin(n,p) در فضای لگاریتمی."""
    if k <= 0:
        return 1.0
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    tot = 0.0
    for i in range(k, n + 1):
        lg = math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log(1 - p)
        tot += math.exp(lg)
    return min(1.0, tot)


def bh(pvals):
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    q, prev = [0.0] * m, 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, pvals[i] * m / rank)
        q[i] = prev
    return q


def kaplan_meier_median(times, observed):
    data = sorted(zip(times, observed))
    n, s = len(data), 1.0
    i = 0
    while i < len(data):
        t = data[i][0]
        d = sum(1 for tt, o in data[i:] if tt == t and o)
        c = sum(1 for tt, _ in data[i:] if tt == t)
        if d:
            s *= (1 - d / n)
            if s <= 0.5:
                return t
        n -= c
        i += c
    return None


def _parse_gaps(gaps):
    out = []
    for g in gaps or []:
        a, b = parse_iso(g[0]), parse_iso(g[1])
        if a and b:
            out.append((a, b + timedelta(days=1)))   # روز پایان شامل است
    return out


def _overlaps(t0, t1, gaps):
    return any(t0 < b and a < t1 for a, b in gaps)


def leadtime(events, shipments, horizon_days=90, n_controls=20, seed=7, n_boot=500, gaps=None):
    """gaps: دورههای خاموشی اینترنت (۱۴-۱، پیامد ۳) = «داده گمشده»؛ رویداد یا تاریخ کنترلی که افق آن با این
    دورهها همپوشانی دارد کنار گذاشته میشود، نه اینکه «بدون حمل» (صفر) حساب شود."""
    G = _parse_gaps(gaps)
    """events: [{company, type, date}] ؛ shipments: [{company, date}]"""
    rnd = random.Random(seed)
    H = timedelta(days=horizon_days)
    ships = defaultdict(list)
    for s in shipments:
        ships[company_key(s["company"])].append(parse_iso(s["date"]))
    for k in ships:
        ships[k].sort()
    all_dates = [d for v in ships.values() for d in v]
    if not all_dates:
        return {"error": "داده حمل واقعی وارد نشده است (import-shipments)"}
    data_end = max(all_dates)
    data_start = min(all_dates + [parse_iso(e["date"]) for e in events])

    def hit(ck, t):
        lst = ships.get(ck, [])
        i = bisect.bisect_right(lst, t)
        return i < len(lst) and lst[i] <= t + H

    byt = defaultdict(list)
    for e in events:
        byt[e["type"]].append(e)
    out = []
    for et, evs in sorted(byt.items()):
        hits, ctrl_rates, delays, obs, excluded = [], [], [], [], 0
        for e in evs:
            ck, t = company_key(e["company"]), parse_iso(e["date"])
            if G and _overlaps(t, t + H, G):
                excluded += 1
                continue
            lst = ships.get(ck, [])
            i = bisect.bisect_right(lst, t)
            if i < len(lst):
                delays.append((lst[i] - t).days); obs.append(True)
            else:
                delays.append(max(0, (data_end - t).days)); obs.append(False)
            if t + H > data_end:
                continue   # برای نرخ برخورد قابل ارزیابی نیست
            hits.append(int(hit(ck, t)))
            span = (data_end - H - data_start).total_seconds()
            if span <= 0:
                ctrl_rates.append(0.0)
                continue
            c, tries = [], 0
            while len(c) < n_controls and tries < n_controls * 5:
                tries += 1
                ct = data_start + timedelta(seconds=rnd.uniform(0, span))
                if G and _overlaps(ct, ct + H, G):
                    continue
                c.append(hit(ck, ct))
            ctrl_rates.append(sum(c) / len(c) if c else 0.0)
        n = len(hits)
        hr = sum(hits) / n if n else 0.0
        base = sum(ctrl_rates) / n if n else 0.0
        lift = hr / base if base > 0 else (float("inf") if hr > 0 else None)
        p = _binom_sf(sum(hits), n, base) if n else 1.0
        boots = []
        for _ in range(n_boot if n else 0):
            idx = [rnd.randrange(n) for _ in range(n)]
            b = sum(ctrl_rates[i] for i in idx) / n
            if b > 0:
                boots.append((sum(hits[i] for i in idx) / n) / b)
        boots.sort()
        ci = [round(boots[int(0.025 * len(boots))], 3), round(boots[int(0.975 * len(boots)) - 1], 3)] if boots else None
        out.append({"type": et, "evaluable": n, "hit_rate": round(hr, 4), "base_rate": round(base, 4),
                    "lift": None if lift is None else (round(lift, 3) if lift != float("inf") else "inf"),
                    "ci95": ci, "p": p, "median_delay_days": kaplan_meier_median(delays, obs),
                    "excluded_gap": excluded})
    qs = bh([r["p"] for r in out]) if out else []
    for r, q in zip(out, qs):
        r["q"] = round(q, 5)
        lift = r["lift"] if isinstance(r["lift"], (int, float)) else (99 if r["lift"] == "inf" else 0)
        r["verdict"] = "insufficient" if r["evaluable"] < 30 else ("leading" if q <= 0.05 and lift >= 1.2 else
                                                                    "not_shown")
        r["verdict_fa"] = {"insufficient": "داده ناکافی", "leading": "پیشرو",
                           "not_shown": "پیشرو بودن نشان داده نشد"}[r["verdict"]]
    return {"horizon_days": horizon_days, "data_end": iso(data_end), "gaps": len(G), "results": out}


def leadtime_from_store(store, horizon_days=90, gaps=None):
    ev = store.q("SELECT company, type, date FROM events")
    sh = store.q("SELECT company, date FROM shipments")
    return leadtime(ev, sh, horizon_days, gaps=gaps)
