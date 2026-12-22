"""آداپتورهای اختصاصی منابع رسمی: کدال، بورس کالای ایران، ستاد (و هر سامانه مناقصه با API فهرست).

وضعیت صادقانه: نشانی و پارامترهای کدال و بورس کالا از مستندات عمومی گرفته شدهاند ولی از این محیط (بیرون ایران)
قابل آزمون نبودند. پیش از اتکا، فرمان `source-probe` را از سرور داخل ایران اجرا کنید؛ هر آداپتور ساختار پاسخ واقعی را
با قرارداد مورد انتظار مقایسه میکند و منبع را «verified» یا «mismatch» علامت میزند. ستاد API عمومی مستند ندارد؛
آداپتور آن درخواست ضبطشده از مرورگر (cURL) را با نگاشت فیلدهای قابل تنظیم اجرا میکند (`source-capture`).
"""
import html as htmlmod
import json
import os
import re
import shlex
from collections import defaultdict
from datetime import timedelta, datetime
from html.parser import HTMLParser

from .apiclient import ApiClient, ApiError, RateLimited, SchemaChanged, dig, pick, mask_headers
from .jalali import gregorian_to_jalali, jalali_to_gregorian
from .normalize import norm_text, kw_union, parse_number
from .util import utcnow, iso, parse_iso, sha256_hex, jdump, jload, TEHRAN

TRANSPORT_KW = kw_union(["حمل", "حمل و نقل", "حمل و نقل کالا", "ترابری", "باربری", "کرایه حمل", "ترانزیت", "فورواردری",
                         "کشتیرانی", "خدمات حمل", "transport", "transportation", "freight", "logistics", "shipping"])
RE_JDT = re.compile(r"(1[34]\d{2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})(?:\D+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")


def jalali_str(dt) -> str:
    t = parse_iso(dt).astimezone(TEHRAN)
    y, m, d = gregorian_to_jalali(t.year, t.month, t.day)
    return f"{y:04d}/{m:02d}/{d:02d}"


def parse_jalali_dt(s):
    """«۱۴۰۵/۰۹/۱۸ ۱۰:۲۳:۰۰» (وقت تهران) → datetime UTC"""
    m = RE_JDT.search(norm_text(str(s or "")))
    if not m:
        return parse_iso(s)
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        gy, gm, gd = jalali_to_gregorian(y, mo, d)
        local = datetime(gy, gm, gd, int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0), tzinfo=TEHRAN)
    except ValueError:
        return None
    return parse_iso(local.isoformat())


def parse_any_date(s):
    if s in (None, ""):
        return None
    if isinstance(s, (int, float)):
        return parse_iso(s / 1000 if s > 1e11 else s)
    t = norm_text(str(s))
    m = re.search(r"/date\((\d+)", t)                       # قالب ‎/Date(…)/‎ در ASP.NET
    if m:
        return parse_iso(int(m.group(1)) / 1000)
    if RE_JDT.search(t):
        return parse_jalali_dt(t)
    return parse_iso(t)


def make_client(store, cfg, name, scfg):
    c = cfg.get("official", {}).get("defaults", {})
    respect = scfg.get("respect_robots", True)
    if not respect and not scfg.get("permission_ref"):
        respect = True        # بخش ۱۳-۴: نادیدهگرفتن robots فقط با مجوز کتبی ثبتشده
    return ApiClient(name, cfg["user_agent"], store, min_interval=scfg.get("min_interval_s", c.get("min_interval_s", 2.5)),
                     timeout=scfg.get("timeout_s", 30), proxy=scfg.get("proxy") or None, respect_robots=respect,
                     headers=scfg.get("headers") or {}, max_retries=scfg.get("max_retries", 2))


def _seen(store, key, ids=None, keep=20000):
    cur = jload(store.get_meta(key), []) or []
    if ids is None:
        return set(cur)
    merged = list(dict.fromkeys(list(cur) + [str(i) for i in ids]))[-keep:]
    store.set_meta(key, jdump(merged))
    return set(merged)


# ====================================================================== جدولهای HTML (خروجی «اکسل» کدال اغلب HTML است)
class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._stack = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._stack.append({"rows": [], "row": None, "cell": None})
        elif not self._stack:
            return
        t = self._stack[-1]
        if tag == "tr":
            t["row"] = []
        elif tag in ("td", "th") and t["row"] is not None:
            try:
                span = max(1, min(50, int(a.get("colspan") or 1)))
            except ValueError:
                span = 1
            t["cell"] = {"text": "", "span": span}
        elif tag == "br" and t["cell"] is not None:
            t["cell"]["text"] += " "

    def handle_endtag(self, tag):
        if not self._stack:
            return
        t = self._stack[-1]
        if tag in ("td", "th") and t["cell"] is not None and t["row"] is not None:
            txt = re.sub(r"\s+", " ", t["cell"]["text"]).strip()
            t["row"] += [txt] * t["cell"]["span"]
            t["cell"] = None
        elif tag == "tr" and t["row"] is not None:
            if any(c for c in t["row"]):
                t["rows"].append(t["row"])
            t["row"] = None
        elif tag == "table":
            self.tables.append(self._stack.pop()["rows"])

    def handle_data(self, data):
        if self._stack and self._stack[-1]["cell"] is not None:
            self._stack[-1]["cell"]["text"] += data


def html_tables(raw):
    p = _TableParser()
    p.feed(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
    return [t for t in p.tables if t]


def xlsx_tables(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [["" if c is None else str(c).strip() for c in r] for r in ws.iter_rows(values_only=True)]
        rows = [r for r in rows if any(r)]
        if rows:
            out.append(rows)
    return out


# ====================================================================== گزارش فعالیت ماهانه کدال
def _is_num(s):
    t = norm_text(s).replace(",", "").strip("() ")
    return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", t))


def _num(s):
    t = norm_text(str(s or "")).replace(",", "").strip()
    neg = t.startswith("(") and t.endswith(")")
    v = parse_number(t.strip("()")) or 0.0
    return -v if neg else v


MONTHLY_COLS = {
    "unit": ["واحد"],
    "production": ["تولید"],
    "sales_qty": ["مقدار فروش", "تعداد فروش", "فروش - مقدار", "فروش مقدار"],
    "sales_amount": ["مبلغ فروش", "فروش - مبلغ", "فروش مبلغ"],
}
PREFER = ("یک ماهه", "۱ ماهه", "1 ماهه", "دوره یک ماهه", "دوره ۱ ماهه")
AVOID = ("ابتدای سال", "از ابتدای", "سال قبل", "اصلاح", "تعدیل", "تجمیعی", "برآورد", "پیش بینی")


def parse_monthly_table(tables):
    """خروجی: {export_ton, domestic_ton, production_ton, export_amount, rawmat_import_ton, warnings, header_labels}
    جدول تولید و فروش: ردیفها به گروه «فروش داخلی» و «فروش صادراتی» تقسیم میشوند؛ ستونها از ترکیب ردیفهای سرآیند
    ساخته میشوند و ستون «دوره یکماهه» بر ستونهای تجمیعی/ابتدای سال ترجیح دارد."""
    best, warnings = None, []
    for t in tables:
        flat = norm_text(" ".join(" ".join(r) for r in t[:6]))
        if "تولید" in flat and "فروش" in flat:
            best = t
            break
    if best is None:
        return {"warnings": ["جدول تولید و فروش پیدا نشد"], "header_labels": []}
    hdr_rows, body = [], []
    sec_word = lambda r: any(w in norm_text(next((c for c in r if c), "")) for w in ("داخلی", "صادرات", "صادراتی"))
    for r in best:
        (body if (body or sum(_is_num(c) for c in r) >= 2 or sec_word(r)) else hdr_rows).append(r)
    width = max(len(r) for r in best)
    labels = [norm_text(" ".join(r[i] for r in hdr_rows if i < len(r))) for i in range(width)]

    def col(kws):
        cands = [i for i, l in enumerate(labels) if any(norm_text(k) in l for k in kws)]
        if not cands:
            return None
        good = [i for i in cands if any(norm_text(p) in labels[i] for p in PREFER)]
        ok = [i for i in cands if not any(norm_text(a) in labels[i] for a in AVOID)]
        return (good or ok or cands)[0]
    ci = {k: col(v) for k, v in MONTHLY_COLS.items()}
    if ci["sales_qty"] is None:
        warnings.append("ستون «مقدار فروش» پیدا نشد؛ نگاشت باید با codal-inspect تنظیم شود")
    section, prod, out = None, {}, defaultdict(float)
    totals = {}
    for r in body:
        label = norm_text(next((c for c in r if c and not _is_num(c)), ""))
        if not label:
            continue
        if "صادرات" in label or "صادراتی" in label:
            section = "export"
        elif "داخلی" in label:
            section = "domestic"
        is_total = label.startswith("جمع")
        unit = norm_text(r[ci["unit"]]) if ci["unit"] is not None and ci["unit"] < len(r) else ""
        factor = 0.001 if ("کیلو" in unit or unit in ("kg",)) else (1.0 if ("تن" in unit or unit in ("ton", "")) else None)
        if factor is None:
            if not is_total:
                warnings.append(f"واحد غیر وزنی «{unit}» برای «{label}» نادیده گرفته شد")
            continue
        g = lambda k: _num(r[ci[k]]) * (factor if k != "sales_amount" else 1.0) if ci[k] is not None and ci[k] < len(r) else 0.0
        if is_total:
            in_sec = ("صادرات" in label or "داخلی" in label)
            if in_sec and section and ci["sales_qty"] is not None:
                totals[section] = g("sales_qty")
                if section == "export" and ci["sales_amount"] is not None:
                    totals["export_amount"] = g("sales_amount")
            continue
        if section and ci["sales_qty"] is not None:
            out[section] += g("sales_qty")
            if section == "export":
                out["export_amount"] += g("sales_amount")
        if ci["production"] is not None:
            prod[label] = max(prod.get(label, 0.0), g("production"))
    for s in ("export", "domestic"):
        if s in totals:
            if out.get(s) and abs(out[s] - totals[s]) > 0.01 * max(1.0, abs(totals[s])):
                warnings.append(f"جمع ردیفهای «{s}» ({out[s]:g}) با سطر «جمع» ({totals[s]:g}) بیش از ۱٪ فرق دارد")
            out[s] = totals[s]
    if "export_amount" in totals:
        out["export_amount"] = totals["export_amount"]
    raw_t = None
    for t in tables:
        if t is best:
            continue
        flat = norm_text(" ".join(" ".join(r) for r in t[:4]))
        if "مواد اولیه" in flat and ("وارداتی" in flat or "خارجی" in flat):
            raw_t = t
    rm = 0.0
    if raw_t:
        for r in raw_t:
            label = norm_text(next((c for c in r if c and not _is_num(c)), ""))
            if ("وارداتی" in label or "خارجی" in label) and label.startswith("جمع"):
                nums = [_num(c) for c in r if _is_num(c)]
                rm = nums[0] if nums else 0.0
    return {"export_ton": round(out.get("export", 0.0), 3), "domestic_ton": round(out.get("domestic", 0.0), 3),
            "production_ton": round(sum(prod.values()), 3), "export_amount": round(out.get("export_amount", 0.0), 3),
            "rawmat_import_ton": round(rm, 3), "columns": ci, "header_labels": labels, "warnings": warnings[:20]}


RE_PERIOD_END = re.compile(r"منتهی\s*به\s*(1[34]\d{2})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})")


def period_of_title(title):
    m = RE_PERIOD_END.search(norm_text(title or ""))
    return f"{int(m.group(1)):04d}/{int(m.group(2)):02d}" if m else None


# ====================================================================== کدال
CODAL_EVENT_RULES = [
    ("capital_increase", re.compile(r"افزایش[\s\u200c]*سرمایه")),
    ("major_contract", re.compile(r"(?:انعقاد|امضای|عقد)[\s\u200c]*(?:قرارداد|تفاهم[\s\u200c]*نامه)|قرارداد[\s\u200c]*(?:فروش|صادرات|خرید)")),
    ("project_announce", re.compile(r"(?:بهره[\s\u200c]*برداری|افتتاح|طرح[\s\u200c]*توسعه|افزایش[\s\u200c]*ظرفیت)")),
]


class CodalAdapter:
    name = "codal"

    def __init__(self, store, cfg, client=None):
        self.store, self.cfg = store, cfg
        self.c = cfg["official"]["codal"]
        self.client = client or make_client(store, cfg, self.name, self.c)

    def search(self, page=1, letter_type=-1, from_date=None, to_date=None, symbol=None, cache=True):
        params = {"PageNumber": page, "search": "true", "Audited": "true", "NotAudited": "true", "Childs": "true",
                  "Mains": "true", "Publisher": "false", "LetterType": letter_type, "Category": -1, "Length": -1}
        if from_date:
            params["FromDate"] = from_date
        if to_date:
            params["ToDate"] = to_date
        if symbol:
            params["Symbol"] = symbol
        data, raw = self.client.get_json(self.c["search_url"], params, cache_ttl=self.c.get("cache_s", 120) if cache else 0,
                                         headers={"Referer": self.c["site"] + "/", "Accept": "application/json"})
        if not isinstance(data, dict) or not isinstance(data.get("Letters"), list):
            raise SchemaChanged("پاسخ جستجوی کدال کلید Letters ندارد")
        return data, raw

    def record(self, l):
        site = self.c["site"].rstrip("/")
        absu = lambda u: None if not u else (u if str(u).startswith("http") else site + "/" + str(u).lstrip("/"))
        return {"tracing_no": str(pick(l, ["TracingNo", "tracingNo"]) or ""),
                "symbol": pick(l, ["Symbol", "symbol"]), "company": pick(l, ["CompanyName", "companyName"]),
                "title": pick(l, ["Title", "title"]) or "", "letter_code": pick(l, ["LetterCode", "letterCode"]),
                "published_at": parse_jalali_dt(pick(l, ["PublishDateTime", "publishDateTime", "SentDateTime"])),
                "url": absu(pick(l, ["Url", "url"])), "excel_url": absu(pick(l, ["ExcelUrl", "excelUrl"])),
                "pdf_url": absu(pick(l, ["PdfUrl", "pdfUrl"]))}

    def collect(self, now=None):
        from .predictive import add_event, codal_events
        now = parse_iso(now) or utcnow()
        rep = {"source": self.name, "letters": 0, "new": 0, "events": 0, "monthly_reports": 0, "warnings": []}
        frm = jalali_str(now - timedelta(days=self.c.get("lookback_days", 3)))
        to = jalali_str(now)
        seen = _seen(self.store, "codal:seen")
        new_ids, excel_budget = [], self.c.get("max_excel_per_run", 10)
        for s in self.c.get("searches", []):
            stop_at = parse_iso(self.store.get_meta(f"codal:last:{s['name']}"))
            newest = stop_at
            for page in range(1, s.get("max_pages", 5) + 1):
                data, raw = self.search(page, s.get("letter_type", -1), frm, to)
                letters = [self.record(l) for l in data["Letters"]]
                if not letters:
                    break
                for L in letters:
                    rep["letters"] += 1
                    if not L["tracing_no"] or L["tracing_no"] in seen:
                        continue
                    seen.add(L["tracing_no"])
                    new_ids.append(L["tracing_no"])
                    rep["new"] += 1
                    if L["published_at"] and (newest is None or L["published_at"] > newest):
                        newest = L["published_at"]
                    self.store.archive_raw(self.name, L["url"] or self.c["site"],
                                           jdump(L).encode("utf-8"), published_at=L["published_at"], kind="codal_letter")
                    title = norm_text(L["title"])
                    if s.get("kind") == "monthly" or "گزارش فعالیت ماهانه" in title:
                        if L["excel_url"] and excel_budget > 0 and self.c.get("download_monthly_excel", True):
                            excel_budget -= 1
                            try:
                                ok = self.import_monthly(L)
                                rep["monthly_reports"] += int(ok["imported"])
                                rep["warnings"] += ok["warnings"][:3]
                            except RateLimited:
                                raise
                            except (ApiError, ValueError) as e:
                                rep["warnings"].append(f"{L['tracing_no']}: {e}")
                        continue
                    for et, rx in CODAL_EVENT_RULES:
                        if rx.search(title) and L["company"]:
                            rep["events"] += bool(add_event(self.store, L["company"], et, L["published_at"] or now, "codal",
                                                            {"tracing_no": L["tracing_no"], "title": L["title"],
                                                             "url": L["url"]}))
                oldest = min((L["published_at"] for L in letters if L["published_at"]), default=None)
                pages = data.get("Page") or data.get("page")
                if (stop_at and oldest and oldest <= stop_at) or (isinstance(pages, int) and page >= pages):
                    break
            if newest:
                self.store.set_meta(f"codal:last:{s['name']}", iso(newest))
        _seen(self.store, "codal:seen", new_ids)
        if rep["monthly_reports"]:
            rep["events"] += codal_events(self.store)
        self.store.audit("system", "codal_collect", {k: v for k, v in rep.items() if k != "warnings"})
        return rep

    def import_monthly(self, L):
        st, hd, raw = self.client.request("GET", L["excel_url"], cache_ttl=86400)
        self.store.archive_raw(self.name, L["excel_url"], raw, published_at=L["published_at"], kind="codal_monthly_excel")
        if raw[:2] == b"PK":
            tmp = os.path.join(self.cfg["paths"]["exports"], f"codal_{L['tracing_no']}.xlsx")
            os.makedirs(os.path.dirname(tmp), exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(raw)
            tables = xlsx_tables(tmp)
        else:
            tables = html_tables(raw)
        res = parse_monthly_table(tables)
        per = period_of_title(L["title"])
        if not per or not L["company"]:
            return {"imported": False, "warnings": res["warnings"] + ["دوره یا نام شرکت از عنوان استخراج نشد"]}
        from .predictive import company_key
        ck = company_key(L["company"])
        self.store.upsert("codal_monthly", {
            "company": L["company"], "company_key": ck, "period": per, "export_ton": res.get("export_ton"),
            "domestic_ton": res.get("domestic_ton"), "production_ton": res.get("production_ton"),
            "export_amount": res.get("export_amount"), "rawmat_import_ton": res.get("rawmat_import_ton"),
            "rawmat_import_amount": None, "version": f"codal:{L['tracing_no']}", "imported_at": iso(utcnow())},
            ("company_key", "period"))
        if L["published_at"]:
            self.store.set_meta(f"codal_pub:{ck}:{per}", iso(L["published_at"]))
        self.store.set_meta(f"codal_headers:{L['tracing_no']}", jdump(res.get("header_labels", [])[:60]))
        return {"imported": True, "warnings": res["warnings"], "period": per, **{k: res.get(k) for k in (
            "export_ton", "domestic_ton", "production_ton")}}

    def probe(self, now=None):
        now = parse_iso(now) or utcnow()
        data, raw = self.search(1, -1, jalali_str(now - timedelta(days=1)), jalali_str(now), cache=False)
        letters = data["Letters"]
        first = letters[0] if letters else {}
        need = ["TracingNo", "Title", "PublishDateTime", "CompanyName"]
        missing = [k for k in need if pick(first, [k]) is None] if first else need
        return {"ok": bool(letters) and not missing, "top_keys": sorted(data)[:30], "items": len(letters),
                "first_keys": sorted(first)[:40], "missing": missing,
                "sample": {k: str(v)[:120] for k, v in list(first.items())[:20]}}


# ====================================================================== بورس کالا
IME_FIELDS = {
    "commodity": ["GoodsName", "goodsName", "kalaName", "KalaName", "CommodityName", "Commodity", "نام کالا"],
    "symbol": ["Symbol", "symbol", "Namad", "namad", "نماد"],
    "producer": ["ProducerName", "producerName", "Tolidkonande", "ArzehKonande", "Supplier", "Producer", "عرضه کننده"],
    "hall": ["Talar", "talar", "TalarName", "Hall", "Bazar", "MarketName", "Market", "تالار"],
    "date": ["date", "Date", "TradeDate", "DealDate", "Tarikh", "tarikh", "تاریخ"],
    "volume": ["Quantity", "quantity", "Volume", "volume", "Hajm", "hajm", "TradeVolume", "حجم قرارداد"],
    "unit": ["Unit", "unit", "Vahed", "vahed", "واحد"],
    "price": ["Price", "price", "FinalPrice", "WeightedPrice", "AvgPrice", "قیمت پایانی"],
    "delivery": ["DeliveryPlace", "deliveryPlace", "MahaleTahvil", "Place", "محل تحویل"],
    "contract": ["ContractType", "contractType", "NoeGharardad", "نوع قرارداد"],
    "currency": ["Currency", "currency", "Arz", "ارز"],
}


class IMEAdapter:
    name = "ime"

    def __init__(self, store, cfg, client=None):
        self.store, self.cfg = store, cfg
        self.c = cfg["official"]["ime"]
        self.client = client or make_client(store, cfg, self.name, self.c)
        self.fields = {k: (self.c.get("field_map") or {}).get(k, []) + v for k, v in IME_FIELDS.items()}

    def trades(self, day_from, day_to, cache=True):
        """day_*: datetime؛ نسخهها به ترتیب امتحان میشوند و نسخه پاسخدهنده در meta ثبت میشود."""
        variants = list(self.c.get("variants") or [])
        pref = self.store.get_meta("ime:variant")
        variants.sort(key=lambda v: 0 if v.get("name") == pref else 1)
        last_err = None
        for v in variants:
            payload = {"Language": v.get("language", 8), "fari": "false",
                       "GregorianFromDate": day_from.strftime("%Y/%m/%d"), "GregorianToDate": day_to.strftime("%Y/%m/%d"),
                       "MainCat": "0", "Cat": "0", "SubCat": "0", "Producer": "0"}
            try:
                data, raw = self.client.post_json(v["url"], payload, cache_ttl=self.c.get("cache_s", 600) if cache else 0,
                                                  headers={"X-Requested-With": "XMLHttpRequest",
                                                           "Referer": v.get("referer", v["url"])})
            except RateLimited:
                raise
            except (ApiError, SchemaChanged) as e:
                last_err = e
                continue
            rows = dig(data, v["list_path"]) if v.get("list_path") else data
            if isinstance(rows, list):
                self.store.set_meta("ime:variant", v.get("name", ""))
                return [r for r in rows if isinstance(r, dict)], raw, v
            last_err = SchemaChanged(f"پاسخ نسخه {v.get('name')} فهرست نیست")
        raise last_err or ApiError("هیچ نسخهای از سرویس معاملات بورس کالا تعریف نشده است")

    def norm_row(self, r):
        g = lambda k: pick(r, self.fields[k])
        unit = norm_text(str(g("unit") or ""))
        vol = _num(g("volume")) if g("volume") is not None else None
        tons = None
        if vol is not None:
            tons = vol / 1000.0 if "کیلو" in unit or unit == "kg" else (vol if (not unit or "تن" in unit or unit in ("ton", "tons")) else None)
        texts = " ".join(str(x) for x in r.values() if isinstance(x, str))
        is_export = any(norm_text(m) in norm_text(texts) for m in self.c.get("export_markers", []))
        return {"date": parse_any_date(g("date")), "symbol": g("symbol"), "commodity": g("commodity"),
                "producer": g("producer"), "hall": g("hall"), "volume_ton": tons, "unit": unit,
                "price": _num(g("price")) if g("price") is not None else None, "delivery": g("delivery"),
                "contract": g("contract"), "currency": g("currency"), "is_export": int(is_export)}

    def collect(self, now=None):
        from .predictive import add_event
        now = parse_iso(now) or utcnow()
        lb = self.c.get("lookback_days", 3)
        rows, raw, v = self.trades(now - timedelta(days=lb), now)
        self.store.archive_raw(self.name, v["url"], raw, kind="ime_trades")
        rep = {"source": self.name, "variant": v.get("name"), "rows": len(rows), "stored": 0, "export_rows": 0,
               "events": 0, "unmapped": 0}
        agg = defaultdict(lambda: {"tons": 0.0, "rows": 0, "delivery": set(), "commodities": set()})
        for r in rows:
            n = self.norm_row(r)
            if not n["commodity"] and not n["symbol"]:
                rep["unmapped"] += 1
                continue
            day = (n["date"] or now).date().isoformat()
            self.store.x("INSERT OR REPLACE INTO ime_trades VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (day, str(n["symbol"] or ""), n["commodity"], n["producer"] or "", n["hall"] or "", n["volume_ton"],
                          n["price"], n["delivery"], n["is_export"], n["contract"], jdump(r)[:4000]))
            rep["stored"] += 1
            if n["is_export"] and n["producer"]:
                rep["export_rows"] += 1
                a = agg[(n["producer"], day)]
                a["tons"] += n["volume_ton"] or 0.0
                a["rows"] += 1
                if n["delivery"]:
                    a["delivery"].add(str(n["delivery"]))
                if n["commodity"]:
                    a["commodities"].add(str(n["commodity"]))
        min_t = self.c.get("min_export_tons", 100)
        for (prod, day), a in agg.items():
            if a["tons"] >= min_t:
                rep["events"] += bool(add_event(self.store, prod, "ime_export_trade", parse_iso(day), "ime",
                                                {"tons": round(a["tons"], 1), "rows": a["rows"],
                                                 "delivery": sorted(a["delivery"]), "commodities": sorted(a["commodities"])[:10]},
                                                direction="export"))
        if rows and rep["unmapped"] > 0.5 * len(rows):
            raise SchemaChanged(f"بیش از نیمی از ردیفهای بورس کالا نگاشت نشد؛ کلیدهای ردیف: {sorted(rows[0])[:25]}")
        self.store.audit("system", "ime_collect", rep)
        return rep

    def probe(self, now=None):
        now = parse_iso(now) or utcnow()
        day = now - timedelta(days=1)
        rows, raw, v = self.trades(day - timedelta(days=4), day, cache=False)
        first = rows[0] if rows else {}
        mapped = {k: pick(first, al) is not None for k, al in self.fields.items()} if first else {}
        need = ["commodity", "volume", "date"]
        missing = [k for k in need if not mapped.get(k)]
        return {"ok": bool(rows) and not missing, "variant": v.get("name"), "items": len(rows),
                "first_keys": sorted(first)[:40], "mapped": mapped, "missing": missing,
                "sample": {k: str(x)[:120] for k, x in list(first.items())[:20]}}


# ====================================================================== ستاد و هر سامانه مناقصه با API فهرست
def parse_curl(cmd: str) -> dict:
    """«Copy as cURL» از ابزار توسعهدهنده مرورگر → مشخصات درخواست."""
    cmd = cmd.replace("\\\r\n", " ").replace("\\\n", " ").replace("^\r\n", " ").replace("^\n", " ")
    toks = shlex.split(cmd, posix=True)
    if not toks or toks[0].lower() not in ("curl", "curl.exe"):
        raise ValueError("متن باید با curl شروع شود (Copy as cURL در DevTools)")
    spec = {"method": None, "url": None, "headers": {}, "body": None}
    i = 1
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t in ("-X", "--request"):
            spec["method"] = nxt.upper(); i += 2; continue
        if t in ("-H", "--header"):
            k, _, v = nxt.partition(":")
            spec["headers"][k.strip()] = v.strip(); i += 2; continue
        if t in ("-b", "--cookie"):
            spec["headers"]["Cookie"] = nxt; i += 2; continue
        if t in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode"):
            spec["body"] = nxt if spec["body"] is None else spec["body"] + "&" + nxt; i += 2; continue
        if t in ("-A", "--user-agent", "-e", "--referer", "-u", "--user", "--connect-timeout", "-m", "--max-time"):
            if t in ("-e", "--referer"):
                spec["headers"]["Referer"] = nxt
            i += 2; continue
        if t.startswith("-"):
            i += 1; continue
        spec["url"] = t
        i += 1
    if not spec["url"]:
        raise ValueError("نشانی درخواست در cURL پیدا نشد")
    spec["method"] = spec["method"] or ("POST" if spec["body"] is not None else "GET")
    for h in list(spec["headers"]):
        if h.lower() in ("content-length", "accept-encoding", "host", "connection", "user-agent") or h.startswith(":"):
            spec["headers"].pop(h)
    return spec


DEFAULT_TENDER_FIELDS = {
    "id": ["id", "Id", "tenderId", "needId", "number", "tenderNumber", "Code", "code"],
    "number": ["tenderNumber", "number", "needNumber", "Code", "code", "shomare", "شماره"],
    "title": ["title", "Title", "subject", "Subject", "name", "Name", "needTitle", "description", "عنوان"],
    "org": ["organizationName", "orgName", "OrgName", "buyerName", "organization", "dastgah", "دستگاه"],
    "published": ["publishDate", "PublishDate", "createDate", "startDate", "sendDate", "تاریخ انتشار"],
    "deadline": ["deadline", "Deadline", "endDate", "EndDate", "lastDate", "offerDeadline", "docDeadline", "مهلت"],
    "url": ["url", "Url", "link", "Link", "detailUrl"],
    "kind": ["type", "Type", "tenderType", "needType", "نوع"],
}


class JsonListAdapter:
    """درخواست ضبطشده + نگاشت فیلد. برای ستاد، پایگاه ملی مناقصات و پرتال مناقصه شرکتهای دولتی/خصوصی."""

    def __init__(self, store, cfg, name, client=None):
        self.store, self.cfg, self.name = store, cfg, name
        self.c = cfg["official"].get(name) or {}
        if not self.c.get("request"):
            raise ApiError(f"درخواست {name} ضبط نشده است. اجرا کنید: python -m freightmvp source-capture {name} --curl-file req.txt")
        self.client = client or make_client(store, cfg, name, self.c)
        fm = self.c.get("fields") or {}
        self.fields = {k: ([fm[k]] if isinstance(fm.get(k), str) else list(fm.get(k) or [])) + v
                       for k, v in DEFAULT_TENDER_FIELDS.items()}

    def fetch_page(self, page, cache=True):
        rq = self.c["request"]
        pg = self.c.get("paging") or {}
        url, body = rq["url"], rq.get("body")
        if pg.get("param"):
            val = str(pg.get("start", 1) + (page - 1) * pg.get("step", 1))
            if pg.get("in") == "body" and body:
                try:
                    j = json.loads(body)
                    j[pg["param"]] = int(val)
                    body = json.dumps(j, ensure_ascii=False)
                except ValueError:
                    body = re.sub(rf"({re.escape(pg['param'])}=)\d+", rf"\g<1>{val}", body)
            else:
                pu = urlparse_set(url, pg["param"], val)
                url = pu
        st, hd, raw = self.client.request(rq.get("method", "GET"), url, data=body.encode("utf-8") if body else None,
                                          headers=rq.get("headers") or {}, cache_ttl=self.c.get("cache_s", 300) if cache else 0)
        if raw[:1] in (b"{", b"["):
            data = json.loads(raw.decode("utf-8-sig", "replace"))
            if isinstance(data, dict) and set(data) == {"d"}:
                data = data["d"] if not isinstance(data["d"], str) else json.loads(data["d"])
            rows = dig(data, self.c.get("list_path")) if self.c.get("list_path") else data
            if not isinstance(rows, list):
                raise SchemaChanged(f"مسیر فهرست «{self.c.get('list_path')}» در پاسخ {self.name} فهرست نیست؛ "
                                    f"کلیدهای سطح اول: {sorted(data)[:20] if isinstance(data, dict) else type(data).__name__}")
            return [r for r in rows if isinstance(r, dict)], raw, "json"
        txt = raw.decode("utf-8", "replace")
        if re.search(r"(?:ورود به سامانه|login|signin|j_security_check)", txt[:4000], re.I):
            self.store.x("UPDATE sources SET status='needs_recapture' WHERE source_id=?", (self.name,))
            raise ApiError(f"{self.name} به صفحه ورود هدایت کرد؛ کوکی/نشست منقضی شده و درخواست باید دوباره ضبط شود")
        from .fetch import list_items
        return [{"id": it["id"], "title": it["text"], "url": it["url"]} for it in list_items(txt, url)], raw, "html"

    def norm(self, r):
        g = lambda k: pick(r, self.fields[k])
        rid = g("id") or g("number") or sha256_hex(jdump(r))[:16]
        u = g("url")
        tmpl = self.c.get("url_template")
        if not u and tmpl:
            u = tmpl.replace("{id}", str(rid))
        return {"id": str(rid), "number": g("number"), "title": str(g("title") or ""), "org": g("org"),
                "published": parse_any_date(g("published")), "deadline": parse_any_date(g("deadline")),
                "kind": g("kind"), "url": u}

    def compose(self, n):
        """متن شاهد از فیلدهای ساختیافته؛ تاریخ مهلت شمسی نوشته میشود تا استخراجگر و قانون ضدتوهم آن را از متن بخوانند."""
        parts = [f"فراخوان {n['kind'] or 'مناقصه'}" + (f" شماره {n['number']}" if n["number"] else ""), n["title"]]
        if n["org"]:
            parts.append(f"دستگاه مناقصهگزار: {n['org']}")
        if n["deadline"]:
            parts.append(f"مهلت: تا تاریخ {jalali_str(n['deadline'])}")
        return " — ".join(p for p in parts if p)

    def collect(self, now=None):
        from .pipeline import ingest
        now = parse_iso(now) or utcnow()
        tier = self.c.get("tier", "A")
        self.store.ensure_source(self.name, tier=tier, name=self.c.get("label", self.name), cfg=self.cfg,
                                 access_method="json_api", url_pattern=self.c["request"]["url"])
        seen = _seen(self.store, f"{self.name}:seen")
        rep = {"source": self.name, "rows": 0, "new": 0, "transport": 0, "ingested": 0, "pages": 0}
        new_ids = []
        for page in range(1, (self.c.get("paging") or {}).get("max_pages", 1) + 1):
            rows, raw, fmt = self.fetch_page(page)
            rep["pages"] += 1
            self.store.archive_raw(self.name, self.c["request"]["url"], raw, kind=f"{self.name}_list")
            if not rows:
                break
            fresh = 0
            for r in rows:
                n = self.norm(r)
                rep["rows"] += 1
                if n["id"] in seen:
                    continue
                fresh += 1
                seen.add(n["id"])
                new_ids.append(n["id"])
                rep["new"] += 1
                if self.c.get("transport_only", True) and not TRANSPORT_KW.search(norm_text(n["title"])):
                    continue
                rep["transport"] += 1
                ingest(self.store, self.cfg, source_id=self.name, tier=tier, text=self.compose(n),
                       published_at=n["published"] or now, url=n["url"] or f"{self.c['request']['url']}#{n['id']}",
                       title=f"{n['kind'] or 'مناقصه'}: {n['title']}"[:200], raw_bytes=jdump(r).encode("utf-8"), meta={"id": n["id"], "org": n["org"]},
                       kind="tender")
                rep["ingested"] += 1
            if fresh == 0:
                break               # به بخش دیدهشده رسیدیم
        _seen(self.store, f"{self.name}:seen", new_ids)
        self.store.audit("system", f"{self.name}_collect", rep)
        return rep

    def probe(self, now=None):
        rows, raw, fmt = self.fetch_page(1, cache=False)
        first = rows[0] if rows else {}
        mapped = {k: pick(first, al) is not None for k, al in self.fields.items()} if first else {}
        missing = [k for k in ("title",) if not mapped.get(k)]
        if not (mapped.get("id") or mapped.get("number")):
            missing.append("id/number")
        return {"ok": bool(rows) and not missing, "format": fmt, "items": len(rows), "first_keys": sorted(first)[:40],
                "mapped": mapped, "missing": missing, "sample": {k: str(x)[:120] for k, x in list(first.items())[:20]}}


def urlparse_set(url, key, val):
    import urllib.parse as up
    p = up.urlsplit(url)
    q = up.parse_qsl(p.query, keep_blank_values=True)
    q = [(k, v) for k, v in q if k != key] + [(key, val)]
    return up.urlunsplit((p.scheme, p.netloc, p.path, up.urlencode(q), p.fragment))


# ====================================================================== هماهنگکننده
def adapter_for(store, cfg, name, client=None):
    if name == "codal":
        return CodalAdapter(store, cfg, client)
    if name == "ime":
        return IMEAdapter(store, cfg, client)
    return JsonListAdapter(store, cfg, name, client)


def enabled_sources(cfg):
    return [n for n, c in (cfg.get("official") or {}).items() if n != "defaults" and isinstance(c, dict) and c.get("enabled")]


def collect_official(store, cfg, now=None, only=None, force=False, clients=None):
    now = parse_iso(now) or utcnow()
    out = []
    for name in ([only] if only else enabled_sources(cfg)):
        sc = cfg["official"].get(name) or {}
        last = parse_iso(store.get_meta(f"official:last_run:{name}"))
        if not force and last and (now - last).total_seconds() < 60 * sc.get("interval_min", 60):
            out.append({"source": name, "status": "not_due"})
            continue
        store.ensure_source(name, tier=sc.get("tier", "A"), name=sc.get("label", name), cfg=cfg, access_method="api")
        try:
            ad = adapter_for(store, cfg, name, (clients or {}).get(name))
            left = ad.client.cooldown_left()
            if left > 0:
                out.append({"source": name, "status": "cooldown", "wait_s": int(left)})
                continue
            r = ad.collect(now)
            r["status"] = "ok"
            store.set_meta(f"official:last_run:{name}", iso(now))
            store.x("UPDATE sources SET last_visit=?, notes=NULL WHERE source_id=?", (iso(now), name))
        except RateLimited as e:
            r = {"source": name, "status": "rate_limited", "wait_s": int(e.wait_s), "message": str(e)}
        except SchemaChanged as e:
            r = {"source": name, "status": "schema_changed", "error": str(e)}
            store.x("UPDATE sources SET status='mismatch', notes=? WHERE source_id=?", (f"error: {e}"[:300], name))
            store.audit("system", "schema_changed", {"source": name, "error": str(e)[:300]})
        except ApiError as e:
            r = {"source": name, "status": "error", "error": str(e)}
            store.x("UPDATE sources SET notes=? WHERE source_id=?", (f"error: {e}"[:300], name))
        out.append(r)
    return out


def probe_source(store, cfg, name, out_dir=None, vantage="unknown", client=None, now=None):
    now = parse_iso(now) or utcnow()
    res = {"source": name, "vantage": vantage, "at": iso(now)}
    try:
        ad = adapter_for(store, cfg, name, client)
        res.update(ad.probe(now))
        res["requests"] = ad.client.requests_made
        status = "verified" if res["ok"] else "mismatch"
    except RateLimited as e:
        res.update(ok=False, error=str(e))
        status = None
    except (ApiError, SchemaChanged, ValueError) as e:
        res.update(ok=False, error=str(e))
        status = "mismatch" if isinstance(e, SchemaChanged) else "unreachable"
    if status:
        store.ensure_source(name, tier=(cfg["official"].get(name) or {}).get("tier", "A"), cfg=cfg)
        store.x("UPDATE sources SET status=?, notes=? WHERE source_id=?",
                (status, f"probe {vantage} {iso(now)}: {'ok' if res.get('ok') else res.get('error') or res.get('missing')}"[:300], name))
    res["status"] = status
    out_dir = out_dir or os.path.join(os.path.dirname(cfg["paths"]["db"]), "probe")
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, f"{name}_{vantage}_{now.strftime('%Y%m%d_%H%M%S')}.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    res["file"] = p
    store.audit("system", "source_probe", {"source": name, "status": status, "vantage": vantage})
    return res


def capture(cfg, name, curl_text, list_path=None, fields=None, paging=None, tier="A", url_template=None,
            transport_only=True, label=None, keep_cookies=True):
    from .config import save_settings
    spec = parse_curl(curl_text)
    if not keep_cookies:
        spec["headers"].pop("Cookie", None)
    patch = {"official": {name: {"enabled": True, "request": spec, "tier": tier, "transport_only": transport_only,
                                 "label": label or name}}}
    if list_path is not None:
        patch["official"][name]["list_path"] = list_path
    if fields:
        patch["official"][name]["fields"] = fields
    if paging:
        patch["official"][name]["paging"] = paging
    if url_template:
        patch["official"][name]["url_template"] = url_template
    cfg["official"] = save_settings(cfg, patch)["official"]
    return {"source": name, "method": spec["method"], "url": spec["url"], "headers": mask_headers(spec["headers"]),
            "body_len": len(spec["body"] or ""), "has_cookie": "Cookie" in spec["headers"]}
