"""بخش ۵-۲ تا ۵-۴ و ۲۰-۹: استخراج قاعده‌محور چندزبانه (fa/ar/ru/tr/en) با بازه متنی هر فیلد.

خروجی هر فیلد: {"value": ..., "span": [start, end] روی متن خام, "src": "rule", "conf": 0..1}
"""
import re
from datetime import datetime, timedelta, timezone, date

from .gazetteer import GAZ
from .jalali import jalali_to_gregorian, gregorian_to_jalali
from .normalize import normalize, kw_union, parse_number, unit_kind, to_tons, NUM, UNIT_WORDS, kw
from .util import parse_iso, utcnow

REQUIRED = ["origin", "destination", "commodity", "quantity", "mode", "issuer_name", "contact"]


# ---------------------------------------------------------------- زبان
def detect_lang(raw: str) -> str:
    cyr = len(re.findall(r"[А-Яа-яЁё]", raw))
    arab = len(re.findall(r"[\u0600-\u06FF]", raw))
    lat = len(re.findall(r"[A-Za-z]", raw))
    if cyr and cyr >= max(arab, lat):
        return "ru"
    if arab and arab >= lat:
        fa = len(re.findall(r"[پچژگیک]", raw))
        ar = len(re.findall(r"[يكة]|\bال", raw))
        return "ar" if ar > fa else "fa"
    if lat:
        if re.search(r"[çğışöüÇĞİŞÖÜ]", raw) or re.search(r"\b(ve|için|yük|araç|tır|nakliye|yük var)\b",
                                                          raw.lower()):
            return "tr"
        return "en"
    return "fa"


# ---------------------------------------------------------------- تماس
RE_PH_INTL = re.compile(r"(?<![\d+])(?:\+|00)\s?\d(?:[\s\-().]?\d){7,14}(?!\d)")
RE_PH_MOB = re.compile(r"(?<!\d)(?:0|\+?98\s?)?9\d{2}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)")
RE_PH_LAND = re.compile(r"(?<!\d)0[1-8]\d[\s\-]?\d{8}(?!\d)")
RE_EMAIL = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}")


def e164(raw_phone: str):
    d = re.sub(r"\D", "", raw_phone)
    if raw_phone.strip().startswith("+"):
        pass
    elif d.startswith("00"):
        d = d[2:]
    elif d.startswith("98") and len(d) == 12:
        pass
    elif d.startswith("09") and len(d) == 11:
        d = "98" + d[1:]
    elif d.startswith("9") and len(d) == 10:
        d = "98" + d
    elif d.startswith("0") and len(d) == 11:
        d = "98" + d[1:]
    else:
        return None
    return "+" + d if 9 <= len(d) <= 15 else None


def find_phones(t: str):
    out, taken = [], []
    for rx in (RE_PH_INTL, RE_PH_MOB, RE_PH_LAND):
        for m in rx.finditer(t):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            num = e164(m.group(0))
            if num:
                out.append((num, m.start(), m.end()))
                taken.append((m.start(), m.end()))
    return sorted(out, key=lambda x: x[1])


# ---------------------------------------------------------------- شناسه‌ها
RE_TENDER = re.compile(
    r"(?:شماره\s*(?:مناقصه|فراخوان|استعلام|مزایده)|(?:مناقصه|استعلام|فراخوان)(?:\s*عمومی)?(?:\s*(?:یک|دو)\s*مرحله[\s\u200c]*ای)?\s*(?:به\s*)?شماره"
    r"|tender\s*(?:no\.?|number|#)|rfq\s*(?:no\.?|#)|тендер\s*№?)\s*[:：#№]?\s*([0-9a-z][0-9a-z/\-.]{1,24}[0-9])")
RE_SETAD = re.compile(r"(?<!\d)(20\d{17})(?!\d)")
RE_NID = re.compile(r"(?:شناسه\s*ملی|national\s*id)\s*[:：]?\s*(\d{11})|(?<![\d+])(1[04]\d{9})(?!\d)")
RE_HS = re.compile(r"(?:کد\s*(?:تعرفه|hs)|تعرفه|hs\s*code|hs|тн\s*вэд|gtip)\s*[:：\-]?\s*(\d{4}(?:[.\s]?\d{2}){1,2})")
RE_INCOTERM = re.compile(r"(?<![a-z])(exw|fca|fas|fob|cfr|cif|cpt|cip|dap|dpu|ddp)(?![a-z])")


def national_id_valid(nid: str) -> bool:
    """کنترل رقم شناسه ملی اشخاص حقوقی ایران (۱۱ رقمی)."""
    if not re.fullmatch(r"\d{11}", nid or ""):
        return False
    d = int(nid[9]) + 2
    coef = [29, 27, 23, 19, 17, 29, 27, 23, 19, 17]
    r = sum((int(nid[i]) + d) * coef[i] for i in range(10)) % 11
    return (0 if r == 10 else r) == int(nid[10])


# ---------------------------------------------------------------- مقدار و تجهیزات
_UNITS = sorted({kw(w) + (r"\w{0,4}" if w.endswith("*") else "")
                 for ws in UNIT_WORDS.values() for w in ws}, key=len, reverse=True)
RE_QTY = re.compile(r"(?<![\w.,])(" + NUM + r")\s*(" + "|".join(_UNITS) + r")(?!\w)")
RE_CONT = re.compile(
    r"(?:(\d{1,3})\s*(?:x|×|\*|عدد|دستگاه|шт\.?)?\s*)?(?:کانتینر|کانتینتر|container|containers|cntr|контейнер\w*|konteyner)"
    r"\s*(?:های|ی)?\s*(20|40|45)\s*(?:فوت|ft|feet|'|фут\w*|lik)?\s*(hc|hq|dv|gp|rf|reefer|ot|fr|های\s*کیوب|یخچالی)?")
RE_CONT2 = re.compile(r"(?:(\d{1,3})\s*(?:x|×|\*)\s*)?(?<!\d)(20|40|45)\s*(?:(?:فوت|ft|feet|'|фут\w*)\s*(hc|hq|dv|gp|rf|reefer)?|(hc|hq|dv|gp))(?![a-z])")
RE_TRUCKS = re.compile(r"(?<!\d)(\d{1,3})\s*(?:دستگاه\s*)?(کامیون|تریلی|ماشین|trucks?|фур\w*|машин\w*|tır|araç)")
RE_TEU = re.compile(r"(?<!\d)(\d{1,5})\s*teu")

EQUIPMENT = {
    "flatbed": ["تریلی کفی", "کفی", "flatbed", "платформ*", "трал*", "açık kasa"],
    "reefer": ["یخچالی", "reefer", "refrigerated", "рефрижератор*", "frigo", "frigorifik", "مبرد"],
    "tent": ["چادری", "tilt", "tent", "тент*", "tenteli"],
    "tanker": ["تانکر", "tanker", "цистерн*", "tanker", "صهريج"],
    "bulk": ["فله", "bulk", "навалом", "dökme"],
    "wagon": ["واگن", "wagon", "вагон*", "vagon"],
    "truck": ["تریلی", "کامیون", "trailer", "truck", "фура", "грузовик*", "tır", "kamyon", "شاحنة"],
}
_EQ = {k: kw_union(v) for k, v in EQUIPMENT.items()}
PACKAGING = {
    "jumbo_bag": ["جامبوبگ", "جامبو بگ", "jumbo bag", "big bag", "биг-бэг", "биг бэг", "big-bag"],
    "bag": ["کیسه", "bags", "мешк*", "çuval", "أكياس"],
    "pallet": ["پالت", "pallet", "pallets", "паллет*", "палет*", "palet"],
    "drum": ["بشکه", "drum", "drums", "бочк*", "varil"],
    "carton": ["کارتن", "carton", "cartons", "короб*", "koli"],
    "bulk": ["فله", "in bulk", "навалом", "dökme"],
}
_PK = {k: kw_union(v) for k, v in PACKAGING.items()}
MODES = {
    "road": ["جاده ای", "جاده‌ای", "زمینی", "ترانزیت جاده ای", "road", "by truck", "ftl", "ltl", "автотранспорт*",
             "автоперевоз*", "karayolu", "kara yolu", "برا"],
    "rail": ["ریلی", "راه آهن", "قطار", "rail", "railway", "by train", "жд", "ж/д", "железнодорож*", "поезд*",
             "demiryolu", "tren", "سكك"],
    "sea": ["دریایی", "کشتی", "sea freight", "by sea", "ocean", "vessel", "fcl", "lcl", "морск*", "судн*",
            "deniz yolu", "denizyolu", "gemi", "بحري", "سفينة"],
    "air": ["هوایی", "هواپیما", "air freight", "air cargo", "by air", "airfreight", "авиа*", "самолет*",
            "hava kargo", "uçak", "جوي"],
    "multimodal": ["ترکیبی", "چندوجهی", "multimodal", "intermodal", "мультимодал*"],
}
_MODE = {k: kw_union(v) for k, v in MODES.items()}
_EQ_MODE = {"flatbed": "road", "reefer": None, "tent": "road", "tanker": None, "wagon": "rail", "truck": "road"}

# ---------------------------------------------------------------- مسیر
RE_ORIG_BEFORE = re.compile(r"(?:از|مبدا|مبدأ|مبدا بارگیری|بارگیری از|from|ex|из|من|origin|loading|pol)\s*[:：]?\s*$")
RE_DEST_BEFORE = re.compile(r"(?:به|تا|به مقصد|مقصد|to|в|во|до|الى|إلى|الي|destination|dest|pod|تخلیه در|delivery)\s*[:：]?\s*$")
RE_TR_ABL = re.compile(r"^'?(?:dan|den|tan|ten)(?!\w)")
RE_TR_DAT = re.compile(r"^'?(?:ya|ye|a|e|na|ne)(?!\w)")
RE_ARROW = re.compile(r"^\s*(?:-+>?|>|→|⬅️|➡️|=>|/|به|to|в|-)\s*$")
RE_BORDER_CTX = re.compile(r"(?:مرز|گمرک|پایانه|border|граница|таможн\w*|sınır|gümrük|منفذ)\s*[:：]?\s*$")


def _route(t: str):
    ms = [m for m in GAZ.find_places(t)]
    for m in ms:
        before = t[max(0, m["s"] - 18):m["s"]]
        after = t[m["e"]:m["e"] + 5]
        m["role"] = None
        if RE_ORIG_BEFORE.search(before) or RE_TR_ABL.match(after):
            m["role"] = "o"
        elif RE_DEST_BEFORE.search(before) or RE_TR_DAT.match(after):
            m["role"] = "d"
        m["border_ctx"] = bool(RE_BORDER_CTX.search(before))
    ms = [m for m in ms if not m["ambiguous"] or m["role"] or m["border_ctx"]]
    origin = next((m for m in ms if m["role"] == "o"), None)
    dest = next((m for m in ms if m["role"] == "d" and m is not origin), None)
    conf = 0.95 if origin and dest else 0.0
    if not (origin and dest):  # الگوی «X - Y» یا «X به Y»
        for a, b in zip(ms, ms[1:]):
            if RE_ARROW.match(t[a["e"]:b["s"]]) and a["code"] != b["code"]:
                origin, dest, conf = origin or a, dest or b, 0.85
                break
    if not (origin and dest):
        free = [m for m in ms if not m["role"] and m["kind"] != "border"]
        if origin and not dest and free:
            dest, conf = next((m for m in free if m["s"] > origin["s"]), None), 0.6
        elif dest and not origin and free:
            origin, conf = next((m for m in free if m["s"] < dest["s"]), None), 0.6
        elif not origin and not dest and len(free) >= 2:
            origin, dest, conf = free[0], free[1], 0.5
    # کشور + شهر همان کشور در نزدیکی → شهر دقیق‌تر است
    def refine(sel):
        if sel and sel["kind"] == "country":
            for m in ms:
                if m["country"] == sel["code"] and m["kind"] != "country" and 0 <= m["s"] - sel["e"] <= 20:
                    return m
        return sel
    origin, dest = refine(origin), refine(dest)
    if origin and dest and origin["code"] == dest["code"]:
        dest = None
    borders = [m for m in ms if m["kind"] == "border" and m is not origin and m is not dest]
    return origin, dest, conf if origin and dest else (0.4 if origin or dest else 0.0), borders


# ---------------------------------------------------------------- تاریخ
FA_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
RE_JDATE = re.compile(r"(?<!\d)(1[34]\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)")
RE_GDATE = re.compile(r"(?<!\d)(20\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)")
RE_GDATE2 = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](20\d{2})(?!\d)")
RE_FAMONTH = re.compile(r"(?<!\d)(\d{1,2})\s*(" + "|".join(FA_MONTHS) + r")(?:\s*ماه)?(?:\s*(1[34]\d{2}))?(?!\w)")
RELATIVE = [
    (kw_union(["امروز", "today", "сегодня", "bugün", "اليوم"]), 0),
    (kw_union(["پس فردا", "پسفردا", "day after tomorrow", "послезавтра", "öbür gün"]), 2),
    (kw_union(["فردا", "tomorrow", "завтра", "yarın", "غدا"]), 1),
    (kw_union(["اول هفته بعد", "اول هفته آینده", "early next week"]), "sat"),
    (kw_union(["هفته بعد", "هفته آینده", "next week", "на следующей неделе", "haftaya", "الأسبوع القادم"]), 7),
]
RE_DEADLINE_CTX = re.compile(r"(?:مهلت|تا تاریخ|آخرین مهلت|deadline|until|closing|до|срок|son tarih|حداکثر تا|پایان)\W{0,12}$")
RE_READY_CTX = re.compile(r"(?:آماده|بارگیری|loading|ready|готов\w*|погрузк\w*|yükleme|تحميل|زمان حمل|از تاریخ)\W{0,15}$")


def _mk(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(t: str, ref: datetime):
    out = []
    jy_ref = gregorian_to_jalali(ref.year, ref.month, ref.day)[0]
    for m in RE_JDATE.finditer(t):
        y, mo, d = map(int, m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            out.append((_mk(*jalali_to_gregorian(y, mo, d)), m.start(), m.end()))
    for rx, order in ((RE_GDATE, (0, 1, 2)), (RE_GDATE2, (2, 1, 0))):
        for m in rx.finditer(t):
            g = list(map(int, m.groups()))
            out.append((_mk(g[order[0]], g[order[1]], g[order[2]]), m.start(), m.end()))
    for m in RE_FAMONTH.finditer(t):
        d, mo = int(m.group(1)), FA_MONTHS.index(m.group(2)) + 1
        y = int(m.group(3)) if m.group(3) else jy_ref
        dd = _mk(*jalali_to_gregorian(y, mo, d)) if d <= 31 else None
        if dd and not m.group(3) and dd < ref.date() - timedelta(days=60):
            dd = _mk(*jalali_to_gregorian(y + 1, mo, d))
        out.append((dd, m.start(), m.end()))
    for rx, off in RELATIVE:
        for m in rx.finditer(t):
            if any(s <= m.start() < e for _, s, e in out):
                continue
            if off == "sat":
                k = (5 - ref.weekday()) % 7 or 7
                dd = ref.date() + timedelta(days=k)
            else:
                dd = ref.date() + timedelta(days=off)
            out.append((dd, m.start(), m.end()))
    return [x for x in out if x[0]]


# ---------------------------------------------------------------- صادرکننده
RE_ISSUER_FA = re.compile(r"(?:شرکت|گروه صنعتی|کارخانه|مجتمع|پتروشیمی|فولاد|ذوب آهن|سیمان|صنایع|هلدینگ)\s+[^\n،,.:؛()!؟?\d@]{2,40}")
RE_ISSUER_LAT = re.compile(r"(?<![\w])([a-z][\w&\-]*(?:\s[\w&\-]+){0,4}\s(?:co\.?|company|ltd\.?|llc|inc\.?|group|corporation|gmbh|jsc|llp|fze|fzco|a\.ş\.|şirketi))(?!\w)")
RE_ISSUER_RU = re.compile(r"(?:ооо|оао|зао|пао|ао|ип)\s*[«\"]([^»\"\n]{2,40})[»\"]")
_ISSUER_STOP = re.compile(r"\s(?:جهت|برای|به|از|در|با|نیاز\w*|قصد|تعداد|تن|بار|حمل|دارد|داریم|مقدار|شناسه|تلفن|تماس|"
                          r"شماره|مهلت|کد|آدرس|نشانی|ایمیل)(?:\s|$)")
RE_ISSUER_LABEL = re.compile(r"(?:نام شرکت|صاحب بار|فرستنده|کارفرما|shipper|consignor|отправитель)\s*[:：]\s*([^\n،,;؛]{2,50})")


def _issuer(t: str):
    m = RE_ISSUER_LABEL.search(t)
    if m:
        return m.start(1), m.end(1), 0.9
    m = RE_ISSUER_FA.search(t)
    if m:
        s, e = m.start(), m.end()
        st = _ISSUER_STOP.search(t, s + 4, e)
        if st:
            e = st.start()
        if e - s > 5:
            return s, e, 0.8
    for rx in (RE_ISSUER_RU, RE_ISSUER_LAT):
        m = rx.search(t)
        if m:
            return m.start(1), m.end(1), 0.7
    return None


# ---------------------------------------------------------------- اصلی
def extract(raw: str, published_at=None) -> dict:
    n = normalize(raw)
    t = n.text
    ref = parse_iso(published_at) or utcnow()
    lang = detect_lang(raw or "")
    F = {}

    def put(name, value, s, e, conf=1.0):
        rs = n.raw_span(s, e)
        if rs and value not in (None, "", []):
            F[name] = {"value": value, "span": list(rs), "src": "rule", "conf": round(conf, 2)}

    origin, dest, rconf, borders = _route(t)
    if origin:
        put("origin", _place_val(origin, n), origin["s"], origin["e"], rconf)
    if dest:
        put("destination", _place_val(dest, n), dest["s"], dest["e"], rconf)
    if borders:
        put("customs_or_border", _place_val(borders[0], n), borders[0]["s"], borders[0]["e"], 0.9)

    coms = [c for c in GAZ.find_commodities(t) if not c["ambiguous"]] or GAZ.find_commodities(t)[:1]
    if coms:
        c = max(coms, key=lambda c: (len(c["hs_prefix"]), c["e"] - c["s"]))
        put("commodity", {"key": c["key"], "name": n.raw[n.raw_span(c["s"], c["e"])[0]:n.raw_span(c["s"], c["e"])[1]],
                          "hs_prefix": c["hs_prefix"]}, c["s"], c["e"], 0.9)

    m = RE_HS.search(t)
    if m:
        put("hs_code", re.sub(r"\D", "", m.group(1)), m.start(1), m.end(1))
    m = RE_INCOTERM.search(t)
    if m:
        put("incoterm", m.group(1).upper(), m.start(1), m.end(1))
    m = RE_TENDER.search(t)
    if m:
        put("tender_number", m.group(1), m.start(1), m.end(1))
    else:
        m = RE_SETAD.search(t)
        if m:
            put("tender_number", m.group(1), m.start(1), m.end(1), 0.9)
    m = RE_NID.search(t)
    if m:
        g = 1 if m.group(1) else 2
        put("national_id", m.group(g), m.start(g), m.end(g), 1.0 if g == 1 else 0.6)

    # مقدار
    for m in RE_QTY.finditer(t):
        kind = unit_kind(m.group(2))
        amt = parse_number(m.group(1), lang)
        if kind and amt and amt > 0:
            put("quantity", {"amount": amt, "unit": kind, "tons": to_tons(amt, kind)}, m.start(), m.end())
            break
    if "quantity" not in F:
        m = RE_TEU.search(t)
        if m:
            put("quantity", {"amount": float(m.group(1)), "unit": "teu", "tons": None}, m.start(), m.end())
    m = RE_CONT.search(t) or RE_CONT2.search(t)
    eq = None
    if m:
        cnt = int(m.group(1)) if m.group(1) else 1
        size = m.group(2)
        sub = next((g for g in m.groups()[2:] if g), "") or ""
        sub = "HC" if sub in ("hc", "hq") or "کیوب" in sub else ("RF" if sub in ("rf", "reefer", "یخچالی") else sub.upper())
        eq = {"type": "container", "size": size + (sub if sub in ("HC", "RF") else ""), "count": cnt}
        put("equipment", eq, m.start(), m.end())
    if not eq:
        for k, rx in _EQ.items():
            mm = rx.search(t)
            if mm:
                put("equipment", {"type": k}, mm.start(), mm.end(), 0.8)
                eq = {"type": k}
                break
    m = RE_TRUCKS.search(t)
    if m:
        put("truck_count", int(m.group(1)), m.start(), m.end())
    for k, rx in _PK.items():
        mm = rx.search(t)
        if mm:
            put("packaging", k, mm.start(), mm.end(), 0.8)
            break

    # روش حمل
    found = [(k, rx.search(t)) for k, rx in _MODE.items()]
    found = [(k, mm) for k, mm in found if mm]
    if found:
        kinds = {k for k, _ in found}
        if "multimodal" in kinds or len(kinds) > 1:
            k, mm = ("multimodal", next(mm for kk, mm in found if kk == "multimodal")) if "multimodal" in kinds \
                else ("multimodal", found[0][1])
        else:
            k, mm = found[0]
        put("mode", k, mm.start(), mm.end(), 0.9)
    elif eq and (_EQ_MODE.get(eq.get("type")) or eq.get("type") == "container"):
        em = _EQ_MODE.get(eq.get("type"))
        if not em and eq.get("type") == "container":
            ports = [x for x in (origin, dest) if x and x["kind"] == "port"]
            em = "sea" if len(ports) == 2 else None
        if em:
            sp = F["equipment"]["span"]
            F["mode"] = {"value": em, "span": sp, "src": "rule", "conf": 0.6, "inferred": True}

    # تاریخ‌ها
    for d, s, e in find_dates(t, ref):
        before = t[max(0, s - 30):s]
        name = "deadline" if RE_DEADLINE_CTX.search(before) else (
            "ready_date" if RE_READY_CTX.search(before) else None)
        if name and name not in F:
            put(name, d.isoformat(), s, e, 0.9)
        elif not name and "ready_date" not in F and "deadline" not in F:
            put("ready_date", d.isoformat(), s, e, 0.5)

    # صادرکننده و تماس
    iss = _issuer(t)
    if iss:
        rs = n.raw_span(iss[0], iss[1])
        put("issuer_name", n.raw[rs[0]:rs[1]].strip(), iss[0], iss[1], iss[2])
    phones = find_phones(t)
    emails = [(m.group(0), m.start(), m.end()) for m in RE_EMAIL.finditer(t)]
    if phones or emails:
        spans = [list(n.raw_span(s, e)) for _, s, e in phones + emails]
        F["contact"] = {"value": {"phones": [p for p, _, _ in phones], "emails": [x for x, _, _ in emails]},
                        "span": spans[0], "spans": spans, "src": "rule", "conf": 1.0}

    # بین‌المللی بودن
    oc = F.get("origin", {}).get("value", {}).get("country")
    dc = F.get("destination", {}).get("value", {}).get("country")
    intl = (oc != dc) if (oc and dc) else None
    iran = "IR" in (oc, dc)
    present = sum(1 for k in REQUIRED if k in F)
    rule_conf = round(0.5 * (rconf if origin and dest else 0.3) + 0.5 * present / len(REQUIRED), 3)
    return {"fields": F, "lang": lang, "norm": t, "international": intl, "iran_related": iran,
            "rule_conf": rule_conf, "rejected": []}


def _place_val(m, n):
    rs = n.raw_span(m["s"], m["e"])
    return {"code": m["code"], "country": m["country"], "kind": m["kind"], "text": n.raw[rs[0]:rs[1]],
            "name": m["name"], "locode_verified": m["locode_verified"]}


# ---------------------------------------------------------------- قانون ضدتوهم (۵-۳)
def check_fields(raw: str, fields: dict, published_at=None) -> tuple:
    """هر فیلد باید به بازه‌ای واقعی در متن خام اشاره کند و مقدار با متن آن بازه سازگار باشد؛
    در غیر این صورت حذف و null می‌شود (مقدار حدسی هرگز ذخیره نمی‌شود)."""
    ok, rejected = {}, []
    for name, f in fields.items():
        spans = f.get("spans") or [f.get("span")]
        valid = True
        for sp in spans:
            if not sp or len(sp) != 2 or not (0 <= sp[0] < sp[1] <= len(raw)):
                valid = False
                break
        if valid:
            seg = normalize(raw[f["span"][0]:f["span"][1]]).text
            v = f["value"]
            if name in ("origin", "destination", "customs_or_border"):
                hit = GAZ.lookup_place(seg)
                valid = bool(hit) and hit["code"] == v.get("code")
            elif name == "commodity":
                hit = GAZ.lookup_commodity(seg)
                valid = bool(hit) and hit["key"] == v.get("key")
            elif name == "quantity":
                digits = re.sub(r"\D", "", seg)
                a = v.get("amount")
                valid = a is not None and digits != "" and (
                    str(int(a)) in digits or str(a).replace(".", "") in digits)
            elif name in ("hs_code", "national_id", "tender_number"):
                valid = re.sub(r"\D", "", str(v)) in re.sub(r"\D", "", seg)
            elif name == "contact":
                segs = "".join(re.sub(r"\D", "", normalize(raw[a:b]).text) for a, b in spans)
                valid = all(p[-9:] in segs for p in v.get("phones", []))
            elif name == "mode":
                valid = v in MODES and (any(rx.search(seg) for rx in _MODE.values()) or f.get("inferred"))
            elif name in ("ready_date", "deadline"):
                ref = parse_iso(published_at) or utcnow()
                valid = any(d.isoformat() == v for d, _, _ in find_dates(seg, ref))
        if valid:
            ok[name] = f
        else:
            rejected.append(name)
    return ok, rejected
