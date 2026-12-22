"""تجزیه‌گر پست‌های «اعلام بار» فارسی (v2.6) — ساخته‌شده بر پایه ۱۱٬۶۹۷ پست واقعی مخزن kashf.

مسئله‌هایی که در داده واقعی دیده شد و قواعد عمومی (classify/extract) آن‌ها را درست نمی‌دید:
  ۱) یک پست چند بار مستقل دارد (هر خط یک مسیر: «تریلی یخچال دار اصفهان به چزابه» ...) → تفکیک به «قطعه».
  ۲) قالب‌های بدون حرف اضافه: «🛻 تهران ← اراک»، «آذرشهر   بندرعباس»، «X به Y خروج سرو».
  ۳) نوع خودرو (تریلی، تک، جفت، خاور، نیسان، ترانزیت چادری...) نشانه «تقاضای حمل» است نه «عرضه ظرفیت».
     «ترانزیت» در «ناوگان: ترانزیت ۱ دستگاه» نوع کامیون است، نه حمل ترانزیتی.
  ۴) پیام وضعیت: «❌تمامی بارهای بالا تمام شد❌» → بارهای پیشین همان ناشر بسته می‌شوند.
  ۵) پست سنجاق‌شده (pinned «...») تکرار پست قبلی است؛ پست تصویری («بار #تریلی» + تلفن) متن ندارد.
  ۶) نشانه‌های بین‌المللی ویژه جاده: «خروج سرو/تمرچین/بازرگان»، «پلمپ ارومیه»، «کرایه نقد دلار».

خروجی هر قطعه به فیلدهای استاندارد با بازه متن خام تبدیل می‌شود (قانون ضدتوهم برقرار است):
مکان ناشناخته هرگز در origin/destination نمی‌نشیند؛ در route_text با بازه دقیق ثبت می‌شود.
"""
import re
from .normalize import normalize
from .gazetteer import GAZ

# ---------------------------------------------------------------- واژگان
# (الگو، نوع، ظرفیت معمول به تن) — ظرفیت فقط برای «برآورد ارزش» است و هرگز به‌جای مقدار اعلام‌شده نمی‌نشیند.
VEHICLES = [
    (r"کمرشکن", "lowbed", 30), (r"تریلی|تریلر|کشنده", "trailer", 25), (r"ترانزیت", "transit_truck", 25),
    (r"ده\s?چرخ", "ten_wheeler", 15), (r"شش\s?چرخ", "six_wheeler", 8), (r"جفت", "tandem", 18),
    (r"تک(?=\s|$|\W)", "single", 11), (r"خاور", "khavar", 6), (r"کامیونت", "light_truck", 4),
    (r"کامیون", "truck", 15), (r"نیسان", "nissan", 2), (r"آریسان", "arisan", 1), (r"مزدا", "mazda", 1.5),
    (r"پیکان\s?وانت", "peykan", 0.7), (r"وانت", "pickup", 1.5), (r"کمپرسی", "dump", 18),
    (r"بونکر", "bulk_tanker", 25), (r"تانکر|تانکری", "tanker", 25), (r"کفی", "flatbed", 25),
    (r"لبه\s?دار", "dropside", 24), (r"چادری", "tent", 24), (r"بغل\s?دار|بغلدار|بغل\s?بازشو", "sideloader", 24),
]
RE_VEH = re.compile(r"(?<![\w#])#?(" + "|".join(p for p, _, _ in VEHICLES) + r")")
VEH_INFO = [(re.compile(r"^#?(?:" + p + r")$"), t, c) for p, t, c in VEHICLES]
RE_REEFER = re.compile(r"یخچال\s?(?:دار|ی)?(?!\s?خاموش)")
RE_REEFER_OFF = re.compile(r"یخچال\s?خاموش")
RE_BODY = re.compile(r"چادری|بغل\s?دار|بغلدار|کفی|لبه\s?دار|یخچال\s?دار|یخچالی|کانتینری|مسقف")
FA_NUM = {"یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10}
RE_COUNT = re.compile(r"(?:الباقی\s*)?(\d{1,3}|" + "|".join(FA_NUM) + r")\s*(?:دستگاه|دستكاه|دستکاه|سرویس|عدد\s*ماشین)")
RE_REMAIN = re.compile(r"الباقی\s*(\d{1,3}|" + "|".join(FA_NUM) + r")\s*(?:دستگاه|دستکاه)?")
RE_TONS = re.compile(r"(?:(زیر|تا|حداکثر)\s*)?(\d{1,4}(?:[/.]\d{1,2})?)\s*(?:و\s*\d{1,3}\s*)?(?:تن|تُن)(?![\w])")

RE_CONNECT = re.compile(r"\s*(?:←|→|⬅️?|➡️?|-+>|=>|>>|[—–ـ]{1,4}-?|-{2,})\s*|\s+(?:به|تا|الی)\s+")
RE_EXIT = re.compile(r"(?:مرز\s*)?خروج(?:ی)?\s*(?:از\s*)?(?:مرز\s*)?:?\s*")
RE_EXIT_ANY = re.compile(r"(?:مرز\s*)?خروج\s*(?:به\s*)?(?:دلخواه|آزاد)|مرز\s*خروج\s*(?:به\s*)?(?:دلخواه|آزاد)")
RE_SEAL = re.compile(r"(?<!بدون\s)(?<!فک\s)پلمپ\s+")
RE_UNSEAL = re.compile(r"فک\s*پلمپ\s+")
RE_RATE_FX = re.compile(r"کرایه\s*(?:نقد\s*)?(?:به\s*)?(دلار|یورو|لیر|درهم|منات|روبل)")
RE_RATE_Q = re.compile(r"کرایه\s*(عالی|بالا|خوب|توافقی|مناسب)")
RE_RECUR = re.compile(r"هر\s?روز|همه\s?روزه|روزانه|حتی\s*روزهای\s*تعطیل")
RE_URGENT = re.compile(r"فوری|امروز\s*بارگیری|فردا\s*بارگیری|بارگیری\s*حرکت|آماده\s*بارگیری")
RE_TRADE = re.compile(r"صادرات|واردات|صادراتی|وارداتی|ترانزیت\s*خارجی")
RE_CLOSED = re.compile(r"(?:بار(?:ها|های)?\s*(?:بالا\s*)?)?(?:تمام|اتمام|تکمیل)\s*شد|پر\s*شد|بار\s*رفت|کنسل\s*شد|"
                       r"لغو\s*شد|بسته\s*شد|واگذار\s*شد|بار\s*(?:ها\s*)?نداریم")
RE_SERVICE = re.compile(r"\bpinned\b|سنجاق\s*کرد|deleted message", re.I)
RE_CAPACITY = re.compile(r"(?:کامیون|تریلی|خودرو|ماشین|ناوگان)\s*(?:های\s*)?خالی|پذیرش\s*بار|دنبال\s*بار|جویای\s*بار|خالی\s*هست|ماشین\s*خالی|بار\s*برگشت\s*(?:می\s?خواه|نیاز)|"
                         r"بهترین\s*نرخ|آماده\s*همکاری|ناوگان\s*آماده|ارائه\s*خدمات|انجام\s*کلیه\s*امور|"
                         r"اعزام\s*ناوگان|نیازمند\s*بار|منتظر\s*بار|راننده\s*هستم|کامیون\s*آماده\s*(?:بار|حرکت)|"
                         r"ظرفیت\s*خالی|empty\s*truck|looking\s*for\s*cargo")
RE_LOADWORD = re.compile(r"(?<!\w)(?:بار|بارگیری|تناژ|محموله|کالا\s*:|حمل|load|cargo)(?!\w)")
RE_LOAD_HASHTAG = re.compile(r"بار\s*#")
RE_PLATFORM_REF = re.compile(r"(bijack|asanbar|barbari|baarbari)\.ir/\S*?(?:customer-cargo|cargo|load)/(\d{3,})")
RE_PLATFORM = re.compile(r"customer-cargo|loadboard|مشاهده\s*جزئیات\s*بار")
RE_FORWARDER = re.compile(r"حمل\s*و?\s*نقل\s*بین\s?(?:ال)?(?:ملل|المللی|المللی)|بین\s?المللی\s*[\w\s]{0,20}حمل|فورواردر|"
                          r"freight\s*forward|logistics|لجستیک")
RE_BROKER = re.compile(r"باربری|اعلام\s*بار|دفتر\s*بار|کمیسیون")
RE_PHONE_LINE = re.compile(r"(?:\+?98|0)9\d{9}|\+90\s?\d{3}|@\w{4,}|https?://|t\.me/|لطفا\s*شماره|کانال\s*زیر|عضو\s*شوید")
RE_SIGNATURE = re.compile(r"^(?:شرکت|باربری|موسسه|حمل\s*و\s*نقل)\b")
RE_HASHTAG_VEH = re.compile(r"#(تریلی|تک|جفت|خاور|نیسان|وانت|آریسان|ترانزیت|کمپرسی|ده\s?چرخ)")
RE_WORD = re.compile(r"[\u0600-\u06FFA-Za-z]{2,}")
RE_JDATE = re.compile(r"(1[34]\d\d)/(\d{1,2})/(\d{1,2})")

STOP = set("""با سلام درود فردا امروز پس هر همه روزه روز بارگیری بار حرکت فوری خروج مرز پلمپ بدون فک زیر تن تعداد
الباقی دستگاه کرایه عالی بالا نقد دلار و یا یک دو سه چهار پنج از به تا الی برای در کالا بارگیر نوع ناوگان تناژ
آماده اماده هستیم داریم نیاز نیازمند حمل مسیر مقصد مبدا مبدأ ترانزیت یخچال یخچالی دار یخچالدار چادری بغلدار کفی
تریلی تک جفت خاور نیسان وانت آریسان کمپرسی کامیون کامیونت خاموش ماشین ارتفاع شهر استان مرکزی پالتی سبکبار کارگری
دلخواه آزاد سرویس واردات صادرات شرکت تماس شماره جزئیات مشاهده لطفا بارهای بارها وارداتی صادراتی رانندگان
راننده عزیز عزیزان همکاران خدمت گرامی جهت انجام فقط صاف دستکاه دستگاه مربوط های اعلام کانال گروه""".split())
SMALL_VEH = {"pickup", "nissan", "arisan", "mazda", "peykan"}

# گذرگاه‌هایی که شهر هم هستند؛ «مقصد = این شهر» به‌تنهایی بین‌المللی بودن را ثابت نمی‌کند
BORDER_TOWNS = {"IRAST", "BR-JLF", "BR-SRK", "BR-MEH", "BR-MRJ", "BR-BLS", "BR-BAZ"}
RE_FOOTER_ONLY = re.compile(r"لطفا\s*شماره|کانال\s*زیر|عضو\s*شوید|دنبال\s*کنید|https?://|t\.me/|@\w{4,}|ذخیره\s*کنید|سیو\s*نمایید")

TRUCK_CTX = re.compile(r"ناوگان\s*:?\s*ترانزیت|ترانزیت\s*(?:(?:و|یا)\s*)?(?:چادری|بغل|کفی|یخچال|\d|یک|دو|سه)|بارگیر\s*:?\s*ترانزیت")


GENERIC_VEH = {"pickup", "truck"}
BODY_VEH = {"tent", "sideloader", "flatbed", "dropside"}


def _veh_rank(vt):
    return 2 if vt in GENERIC_VEH else (1 if vt in BODY_VEH else 0)


def _vehicle_type(tok):
    for rx, t, cap in VEH_INFO:
        if rx.match(tok.replace(" ", "")) or rx.match(tok):
            return t, cap
    return None, None


def _num(tok):
    tok = tok.strip()
    if tok in FA_NUM:
        return FA_NUM[tok]
    try:
        return float(tok.replace("/", "."))
    except ValueError:
        return None


class _Line:
    __slots__ = ("i", "s", "e", "text", "role")

    def __init__(self, i, s, e, text):
        self.i, self.s, self.e, self.text, self.role = i, s, e, text, None


def _lines(t):
    out, pos = [], 0
    for i, ln in enumerate(t.split("\n")):
        out.append(_Line(i, pos, pos + len(ln), ln))
        pos += len(ln) + 1
    return out


def _unknown(line, a, b, from_right):
    """نام مکان ناشناخته در بازه [a,b) خط: ۱ تا ۲ واژه نزدیک به اتصال‌دهنده که واژه ایست/خودرو نیستند."""
    seg = line.text[a:b]
    words = [(m.start() + a, m.end() + a, m.group(0)) for m in RE_WORD.finditer(seg)]
    if from_right:
        words = words[::-1]
    take = []
    for s, e, w in words:
        if w in STOP or RE_VEH.fullmatch(w) or w.startswith("#"):
            if take:
                break
            if from_right:
                return None          # واژه ایست بلافاصله پیش از «به» → مبدأ نامعلوم
            continue
        take.append((s, e, w))
        if len(take) == 2:
            break
    if not take:
        return None
    take.sort()
    s, e = take[0][0], take[-1][1]
    return {"code": None, "name": line.text[s:e], "country": None, "kind": "unknown",
            "s": line.s + s, "e": line.s + e, "ambiguous": False}


def _route(line, places):
    """مبدأ/مقصد یک خط؛ None اگر خط مسیر نیست."""
    pl = [p for p in places if line.s <= p["s"] and p["e"] <= line.e]
    for m in RE_CONNECT.finditer(line.text):
        cs, ce = line.s + m.start(), line.s + m.end()
        left = [p for p in pl if p["e"] <= cs and not line.text[p["e"] - line.s:m.start()].strip(" :،,-")]
        right = [p for p in pl if p["s"] >= ce and not line.text[m.end():p["s"] - line.s].strip(" :،,")]
        o = left[-1] if left else _unknown(line, 0, m.start(), True)
        d = right[0] if right else _unknown(line, m.end(), len(line.text), False)
        # «نجف (خراسان شمالی)» → توضیح داخل پرانتز یعنی مکان داخلی هم‌نام؛ به ناشناخته داخلی تبدیل می‌شود
        if d and d.get("code") and re.match(r"\s*\(", line.text[d["e"] - line.s:d["e"] - line.s + 3]):
            d = {**d, "code": None, "country": None, "kind": "unknown"}
        if d and d.get("code"):
            tail = line.text[d["e"] - line.s:d["e"] - line.s + 14]
            conf = [p for p in GAZ.find_places(tail) if p["kind"] == "country" and p["s"] <= 3]
            if conf and conf[0]["country"] == d["country"]:
                d = {**d, "ambiguous": False, "confirmed_by": conf[0]["name"]}
        if d and d.get("kind") == "country":        # «ترکیه استانبول» → شهر دقیق‌تر
            nxt = [p for p in pl if p["s"] > d["e"] and p["country"] == d["country"] and p["s"] - d["e"] <= 14]
            if nxt:
                d = nxt[0]
        if o and d and (o.get("code") is None or o["code"] != d.get("code")):
            if o.get("ambiguous") and not left:
                continue
            if not o.get("code") and not d.get("code"):
                continue            # هر دو سر ناشناخته → مسیر نیست («های مربوط به اعلام بار...»)
            return o, d, "connector"
    # بدون اتصال‌دهنده: دو مکان شناخته‌شده پشت سر هم در ابتدای خط («آذرشهر   بندرعباس»)
    known = [p for p in pl if not p.get("ambiguous") or p["kind"] == "border"]
    if len(known) < 2 and len(pl) == 2:      # خط فقط دو نام مکان دارد («♦️وان    زنجان♦️») → نام مبهم هم پذیرفته میشود
        rest = line.text
        for p in sorted(pl, key=lambda x: -x["s"]):
            rest = rest[:p["s"] - line.s] + rest[p["e"] - line.s:]
        if not RE_WORD.search(rest):
            known = pl
    if len(known) >= 2:
        a, b = known[0], known[1]
        head = line.text[:a["s"] - line.s]
        if not line.text[a["e"] - line.s:b["s"] - line.s].strip() and (not head.strip() or RE_VEH.search(head) or
                                                                         not RE_WORD.search(head)) and a["code"] != b["code"]:
            return a, b, "adjacent"
    return None


RE_LABEL = re.compile(r"^\s*[\W_]{0,3}\s*(مبدا|مبدأ|مبداء|بارگیری\s*از|محل\s*بارگیری|مقصد|محل\s*تخلیه|تخلیه\s*در|کرایه|"
                      r"نوع\s*بار|کالا|نام\s*کالا|ناوگان|بارگیر|نوع\s*وانت|نوع\s*خودرو|وزن|تناژ|تماس|تلفن)\s*[:：]\s*(.+?)\s*$")
LAB_ORIGIN = ("مبدا", "مبدأ", "مبداء", "بارگیری از", "محل بارگیری")
LAB_DEST = ("مقصد", "محل تخلیه", "تخلیه در")
LAB_CARGO = ("نوع بار", "کالا", "نام کالا")


def _labeled(lines, places):
    """قطعه از خطوط «کلید: مقدار»؛ مبدأ و مقصد از خطوط جدا. None اگر هر دو کلید نباشند."""
    got = {}
    for ln in lines:
        m = RE_LABEL.match(ln.text)
        if m:
            k = re.sub(r"\s+", " ", m.group(1))
            got.setdefault(k, (ln, ln.s + m.start(2), ln.s + m.end(2)))
    o = next((got[k] for k in LAB_ORIGIN if k in got), None)
    d = next((got[k] for k in LAB_DEST if k in got), None)
    if not (o and d):
        return None

    def place(item):
        ln, a, b = item
        hit = [p for p in places if a <= p["s"] and p["e"] <= b]
        if hit:
            return hit[0]
        return {"code": None, "name": ln.text[a - ln.s:b - ln.s].strip(), "country": None, "kind": "unknown",
                "s": a, "e": b, "ambiguous": False}
    op, dp = place(o), place(d)
    o[0].role = d[0].role = "route"
    attr = []
    for k, (ln, a, b) in got.items():
        if ln.role is None and k not in ("تماس", "تلفن"):
            ln.role = "attr"
            attr.append(ln)
    seg = {"lines": [o[0], d[0]], "attr_lines": sorted(attr, key=lambda x: x.i), "origin": op, "dest": dp,
           "how": "labeled"}
    c = next((got[k] for k in LAB_CARGO if k in got), None)
    if c:
        seg["cargo_text"] = {"text": c[0].text[c[1] - c[0].s:c[2] - c[0].s], "s": c[1], "e": c[2]}
    return seg


def _scan_attrs(t, spans):
    """ویژگی‌های بار در بازه‌های داده‌شده (به ترتیب اولویت)."""
    out = {}
    for s, e in spans:
        txt = t[s:e]
        if "vehicle" not in out or out["vehicle"]["type"] in GENERIC_VEH | BODY_VEH:
            for m in RE_VEH.finditer(txt):
                tok = m.group(1)
                if tok == "ترانزیت" and not TRUCK_CTX.search(txt[max(0, m.start() - 12):m.end() + 14]) \
                        and not re.match(r"\s*(?:یخچال|چادری|بغل|کفی)", txt[m.end():m.end() + 10]):
                    continue
                vt, cap = _vehicle_type(tok)
                if vt:
                    cand = {"type": vt, "label": tok, "capacity_t": cap, "s": s + m.start(1), "e": s + m.end(1)}
                    if "vehicle" not in out or _veh_rank(vt) < _veh_rank(out["vehicle"]["type"]):
                        out["vehicle"] = cand     # «نوع وانت: نیسان» بر «بارگیر: وانت» و «ترانزیت» بر «بغلدار» مقدم است
                    if _veh_rank(vt) == 0:
                        break
        if "reefer" not in out:
            if RE_REEFER_OFF.search(txt):
                out["reefer"] = False
            elif RE_REEFER.search(txt):
                out["reefer"] = True
        if "body" not in out:
            m = RE_BODY.search(txt)
            if m:
                out["body"] = m.group(0)
        if "count" not in out:
            m = RE_COUNT.search(txt)
            if m:
                out["count"] = {"n": int(_num(m.group(1)) or 1), "s": s + m.start(1), "e": s + m.end(1),
                                "remaining": txt[m.start():m.start() + 6].startswith("الباقی")}
        if "tons" not in out:
            m = RE_TONS.search(txt)
            if m and _num(m.group(2)):
                out["tons"] = {"amount": _num(m.group(2)), "bound": "max" if m.group(1) else "eq",
                               "s": s + m.start(2), "e": s + m.end(2)}
        if "exit" not in out:
            m = RE_EXIT.search(txt)
            if m:
                tail = txt[m.end():m.end() + 24]
                hit = [p for p in GAZ.find_places(tail) if p["kind"] == "border" and p["s"] <= 6]
                if hit:
                    p = hit[0]
                    out["exit"] = {**p, "s": s + m.end() + p["s"], "e": s + m.end() + p["e"], "ambiguous": False}
        if "exit_any" not in out and RE_EXIT_ANY.search(txt):
            out["exit_any"] = True
        if "seal" not in out:
            for rx, kind in ((RE_UNSEAL, "unseal"), (RE_SEAL, "seal")):
                m = rx.search(txt)
                if m:
                    hit = [p for p in GAZ.find_places(txt[m.end():m.end() + 20]) if p["s"] <= 2]
                    if hit:
                        p = hit[0]
                        out["seal"] = {**p, "seal_kind": kind, "s": s + m.end() + p["s"], "e": s + m.end() + p["e"]}
                    else:
                        out["seal"] = {"seal_kind": kind, "s": s + m.start(), "e": s + m.end()}
                    break
        if "rate" not in out:
            m = RE_RATE_FX.search(txt) or RE_RATE_Q.search(txt)
            if m:
                fx = m.re is RE_RATE_FX
                out["rate"] = {"currency" if fx else "quality": m.group(1), "fx": fx, "s": s + m.start(), "e": s + m.end()}
        if "recurring" not in out:
            m = RE_RECUR.search(txt)
            if m:
                out["recurring"] = {"s": s + m.start(), "e": s + m.end()}
        if "urgent" not in out:
            m = RE_URGENT.search(txt)
            if m:
                out["urgent"] = {"phrase": m.group(0), "s": s + m.start(), "e": s + m.end()}
        if "trade" not in out:
            m = RE_TRADE.search(txt)
            if m:
                out["trade"] = m.group(0)
        if "jdate" not in out:
            m = RE_JDATE.search(txt)
            if m:
                out["jdate"] = m.group(0)
    return out


def _intl(o, d, attrs):
    """تشخیص بین‌المللی بودن یک قطعه + دلیل قابل نمایش."""
    if attrs.get("exit"):
        return True, "خروج از مرز " + attrs["exit"]["name"]
    if attrs.get("exit_any"):
        return True, "مرز خروج دلخواه"
    seal = attrs.get("seal")
    if seal and seal.get("seal_kind") == "seal" and (d or {}).get("country") != "IR":
        return True, "پلمپ گمرکی" + (" در " + seal["name"] if seal.get("name") else "")
    oc, dc = (o or {}).get("country"), (d or {}).get("country")
    foreign = [p for p in (o, d) if p and p.get("country") and p["country"] != "IR"]
    small = (attrs.get("vehicle") or {}).get("type") in SMALL_VEH
    if foreign and any(p.get("ambiguous") for p in foreign):
        if attrs.get("rate", {}).get("fx") or (attrs.get("trade") and not small):
            return True, "نام مبهم «" + foreign[0]["name"] + "» با نشانه " + (
                "کرایه ارزی" if attrs.get("rate", {}).get("fx") else "«" + attrs["trade"] + "»") + " تأیید شد"
        return None, "نام مکان خارجی مبهم («" + foreign[0]["name"] + "»)؛ نیازمند تأیید"
    if foreign and (attrs.get("vehicle") or {}).get("type") in SMALL_VEH:
        return None, "خودروی سبک (" + attrs["vehicle"]["label"] + ") برای مسیر خارجی نامحتمل؛ نیازمند تأیید"
    if (d or {}).get("kind") == "border" and dc == "IR" and oc == "IR":
        if small:
            return None, "خودروی سبک به گذرگاه مرزی " + d["name"] + "؛ احتمال تحویل داخلی؛ نیازمند تأیید"
        if d.get("code") in BORDER_TOWNS:
            return None, "مقصد شهر مرزی " + d["name"] + "؛ داخلی یا خارجی بودن نیازمند تأیید"
        return True, "مقصد گذرگاه مرزی " + d["name"]
    if oc and dc:
        return oc != dc, ("مبدأ " + oc + " / مقصد " + dc)
    if (oc and oc != "IR") or (dc and dc != "IR"):
        return True, "یک سر مسیر خارج از ایران"
    if attrs.get("rate", {}).get("fx"):
        return True, "کرایه ارزی"
    if attrs.get("trade") and "ترانزیت" not in attrs.get("trade", ""):
        return True, "واژه " + attrs["trade"]
    if oc == "IR" or dc == "IR":
        return False, "سر دیگر مسیر نامشخص؛ داخلی فرض شد"
    return None, "مسیر نامشخص"


def parse(raw: str, post_type: str = None) -> dict:
    n = normalize(raw or "")
    t = n.text
    lines = _lines(t)
    places = GAZ.find_places(t)
    res = {"kind": "noise", "segments": [], "closed": False, "remaining": None, "poster": {}, "reasons": [],
           "_n": n, "_lines": lines}
    if post_type == "service" or RE_SERVICE.search(t[:80]):
        res["kind"] = "service"
        res["reasons"].append("پیام سنجاق/سرویس؛ تکرار پست دیگر")
        return res
    m = RE_PLATFORM.search(t)
    if m:
        res["poster"] = {"type": "platform", "s": m.start(), "e": m.end()}
    else:
        m = RE_FORWARDER.search(t)
        if m:
            res["poster"] = {"type": "forwarder", "s": m.start(), "e": m.end()}
        elif RE_BROKER.search(t):
            res["poster"] = {"type": "broker"}
    # نقش خطوط: مسیر / ویژگی / امضا
    footer_from = None
    segs = []
    lab = _labeled(lines, places)          # v2.6.2: کارت برچسبدار «مبدا: … / مقصد: …» (تصویر asanbar، bijack)
    if lab:
        segs.append(lab)
    for ln in lines:
        if not ln.text.strip() or ln.role:
            continue
        if RE_FOOTER_ONLY.search(ln.text):
            ln.role = "footer"
            if footer_from is None and segs:
                footer_from = ln.i
            continue
        r = _route(ln, places)
        if r and not (footer_from is not None and ln.i >= footer_from):
            o, d, how = r
            ln.role = "route"
            segs.append({"lines": [ln], "attr_lines": [], "origin": o, "dest": d, "how": how})
            continue
        if RE_PHONE_LINE.search(ln.text) or RE_SIGNATURE.search(ln.text.strip()):
            ln.role = "footer"
            if footer_from is None and segs:
                footer_from = ln.i
            continue
        if footer_from is not None and ln.i > footer_from:
            ln.role = "footer"
            continue
        ln.role = "attr" if segs else "header"
        if segs:
            segs[-1]["attr_lines"].append(ln)
    header = [ln for ln in lines if ln.role == "header" and ln.text.strip()]
    footer = [ln for ln in lines if ln.role == "footer"]
    shared_tail = []
    if len(segs) > 1 and all(not s["attr_lines"] for s in segs[:-1]) and segs[-1]["attr_lines"]:
        shared_tail, segs[-1]["attr_lines"] = segs[-1]["attr_lines"], []
    shared = [(ln.s, ln.e) for ln in header + shared_tail]
    for sg in segs:
        own = [(ln.s, ln.e) for ln in sg["lines"] + sg["attr_lines"]]
        sg["attrs"] = _scan_attrs(t, own + shared)
        if not sg.get("cargo_text"):
            for ln in sg["lines"] + sg["attr_lines"]:
                m = RE_LABEL.match(ln.text)
                if m and re.sub(r"\s+", " ", m.group(1)) in LAB_CARGO:
                    sg["cargo_text"] = {"text": m.group(2), "s": ln.s + m.start(2), "e": ln.s + m.end(2)}
                    break
        if sg.get("cargo_text"):
            sg["attrs"]["cargo_text"] = sg["cargo_text"]
        sg["intl"], sg["intl_reason"] = _intl(sg["origin"], sg["dest"], sg["attrs"])
        sg["span"] = (sg["lines"][0].s, (sg["attr_lines"] or sg["lines"])[-1].e)
    res["segments"] = segs
    res["_shared"] = header + shared_tail
    res["_footer"] = footer
    closed = RE_CLOSED.search(t)
    rem = RE_REMAIN.search(t)
    if rem:
        res["remaining"] = int(_num(rem.group(1)) or 0)
    has_loadcue = bool(RE_VEH.search(t) or RE_TONS.search(t) or RE_LOADWORD.search(t) or res["poster"] or RE_URGENT.search(t))
    if closed and (not segs or closed.start() < 40):
        res["kind"], res["closed"] = "status", True
        res["reasons"].append("پیام وضعیت: «" + closed.group(0) + "»")
    elif RE_CAPACITY.search(t) and res["poster"].get("type") != "platform":
        res["kind"] = "capacity"
        res["reasons"].append("نشانه عرضه ظرفیت: «" + RE_CAPACITY.search(t).group(0) + "»")
    elif segs and has_loadcue:
        res["kind"] = "load"
        res["reasons"].append(str(len(segs)) + " مسیر بار در پست")
    elif not segs and (RE_HASHTAG_VEH.search(t) or (post_type in ("photo", "video") and len(t) < 120
                                                    and RE_LOADWORD.search(t))):
        res["kind"] = "needs_ocr"
        res["reasons"].append("پست تصویری؛ جزئیات بار در تصویر است (نیازمند OCR یا بازبینی)")
    else:
        res["reasons"].append("نشانه بار یا مسیر یافت نشد")
    return res


def segment_texts(res: dict, raw: str) -> list:
    """متن خام هر قطعه برای ساخت شاهد مستقل: سرخط مشترک + خطوط قطعه + ویژگی‌های مشترک + امضا/تماس."""
    n = res["_n"]

    def rw(ln):
        rs = n.raw_span(ln.s, ln.e) if ln.e > ln.s else None
        return raw[rs[0]:rs[1]] if rs else ""

    shared = [rw(ln) for ln in res["_shared"]]
    foot = [rw(ln) for ln in res["_footer"]]
    out = []
    for sg in res["segments"]:
        body = [rw(ln) for ln in sg["lines"] + sg["attr_lines"]]
        out.append("\n".join(x for x in shared[:1] + body + shared[1:] + foot if x.strip()))
    return out


# ---------------------------------------------------------------- اتصال به خط لوله
def _put(F, n, name, value, s, e, conf, spans=None):
    rs = n.raw_span(s, e)
    if not rs or value in (None, "", {}, []):
        return
    f = {"value": value, "span": list(rs), "src": "loadboard", "conf": round(conf, 2)}
    if spans:
        f["spans"] = [list(x) for x in (n.raw_span(a, b) for a, b in spans) if x]
    F[name] = f


def _pv(p):
    return {"code": p["code"], "name": p["name"], "country": p["country"], "kind": p["kind"],
            "locode_verified": p.get("locode_verified", False)}


def enrich(raw: str, fields: dict, cls: dict, tier: str = None, post_type: str = None) -> dict:
    """نتیجه تجزیه‌گر را با فیلدها و دسته‌بندی قواعد عمومی ترکیب می‌کند.

    خروجی: {"kind","fields","cls","intl","intl_reason","closed","segments_n"}
    قواعد: فقط برای رده C/D (پیام‌رسان و بازارگاه)؛ اسناد رسمی رده A/B دست‌نخورده می‌مانند.
    """
    out = {"kind": None, "fields": fields, "cls": cls, "intl": None, "intl_reason": None,
           "closed": False, "segments_n": 0, "intl_segments": 0}
    if tier not in (None, "C", "D"):
        return out
    res = parse(raw, post_type)
    out["kind"], out["closed"], out["segments_n"] = res["kind"], res["closed"], len(res["segments"])
    out["intl_segments"] = sum(1 for sg in res["segments"] if sg["intl"])
    F = dict(fields)
    n = res["_n"]
    cls = dict(cls or {})
    reasons = list(cls.get("reasons") or [])
    if res["segments"]:
        sg = res["segments"][0]
        o, d, a = sg["origin"], sg["dest"], sg["attrs"]
        if res["kind"] == "load":        # تجزیهگر خطمحور برای پست اعلام بار مقدم است (فهرست چندمسیره)
            for k in ("origin", "destination", "route_text"):
                F.pop(k, None)
        if "origin" not in F and o.get("code"):
            _put(F, n, "origin", _pv(o), o["s"], o["e"], 0.85)
        if "destination" not in F and d.get("code"):
            _put(F, n, "destination", _pv(d), d["s"], d["e"], 0.85)
        unk = [(k, p) for k, p in (("origin", o), ("destination", d)) if not p.get("code")]
        if unk:
            val = {k: p["name"] for k, p in unk}
            val["assumed_country"] = "IR"
            _put(F, n, "route_text", val, unk[0][1]["s"], unk[0][1]["e"], 0.5,
                 spans=[(p["s"], p["e"]) for _, p in unk])
        if a.get("exit") and "customs_or_border" not in F:
            _put(F, n, "customs_or_border", _pv(a["exit"]), a["exit"]["s"], a["exit"]["e"], 0.9)
        if a.get("seal"):
            sv = {"kind": a["seal"]["seal_kind"]}
            if a["seal"].get("code"):
                sv.update(_pv(a["seal"]))
            _put(F, n, "customs_seal", sv, a["seal"]["s"], a["seal"]["e"], 0.8)
        v = a.get("vehicle")
        if v:
            vv = {"type": v["type"], "label": v["label"], "capacity_t": v["capacity_t"]}
            if a.get("reefer") is not None:
                vv["reefer"] = a["reefer"]
            if a.get("body"):
                vv["body"] = a["body"]
            if a.get("count"):
                vv["count"] = a["count"]["n"]
                vv["remaining"] = a["count"]["remaining"]
            _put(F, n, "vehicle", vv, v["s"], v["e"], 0.9)
            if "equipment" not in F:
                eqt = "reefer" if a.get("reefer") else ("tent" if v["type"] == "tent" or a.get("body") == "چادری" else "truck")
                _put(F, n, "equipment", {"type": eqt, "vehicle": v["type"], "inferred": True}, v["s"], v["e"], 0.7)
            if "mode" not in F:
                F["mode"] = {"value": "road", "span": list(n.raw_span(v["s"], v["e"])), "src": "loadboard",
                             "conf": 0.8, "inferred": True}
        tn = a.get("tons")
        if tn and "quantity" not in F:
            _put(F, n, "quantity", {"amount": tn["amount"], "unit": "ton", "tons": tn["amount"], "bound": tn["bound"]},
                 tn["s"], tn["e"], 0.85)
        if "quantity" not in F and v:
            cnt = (a.get("count") or {}).get("n") or 1
            _put(F, n, "quantity_est", {"tons": round(v["capacity_t"] * cnt, 1), "estimated": True,
                                        "basis": str(cnt) + " × " + v["label"] + " (ظرفیت معمول " + str(v["capacity_t"]) + " تن)"},
                 v["s"], v["e"], 0.4)
        if a.get("cargo_text") and "commodity" not in F:
            _put(F, n, "cargo_text", a["cargo_text"]["text"], a["cargo_text"]["s"], a["cargo_text"]["e"], 0.8)
        if a.get("recurring"):
            _put(F, n, "recurring", True, a["recurring"]["s"], a["recurring"]["e"], 0.8)
        if a.get("urgent"):
            _put(F, n, "urgency", a["urgent"]["phrase"], a["urgent"]["s"], a["urgent"]["e"], 0.8)
        if a.get("rate"):
            rv = {k: v2 for k, v2 in a["rate"].items() if k not in ("s", "e")}
            _put(F, n, "rate_hint", rv, a["rate"]["s"], a["rate"]["e"], 0.8)
        out["intl"], out["intl_reason"] = sg["intl"], sg["intl_reason"]
    m = RE_PLATFORM_REF.search(n.text)        # v2.6.3: شناسه بار سامانه اعلام بار = هویت قطعی برای حذف تکرار
    if m:
        _put(F, n, "platform_ref", m.group(1) + ":" + m.group(2), m.start(), m.end(), 1.0)
    if res["poster"].get("type") and res["poster"].get("s") is not None:
        _put(F, n, "poster_type", res["poster"]["type"], res["poster"]["s"], res["poster"]["e"], 0.8)
    # دسته‌بندی
    from .classify import DEMAND_SHIPPER, DEMAND_BROKER, SUPPLY_OR_OTHER
    lab = cls.get("label")
    if res["kind"] == "load":
        pt = res["poster"].get("type")
        if pt == "platform":
            lab, p = DEMAND_SHIPPER, 0.72
            reasons.append("بار مشتری در سامانه اعلام بار (شناسه بار در پیوند سامانه)")
        elif pt in ("forwarder", "broker") or len(res["segments"]) >= 3 or not F.get("issuer"):
            lab, p = DEMAND_BROKER, 0.78
            reasons.append("اعلام بار توسط " + {"forwarder": "شرکت حمل‌ونقل", "broker": "باربری/کانال اعلام بار"}.get(
                pt, "ناشر بدون نام صاحب بار"))
        else:
            p = max(cls.get("p") or 0.6, 0.6)
            if lab == SUPPLY_OR_OTHER:
                lab = DEMAND_SHIPPER
        cls.update({"label": lab, "p": round(p, 3), "conf": round(max(cls.get("conf") or 0, 0.7), 3)})
    elif res["kind"] == "noise" and lab in (DEMAND_SHIPPER, DEMAND_BROKER) and (F.get("origin") or F.get("destination")):
        out["kind"] = "generic"      # قالب اعلام بار نیست ولی قواعد عمومی مسیر و تقاضا را دیده‌اند → تصمیم همان قواعد
    elif res["kind"] == "needs_ocr" and RE_LOAD_HASHTAG.search(n.text):
        cls.update({"label": DEMAND_SHIPPER, "p": 0.5, "conf": 0.6})     # «بار #تریلی» اعلام بار است؛ تا OCR وارد امتیاز نمیشود
        reasons.append("پست تصویری اعلام بار؛ جزئیات در تصویر")
    elif res["kind"] in ("capacity", "status", "service", "noise", "needs_ocr"):
        cls.update({"label": SUPPLY_OR_OTHER, "p": 0.85 if res["kind"] != "noise" else 0.7,
                    "conf": 0.8 if res["kind"] != "noise" else max(cls.get("conf") or 0.5, 0.5)})
    reasons += ["تجزیه‌گر اعلام بار: " + r for r in res["reasons"]]
    if out["intl_reason"]:
        reasons.append("بین‌المللی: " + out["intl_reason"])
    cls["reasons"] = reasons
    cls["loadboard_kind"] = out["kind"]
    out["fields"], out["cls"] = F, cls
    return out
