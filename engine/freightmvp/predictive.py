"""بخش ۹-۵، ۱۴ و ۱۵-۴: تقاضای احتمالی (نردبان نیت تا تحقق) + خواندن گزارش ماهانه کدال.

خروجی همیشه با برچسب «پیش‌بینی» و جدا از درخواست‌های قطعی نمایش داده می‌شود.
قواعد این ماژول «فرضیه»اند و باید با ابزار leadtime (بخش ۱۷) روی داده حمل واقعی آزموده شوند.
"""
import csv
import math
import re
from collections import defaultdict
from datetime import timedelta, date

from .jalali import jalali_to_gregorian
from .normalize import norm_text, kw_union
from .util import utcnow, iso, parse_iso, sha256_hex, jdump, jload

RUNGS = {"project_announce": 1, "new_company_trade": 1, "exhibition": 1, "capital_increase": 2,
         "tender_purchase_foreign": 2, "major_contract": 2, "codal_export_rising": 3, "codal_inventory_build": 3,
         "codal_export_drop": 3, "codal_rawmat_import": 3, "codal_rawmat_rising": 3, "ime_export_offer": 3,
         "ime_export_trade": 3}
NEGATIVE = {"codal_export_drop"}
RUNG_W = {1: 0.05, 2: 0.30, 3: 0.55}
RUNG1_BOOST = 0.15          # پله ۱ فقط وقتی قوی می‌شود که پله ۲ یا ۳ همان شرکت دیده شود
TAU = {30: 30.0, 90: 75.0}  # ثابت زمانی میرایی (روز) برای افق ۳۰ و ۹۰ روزه

_STRIP = re.compile(r"(?:شرکت|سهامی عام|سهامی خاص|سهامی|با مسئولیت محدود|\(|\)|«|»|\"|'|ltd|co\.|company|"
                    r"[\s\u200c\-_.])")


def company_key(name: str) -> str:
    return _STRIP.sub("", norm_text(name or ""))


def add_event(store, company, etype, when, source, payload=None, direction=None):
    key = company_key(company)
    if not key or etype not in RUNGS:
        return None
    eid = "EVT-" + sha256_hex(f"{key}|{etype}|{iso(when)}|{source}")[:16]
    store.x("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?)",
            (eid, company, key, etype, RUNGS[etype], iso(when), direction, source, jdump(payload or {})))
    return eid


# ---------------------------------------------------------------- گزارش ماهانه کدال
COLS = {
    "company": ["نام شرکت", "شرکت", "نماد", "company", "symbol"],
    "period": ["دوره", "ماه", "period", "month"],
    "published_at": ["تاریخ انتشار", "published", "publish date"],
    "product": ["محصول", "شرح", "product", "item"],
    "export_ton": ["صادرات (تن)", "مقدار صادرات", "فروش صادراتی", "صادرات", "export"],
    "domestic_ton": ["فروش داخلی", "داخلی", "domestic"],
    "production_ton": ["مقدار تولید", "تولید", "production"],
    "export_amount": ["مبلغ صادرات", "مبلغ فروش صادراتی", "export amount"],
    "rawmat_import_ton": ["مواد اولیه وارداتی", "مواد اولیه خارجی", "خرید مواد اولیه وارداتی", "imported raw"],
    "rawmat_import_amount": ["مبلغ مواد اولیه وارداتی", "مبلغ خرید مواد اولیه خارجی", "imported raw amount"],
}


def detect_columns(headers):
    mapping = {}
    for h in headers:
        hn = norm_text(str(h or ""))
        best = None
        for field, kws in COLS.items():
            for k in kws:
                kn = norm_text(k)
                if kn and kn in hn and (best is None or len(kn) > best[1]):
                    best = (field, len(kn))
        if best and best[0] not in mapping:
            mapping[best[0]] = h
    return mapping


def _read_table(path):
    if path.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        hi = next((i for i, r in enumerate(rows[:20]) if sum(1 for c in r if c) >= 3), 0)
        headers = [str(c or "").strip() for c in rows[hi]]
        return headers, [dict(zip(headers, r)) for r in rows[hi + 1:] if any(r)]
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        return rd.fieldnames or [], list(rd)


def codal_inspect(path):
    headers, rows = _read_table(path)
    return {"headers": headers, "mapping": detect_columns(headers), "rows": len(rows), "sample": rows[:3]}


def _num(v):
    if v in (None, ""):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = norm_text(str(v)).replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        return -float(s) if neg else float(s)
    except ValueError:
        return 0.0


def _period(v):
    s = norm_text(str(v or ""))
    m = re.search(r"(1[34]\d{2})\s*[/\-.]\s*(\d{1,2})", s)
    return f"{int(m.group(1)):04d}/{int(m.group(2)):02d}" if m else None


def import_codal_monthly(store, path, mapping=None, version=None):
    headers, rows = _read_table(path)
    mp = mapping or detect_columns(headers)
    missing = [k for k in ("company", "period") if k not in mp]
    if missing:
        raise ValueError(f"ستون‌های ضروری پیدا نشد: {missing}. ابتدا codal-inspect را اجرا کنید.")
    agg = defaultdict(lambda: defaultdict(float))
    totals, pub = {}, {}
    warnings = []
    for r in rows:
        comp, per = r.get(mp["company"]), _period(r.get(mp["period"]))
        if not comp or not per:
            continue
        key = (company_key(comp), per, comp)
        is_total = "product" in mp and norm_text(str(r.get(mp["product"]) or "")).startswith("جمع")
        vals = {f: _num(r.get(mp[f])) for f in COLS if f in mp and f not in ("company", "period", "product", "published_at")}
        if is_total:
            totals[key] = vals
        else:
            for f, v in vals.items():
                agg[key][f] += v
        if "published_at" in mp and r.get(mp["published_at"]):
            pub[key] = r.get(mp["published_at"])
    for key, tot in totals.items():
        for f, v in tot.items():
            s = agg[key].get(f, 0.0)
            if v and abs(s - v) / abs(v) > 0.01:
                warnings.append(f"{key[2]} {key[1]}: جمع سطرهای «{f}» ({s:g}) با سطر «جمع» ({v:g}) بیش از ۱٪ فرق دارد")
            agg[key][f] = v
    ver = version or sha256_hex(open(path, "rb").read())[:12]
    for (ck, per, comp), vals in agg.items():
        store.upsert("codal_monthly", {"company": comp, "company_key": ck, "period": per,
                                       "export_ton": vals.get("export_ton"), "domestic_ton": vals.get("domestic_ton"),
                                       "production_ton": vals.get("production_ton"),
                                       "export_amount": vals.get("export_amount"),
                                       "rawmat_import_ton": vals.get("rawmat_import_ton"),
                                       "rawmat_import_amount": vals.get("rawmat_import_amount"),
                                       "version": ver, "imported_at": iso(utcnow())}, ("company_key", "period"))
        if (ck, per, comp) in pub:
            store.set_meta(f"codal_pub:{ck}:{per}", str(pub[(ck, per, comp)]))
    n = codal_events(store)
    store.audit("system", "import_codal_monthly", {"file": path, "version": ver, "rows": len(agg), "events": n})
    return {"rows": len(agg), "events": n, "warnings": warnings, "mapping": mp}


def _pub_date(store, ck, per):
    v = store.get_meta(f"codal_pub:{ck}:{per}")
    if v:
        p = _period(v)
        m = re.search(r"(1[34]\d{2})\D(\d{1,2})\D(\d{1,2})", norm_text(v))
        if m:
            y, mo, d = map(int, m.groups())
            return date(*jalali_to_gregorian(y, mo, d))
        dt = parse_iso(v)
        if dt:
            return dt.date()
    y, m = map(int, per.split("/"))
    y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
    return date(*jalali_to_gregorian(y2, m2, 10))   # مهلت انتشار گزارش ماهانه: حدود دهم ماه بعد


def codal_events(store):
    n = 0
    rows = store.q("SELECT * FROM codal_monthly ORDER BY company_key, period")
    byc = defaultdict(list)
    for r in rows:
        byc[r["company_key"]].append(r)
    for ck, rs in byc.items():
        for i, r in enumerate(rs):
            when = _pub_date(store, ck, r["period"])
            exp, prod, dom = r["export_ton"] or 0, r["production_ton"] or 0, r["domestic_ton"] or 0
            prev = [x["export_ton"] or 0 for x in rs[max(0, i - 3):i]]
            avg = sum(prev) / len(prev) if len(prev) == 3 else None
            pl = {"period": r["period"], "export_ton": exp, "avg3": avg}
            if avg is not None and exp >= 1.25 * avg and exp >= 500:
                n += bool(add_event(store, r["company"], "codal_export_rising", when, "codal", pl, "export"))
            if avg is not None and avg > 0 and exp <= 0.6 * avg:
                n += bool(add_event(store, r["company"], "codal_export_drop", when, "codal", pl, "export"))
            if prod > 0 and exp > 0 and (prod - exp - dom) >= 0.15 * prod:
                n += bool(add_event(store, r["company"], "codal_inventory_build", when, "codal",
                                    {**pl, "production": prod, "sold": exp + dom}, "export"))
            rm = r["rawmat_import_ton"] or 0
            prm = [x["rawmat_import_ton"] or 0 for x in rs[max(0, i - 3):i]]
            if rm > 0:
                if len(prm) == 3 and rm >= 1.25 * (sum(prm) / 3) and sum(prm) > 0:
                    n += bool(add_event(store, r["company"], "codal_rawmat_rising", when, "codal", {"rawmat": rm}, "import"))
                else:
                    n += bool(add_event(store, r["company"], "codal_rawmat_import", when, "codal", {"rawmat": rm}, "import"))
    return n


# ---------------------------------------------------------------- رویداد از متن (مناقصه/روزنامه رسمی/اخبار/بورس کالا)
SIGNALS = [
    ("tender_purchase_foreign", re.compile(r"(?:مناقصه|استعلام)[^\n]{0,40}خرید[^\n]{0,60}(?:خارجی|وارداتی|import)")),
    ("capital_increase", re.compile(r"افزایش[\s\u200c]*سرمایه")),
    ("major_contract", re.compile(r"(?:انعقاد|امضای)[\s\u200c]*(?:قرارداد|تفاهم[\s\u200c]*نامه)")),
    ("project_announce", re.compile(r"(?:افتتاح|احداث|کلنگ[\s\u200c]*زنی|توسعه[\s\u200c]*ظرفیت|طرح[\s\u200c]*توسعه)")),
    ("new_company_trade", re.compile(r"(?:آگهی[\s\u200c]*)?تاسیس[^\n]{0,80}(?:بازرگانی[\s\u200c]*خارجی|صادرات[\s\u200c]*و[\s\u200c]*واردات|واردات[\s\u200c]*و[\s\u200c]*صادرات)")),
    ("ime_export_offer", re.compile(r"(?:عرضه|رینگ)[\s\u200c]*صادراتی")),
]


def text_events(store):
    n = 0
    for r in store.q("SELECT evidence_id, norm_text, fields_json, published_at, tier, source_id FROM evidence "
                     "WHERE tier IN ('A','B','E') AND norm_text IS NOT NULL"):
        f = jload(r["fields_json"], {}) or {}
        comp = (f.get("issuer_name") or {}).get("value")
        if not comp:
            continue
        for et, rx in SIGNALS:
            if rx.search(r["norm_text"]):
                n += bool(add_event(store, comp, et, r["published_at"], r["source_id"], {"evidence_id": r["evidence_id"]}))
    return n


def propensity(store, now=None, horizon=30):
    now = parse_iso(now) or utcnow()
    out = []
    byc = defaultdict(list)
    for e in store.q("SELECT * FROM events WHERE date >= ?", (iso(now - timedelta(days=180)),)):
        if parse_iso(e["date"]) <= now:
            byc[e["company_key"]].append(e)
    for ck, evs in byc.items():
        has_hi = any(e["rung"] >= 2 and e["type"] not in NEGATIVE for e in evs)
        keep, neg = 1.0, 0.0
        for e in evs:
            age = (now - parse_iso(e["date"])).days
            decay = math.exp(-age / TAU[horizon])
            if e["type"] in NEGATIVE:
                neg += RUNG_W[3] * decay
                continue
            w = RUNG_W[e["rung"]] + (RUNG1_BOOST if e["rung"] == 1 and has_hi else 0)
            keep *= (1 - w * decay)
        p = max(0.0, (1 - keep) * (1 - min(0.9, neg)))
        out.append({"company_key": ck, "company": evs[0]["company"], "p": round(p, 4), "events": len(evs),
                    "types": sorted({e["type"] for e in evs}),
                    "direction": next((e["direction"] for e in evs if e["direction"]), None)})
    return sorted(out, key=lambda x: -x["p"])


def update_forecasts(store, cfg, now=None):
    now = parse_iso(now) or utcnow()
    text_events(store)
    p30 = {x["company_key"]: x for x in propensity(store, now, 30)}
    p90 = {x["company_key"]: x for x in propensity(store, now, 90)}
    n = 0
    for ck, a in p30.items():
        b = p90.get(ck, a)
        if a["p"] < 0.05 and b["p"] < 0.1:
            continue
        oid = "FCT-" + sha256_hex(ck)[:12].upper()
        expl = (f"پیش‌بینی: احتمال نیاز به حمل بین‌المللی {a['company']} در ۳۰ روز {a['p']:.2f} و در ۹۰ روز {b['p']:.2f}"
                f"؛ رویدادها: {'، '.join(a['types'])}. این مورد درخواست قطعی نیست.")
        store.upsert("opportunities", {
            "opp_id": oid, "kind": "forecast", "fields_json": jdump({"company": a["company"], "p30": a["p"],
                                                                      "p90": b["p"], "types": a["types"],
                                                                      "direction": a["direction"]}),
            "score": a["p"], "p_valid": None, "route": "forecast", "status": "forecast", "explanation": expl,
            "created_at": iso(now), "updated_at": iso(now), "first_seen": iso(now)}, "opp_id")
        n += 1
    return n
