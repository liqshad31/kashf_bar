"""مجموعه طلایی ۵۰۰ پستی برای سنجش موتور v2.6 روی داده واقعی (بخش ۱۶ سند فنی).

چرا ماژول تازه: labeling.py (v2.3) فقط استخراج عمومی و دستهبندی را میسنجد؛ نوع پست، تفکیک چندمسیره، خودرو،
بینالمللی بودن و مرز خروج — یعنی همان چیزهایی که در داده واقعی تعیینکنندهاند — را نمیسنجد، و حذف نزدیکتکراری آن
(SimHash) تقریباً همه پستهای قالبی bijack را حذف میکند.

طراحی:
  • واحد برچسب = یک پست، همانطور که در کانال دیده میشود (کور: پیشبینی سامانه نمایش داده نمیشود).
  • نمونهگیری طبقهای: کانال × نوع پیشبینیشده × بینالمللی؛ حداقل در هر طبقه، سهم «موارد دشوار» (نامطمئن، چندمسیره،
    بینالمللی، مرزی) و سقف سهم هر کانال تا bijack (۹۷٪ داده) نمونه را نبلعد. حذف فقط تکرار دقیق متن.
  • دو برچسبگذار: هر کدام ۳۰۰ پست؛ ۱۰۰ پست مشترک برای کاپای کوهن (معیار پذیرش ≥ ۰٫۸).
  • تقسیم ثابت ۸۰٪ اصلاح (tune) / ۲۰٪ آزمون نهایی (holdout) با هش شناسه؛ فهرست خطا فقط برای tune.
  • هر برچسب: نوع پست، دسته، تعداد مسیر، تعداد مسیر بینالمللی و برای مسیر اول: مبدأ، مقصد، بینالمللی، مرز خروج،
    خودرو، یخچالی، تن.
  • خروجی سنجش: دقت/F1 هر مورد با بازه اطمینان bootstrap، ماتریس درهمریختگی، recall صاحب بار، و مقایسه با معیار پذیرش.
"""
import hashlib
import html
import json
import os
import random
import re
from collections import Counter, defaultdict

from . import RULES_VERSION, VERSION as ENGINE_VERSION
from .normalize import norm_text
from .util import utcnow, iso

KINDS = {"load": "اعلام بار (مسیر مشخص)", "capacity": "عرضه ظرفیت / کامیون خالی", "status": "وضعیت (تمام شد، پر شد…)",
         "image": "تصویری — جزئیات فقط در عکس", "service": "سنجاق / سرویس / تبلیغ کانال", "noise": "بیربط"}
CLASSES = {"DEMAND_SHIPPER": "صاحب بار / سامانه اعلام بار", "DEMAND_BROKER": "واسطه / شرکت حمل / باربری",
           "SUPPLY_OR_OTHER": "بدون تقاضای بار"}
TRI = {"yes": "بله", "no": "خیر", "unsure": "نامشخص"}
VEH = {"": "—", "trailer": "تریلی/کشنده", "transit_truck": "ترانزیت", "single": "تک", "tandem": "جفت",
       "ten_wheeler": "ده چرخ", "khavar": "خاور", "nissan": "نیسان", "pickup": "وانت", "arisan": "آریسان", "dump": "کمپرسی",
       "tanker": "تانکر", "flatbed": "کفی", "tent": "چادری", "lowbed": "کمرشکن", "other": "سایر"}
VEH_FAMILY = {"truck": "single", "light_truck": "khavar", "mazda": "pickup", "peykan": "pickup", "sideloader": "tent",
              "dropside": "flatbed", "bulk_tanker": "tanker", "six_wheeler": "khavar"}
ACCEPT = {"kind_macro_f1": 0.85, "class_macro_f1": 0.85, "shipper_recall": 0.90, "route_acc": 0.85, "intl_f1": 0.85,
          "kappa": 0.80}
GUIDE = """
<h3>راهنمای برچسبگذاری (پیش از شروع بخوانید)</h3>
<ol>
<li><b>نوع پست</b> را از روی متن تعیین کنید، نه از روی نام کانال. «اعلام بار» یعنی دستکم یک مسیر مشخص (مبدأ و مقصد) برای باری که
باید حمل شود. «عرضه ظرفیت» یعنی راننده/ناوگان دنبال بار است. اگر متن فقط «بار #تریلی + تلفن» است و جزئیات در عکس است: «تصویری».</li>
<li><b>دسته</b>: اگر سامانه اعلام بار (مثل bijack با پیوند customer-cargo) یا صاحب کالا مستقیم اعلام کرده: «صاحب بار».
اگر شرکت حملونقل، باربری، دفتر اعلام بار یا شخصی که بار دیگران را پخش میکند: «واسطه». ظرفیت، وضعیت، بیربط: «بدون تقاضا».
پست تصویری «بار #تریلی» یک سامانه اعلام بار، اعلام بار است → «صاحب بار / سامانه».</li>
<li><b>تعداد مسیر</b>: هر خط «X به Y» یک مسیر است. «تعداد مسیر بینالمللی»: مسیرهایی که از مرز ایران عبور میکنند
(مقصد/مبدأ خارجی، «خروج سرو/بازرگان/…»، «پلمپ ارومیه» برای بار خارجی، کرایه ارزی). مقصد «گذرگاه مرزی» (چزابه، شلمچه، خسروی، ریمدان…)
برای تریلی معمولاً بینالمللی است؛ اگر از متن مطمئن نیستید «نامشخص».</li>
<li><b>بینالمللی (بخش ۴)</b> فقط درباره <u>مسیر اول</u> است؛ مسیرهای بعدی را فقط در «تعداد مسیر بینالمللی» بشمارید.</li>
<li><b>مسیر اول</b>: اولین مسیر پست را همانطور که در متن آمده بنویسید (مثلاً «اصفهان» و «حاج عمران»). نام استان («سیستان بلوچستان») هم قبول است.</li>
<li><b>خودرو</b>: نوع خودروی درخواستی برای مسیر اول؛ «ترانزیت» در «ناوگان: ترانزیت» نوع کامیون است. <b>تن</b>: فقط اگر در متن عدد آمده (حدس نزنید).</li>
<li>اگر متن ناقص یا مبهم است، «نامشخص» بزنید و در توضیح بنویسید چرا. هر پست را مستقل از پستهای دیگر برچسب بزنید.</li>
</ol>
<p>میانبرها: <b>۱ تا ۶</b> نوع پست · <b>q w e</b> دسته · <b>y n u</b> بینالمللی مسیر اول · <b>Enter</b> ذخیره و بعدی · <b>←/→</b> قبلی/بعدی.
پیشرفت در همین مرورگر ذخیره میشود؛ در پایان «خروجی JSON» را بزنید و فایل را بفرستید.</p>
"""


def split_of(doc_id: str) -> str:
    return "tune" if int(hashlib.sha1(doc_id.encode()).hexdigest(), 16) % 100 < 80 else "holdout"


# ---------------------------------------------------------------- پیشبینی سامانه برای یک پست
def predict(text, date=None, post_type=None):
    from .telegram import analyze_post
    a = analyze_post(text or "", date, post_type)
    F = a["fields"]
    v = lambda k, sub=None: (((F.get(k) or {}).get("value") or {}).get(sub) if sub else (F.get(k) or {}).get("value"))
    rt = v("route_text") or {}
    kind = {"needs_ocr": "image", "generic": "load"}.get(a["post_kind"], a["post_kind"] or "noise")
    veh = (v("vehicle") or {}).get("type") or ""
    q = v("quantity") or {}
    return {"kind": kind, "class": a["cls"], "n_routes": a["segments"] or (1 if kind == "load" else 0),
            "n_intl": a["intl_segments"] or 0,
            "origin": v("origin", "name") or rt.get("origin") or "", "destination": v("destination", "name") or rt.get("destination") or "",
            "intl": ({1: "yes", 0: "no"}.get(a.get("intl_first", a["international"]), "unsure") if a["post_kind"] == "load"
                     else {1: "yes", 0: "no"}.get(a["international"], "unsure")) if kind == "load" else "no",
            "border": v("customs_or_border", "name") or "", "vehicle": VEH_FAMILY.get(veh, veh),
            "reefer": "yes" if (v("vehicle") or {}).get("reefer") else "no", "tons": q.get("tons")}


# ---------------------------------------------------------------- نمونهگیری
def sample(store, n=500, seed=42, min_per_stratum=8, hard_frac=0.35, max_channel_frac=0.4, overlap=100, since=None):
    rnd = random.Random(seed)
    rows = store.q("SELECT channel, msg_id, date, text, media, post_kind, international, segments_n, intl_segments "
                   "FROM telegram_posts WHERE text IS NOT NULL AND text<>''" + (" AND date>=?" if since else "") +
                   " ORDER BY channel, msg_id", (since,) if since else ())
    seen, uniq = set(), []
    for r in rows:
        h = hashlib.sha1(re.sub(r"\s+", " ", norm_text(r["text"])).encode()).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        r["doc_id"] = f"tg:{r['channel']}/{r['msg_id']}"
        uniq.append(r)
    strata = defaultdict(list)
    for r in uniq:
        strata[(r["channel"], r["post_kind"] or "?", r["international"])].append(r)
    cap = max(1, int(n * max_channel_frac))
    per_ch = Counter()
    chosen = {}

    def take(r):
        if r["doc_id"] in chosen or per_ch[r["channel"]] >= cap or len(chosen) >= n:
            return False
        chosen[r["doc_id"]] = r
        per_ch[r["channel"]] += 1
        return True
    for k in sorted(strata, key=str):
        for r in rnd.sample(strata[k], min(min_per_stratum, len(strata[k]))):
            take(r)
    hard = [r for r in uniq if r["doc_id"] not in chosen and (r["international"] is None and r["post_kind"] == "load"
            or (r["segments_n"] or 0) >= 2 or r["international"] == 1 or r["post_kind"] in ("capacity", "status", "generic"))]
    rnd.shuffle(hard)
    quota = int(n * hard_frac)
    for r in hard:
        if quota <= 0:
            break
        quota -= take(r)
    rest = [r for r in uniq if r["doc_id"] not in chosen]
    rnd.shuffle(rest)
    for r in rest:
        if len(chosen) >= n:
            break
        take(r)
    if len(chosen) < n:             # کانالهای دیگر تمام شدند → سقف کانال فقط به اندازه کمبود شل میشود
        for r in rest:
            if len(chosen) >= n:
                break
            if r["doc_id"] not in chosen:
                chosen[r["doc_id"]] = r
                per_ch[r["channel"]] += 1
    docs = [{"doc_id": r["doc_id"], "channel": r["channel"], "text": r["text"], "published_at": r["date"],
             "post_type": ((r["media"] or "").split(",")[0] or "text"), "split": split_of(r["doc_id"]),
             "stratum": f"{r['channel']}|{r['post_kind']}|{r['international']}"} for r in chosen.values()]
    rnd.shuffle(docs)
    ov = set(d["doc_id"] for d in docs[:min(overlap, len(docs) // 3)])
    uniq_rest = [d for d in docs if d["doc_id"] not in ov]
    half = len(uniq_rest) // 2
    for d in docs:
        d["assign"] = "AB" if d["doc_id"] in ov else ("A" if d in uniq_rest[:half] else "B")
    return docs


def manifest(docs, seed=42):
    return {"created_at": iso(utcnow()), "engine_version": ENGINE_VERSION, "rules_version": RULES_VERSION, "seed": seed,
            "n": len(docs), "by_channel": dict(Counter(d["channel"] for d in docs)),
            "by_assign": dict(Counter(d["assign"] for d in docs)), "by_split": dict(Counter(d["split"] for d in docs)),
            "by_stratum": dict(Counter(d["stratum"] for d in docs)),
            "sha256": hashlib.sha256(json.dumps([d["doc_id"] for d in docs]).encode()).hexdigest()}


# ---------------------------------------------------------------- میزکار HTML آفلاین
def workbench_html(docs, labeler, out_path):
    mine = [{"doc_id": d["doc_id"], "text": d["text"], "date": (d.get("published_at") or "")[:10], "channel": d["channel"],
             "post_type": d.get("post_type")} for d in docs if labeler in d["assign"]]
    opts = lambda m, name: "".join(f"<label><input type='radio' name='{name}' value='{k}'> {html.escape(v)}</label> " for k, v in m.items())
    vopt = "".join(f"<option value='{k}'>{html.escape(v)}</option>" for k, v in VEH.items())
    page = f"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>برچسبگذاری {labeler}</title>
<style>body{{font-family:Vazirmatn,Tahoma,sans-serif;margin:0;background:#f4f6f8}}header{{background:#1F4E78;color:#fff;padding:10px 16px}}
main{{display:flex;gap:14px;padding:14px}}#post{{flex:1;background:#fff;border-radius:8px;padding:14px;white-space:pre-wrap;line-height:1.9;
font-size:1.05em;max-height:78vh;overflow:auto}}#form{{flex:1;background:#fff;border-radius:8px;padding:14px}}fieldset{{border:1px solid #dde;margin:6px 0;border-radius:6px}}
legend{{font-weight:bold;color:#1F4E78}}label{{display:inline-block;margin:2px 8px 2px 0}}input[type=text],input[type=number],select{{padding:4px}}
button{{padding:7px 14px;margin:4px;border:0;border-radius:6px;background:#2E7D4F;color:#fff;cursor:pointer}}.muted{{color:#777}}
#guide{{background:#fff;margin:14px;padding:6px 16px;border-radius:8px}}.done{{color:#2E7D4F}}</style></head><body>
<header><b>برچسبگذاری کور — برچسبگذار {labeler}</b> · <span id="prog"></span> ·
<button onclick="exp()">خروجی JSON</button><button onclick="document.getElementById('guide').hidden^=1">راهنما</button></header>
<div id="guide">{GUIDE}</div>
<main><div><div class="muted" id="meta"></div><div id="post"></div></div><div id="form">
<fieldset><legend>۱. نوع پست</legend>{opts(KINDS, 'kind')}</fieldset>
<fieldset><legend>۲. دسته</legend>{opts(CLASSES, 'class')}</fieldset>
<fieldset><legend>۳. مسیرها</legend>تعداد مسیر <input type="number" min="0" id="n_routes" style="width:60px">
 · بینالمللی <input type="number" min="0" id="n_intl" style="width:60px"></fieldset>
<fieldset><legend>۴. مسیر اول</legend>مبدأ <input type="text" id="origin" size="14"> مقصد <input type="text" id="destination" size="14"><br>
بینالمللی: {opts(TRI, 'intl')}<br>مرز خروج <input type="text" id="border" size="10"> خودرو <select id="vehicle">{vopt}</select>
 یخچالی: {opts({'yes': 'بله', 'no': 'خیر'}, 'reefer')} تن <input type="number" step="0.1" id="tons" style="width:70px"></fieldset>
<fieldset><legend>توضیح</legend><input type="text" id="note" size="50"></fieldset>
<button onclick="save(1)">ذخیره و بعدی (Enter)</button><button onclick="go(-1)" style="background:#888">قبلی</button>
<span id="st" class="done"></span></div></main>
<script>
const DOCS={json.dumps(mine, ensure_ascii=False)};const KEY="fmvp_gold_{labeler}_"+DOCS.length;
let L=JSON.parse(localStorage.getItem(KEY)||"{{}}"),i=0;const R=["kind","class","intl","reefer"],T=["n_routes","n_intl","origin","destination","border","vehicle","tons","note"];
function show(){{const d=DOCS[i];document.getElementById("post").textContent=d.text;
document.getElementById("meta").textContent=(i+1)+" / "+DOCS.length+" · "+d.channel+" · "+d.date+" · "+d.post_type+" · "+d.doc_id;
const l=L[d.doc_id]||{{}};R.forEach(n=>document.querySelectorAll("input[name="+n+"]").forEach(x=>x.checked=(x.value===l[n])));
T.forEach(n=>document.getElementById(n).value=(l[n]??""));document.getElementById("st").textContent=L[d.doc_id]?"✔ ذخیرهشده":"";
document.getElementById("prog").textContent=Object.keys(L).length+" از "+DOCS.length+" برچسب خورده";}}
function cur(){{const l={{}};R.forEach(n=>{{const x=document.querySelector("input[name="+n+"]:checked");if(x)l[n]=x.value;}});
T.forEach(n=>{{const v=document.getElementById(n).value.trim();if(v!=="")l[n]=v;}});return l;}}
function save(next){{const l=cur();if(!l.kind||!l.class){{alert("نوع پست و دسته لازم است");return;}}l.at=new Date().toISOString();
L[DOCS[i].doc_id]=l;localStorage.setItem(KEY,JSON.stringify(L));if(next)go(1);else show();}}
function go(k){{i=Math.max(0,Math.min(DOCS.length-1,i+k));show();}}
function exp(){{const out={{labeler:"{labeler}",exported_at:new Date().toISOString(),labels:L}};
const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{{type:"application/json"}}));
a.download="gold_labels_{labeler}.json";a.click();}}
const KM={{"1":"load","2":"capacity","3":"status","4":"image","5":"service","6":"noise","۱":"load","۲":"capacity","۳":"status","۴":"image","۵":"service","۶":"noise"}},
CM={{q:"DEMAND_SHIPPER",w:"DEMAND_BROKER",e:"SUPPLY_OR_OTHER"}},IM={{y:"yes",n:"no",u:"unsure"}};
document.addEventListener("keydown",ev=>{{if(["INPUT","SELECT"].includes(ev.target.tagName)&&ev.target.type!=="radio"){{if(ev.key==="Enter")save(1);return;}}
const pick=(n,v)=>{{const x=document.querySelector("input[name="+n+"][value="+v+"]");if(x)x.checked=true;}};
if(KM[ev.key])pick("kind",KM[ev.key]);else if(CM[ev.key])pick("class",CM[ev.key]);else if(IM[ev.key])pick("intl",IM[ev.key]);
else if(ev.key==="Enter")save(1);else if(ev.key==="ArrowLeft")go(1);else if(ev.key==="ArrowRight")go(-1);}});
i=Math.max(0,DOCS.findIndex(d=>!L[d.doc_id]));if(i<0)i=0;show();
</script></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return {"labeler": labeler, "docs": len(mine), "path": out_path}


# ---------------------------------------------------------------- نسخه Excel (برای کسی که مرورگر آفلاین نمیخواهد)
COLS = ["doc_id", "کانال", "تاریخ", "متن پست", "نوع پست", "دسته", "تعداد مسیر", "مسیر بینالمللی", "مبدأ", "مقصد",
        "بینالمللی؟", "مرز خروج", "خودرو", "یخچالی", "تن", "توضیح"]


def workbook_xlsx(docs, labeler, out_path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "برچسب"
    ws.sheet_view.rightToLeft = True
    ws.append(COLS)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E78")
    mine = [d for d in docs if labeler in d["assign"]]
    for d in mine:
        t = d["text"] or ""
        ws.append([d["doc_id"], d["channel"], (d.get("published_at") or "")[:10], ("'" + t) if t[:1] in "=+-@" else t])
    n = len(mine) + 1
    for col, vals in (("E", KINDS), ("F", CLASSES), ("K", TRI), ("M", VEH), ("N", {"yes": 1, "no": 1})):
        dv = DataValidation(type="list", formula1='"' + ",".join(k for k in vals if k) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{n}")
    for col, w in zip("ABCDEFGHIJKLMNOP", (22, 14, 11, 60, 11, 16, 8, 8, 14, 14, 9, 10, 12, 7, 6, 24)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2, max_col=4):
        row[3].alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "E2"
    g = wb.create_sheet("راهنما")
    g.sheet_view.rightToLeft = True
    for k, v in (("نوع پست", " · ".join(f"{a}={b}" for a, b in KINDS.items())), ("دسته", " · ".join(f"{a}={b}" for a, b in CLASSES.items())),
                 ("بینالمللی؟", "yes / no / unsure"), ("خودرو", " · ".join(f"{a}={b}" for a, b in VEH.items() if a)),
                 ("قواعد", re.sub(r"<[^>]+>", "", GUIDE).strip())):
        g.append([k, v])
    g.column_dimensions["A"].width, g.column_dimensions["B"].width = 14, 140
    wb.save(out_path)
    return {"labeler": labeler, "docs": len(mine), "path": out_path}


def read_labels(path):
    """خروجی JSON میزکار یا فایل Excel برگشتی → {doc_id: labels}."""
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as f:
            j = json.load(f)
        return j.get("labels") or j
    from openpyxl import load_workbook
    ws = load_workbook(path, read_only=True, data_only=True)["برچسب"]
    it = ws.iter_rows(values_only=True)
    hdr = list(next(it))
    keys = {"نوع پست": "kind", "دسته": "class", "تعداد مسیر": "n_routes", "مسیر بینالمللی": "n_intl", "مبدأ": "origin",
            "مقصد": "destination", "بینالمللی؟": "intl", "مرز خروج": "border", "خودرو": "vehicle", "یخچالی": "reefer",
            "تن": "tons", "توضیح": "note"}
    out = {}
    for r in it:
        if not r or not r[0]:
            continue
        lab = {keys[h]: (str(v).strip() if v is not None else "") for h, v in zip(hdr, r) if h in keys and v not in (None, "")}
        if lab.get("kind") and lab.get("class"):
            out[str(r[0])] = lab
    return out


# ---------------------------------------------------------------- سنجش
def _nm(s):
    return re.sub(r"[\s\u200c\-]", "", norm_text(s or "")).replace("آ", "ا")


def _same_place(a, b):
    if not a and not b:
        return True
    if not a or not b:
        return False
    if _nm(a) == _nm(b) or _nm(a) in _nm(b) or _nm(b) in _nm(a):
        return True
    from .gazetteer import GAZ
    pa, pb = GAZ.lookup_place(a), GAZ.lookup_place(b)
    return bool(pa and pb and pa["code"] == pb["code"])


def _num(x):
    try:
        return float(str(x).replace("/", "."))
    except (TypeError, ValueError):
        return None


def _f1_macro(pairs, labels):
    out = {}
    for c in labels:
        tp = sum(1 for p, g in pairs if p == c and g == c)
        fp = sum(1 for p, g in pairs if p == c and g != c)
        fn = sum(1 for p, g in pairs if p != c and g == c)
        P = tp / (tp + fp) if tp + fp else 0.0
        R = tp / (tp + fn) if tp + fn else 0.0
        out[c] = {"precision": round(P, 3), "recall": round(R, 3), "f1": round(2 * P * R / (P + R), 3) if P + R else 0.0,
                  "support": tp + fn}
    present = [c for c in labels if out[c]["support"]]
    return round(sum(out[c]["f1"] for c in present) / len(present), 3) if present else None, out


def _boot(rows, fn, n=500, seed=7):
    if not rows:
        return None
    rnd = random.Random(seed)
    vals = sorted(x for x in (fn([rows[rnd.randrange(len(rows))] for _ in rows]) for _ in range(n)) if x is not None)
    return (round(vals[int(0.025 * len(vals))], 3), round(vals[max(0, int(0.975 * len(vals)) - 1)], 3)) if vals else None


def merge_labels(docs, labels_a, labels_b=None):
    """برچسب نهایی هر پست: برچسبگذار A، یا B؛ پستهای مشترک با اختلاف در نوع/دسته علامت «اختلاف» میخورند."""
    gold, disputes = [], []
    for d in docs:
        a, b = (labels_a or {}).get(d["doc_id"]), (labels_b or {}).get(d["doc_id"])
        lab = a or b
        if not lab:
            continue
        if a and b and (a.get("kind") != b.get("kind") or a.get("class") != b.get("class")):
            disputes.append({"doc_id": d["doc_id"], "A": a, "B": b})
            if not d.get("adjudicated"):
                continue
        gold.append({**d, "labels": lab})
    return gold, disputes


def evaluate(gold, split="tune", errors_limit=60):
    docs = [d for d in gold if (d.get("split") or split_of(d["doc_id"])) == split]
    rows = []
    for d in docs:
        p = predict(d["text"], d.get("published_at"), d.get("post_type"))
        rows.append((p, d["labels"], d))
    res = {"split": split, "n": len(rows), "engine_version": ENGINE_VERSION, "rules_version": RULES_VERSION, "at": iso(utcnow())}
    kp = [(p["kind"], g.get("kind")) for p, g, _ in rows]
    cp = [(p["class"], g.get("class")) for p, g, _ in rows]
    res["kind_macro_f1"], res["kind"] = _f1_macro(kp, list(KINDS))
    res["kind_macro_f1_ci"] = _boot(kp, lambda s: _f1_macro(s, list(KINDS))[0])
    res["class_macro_f1"], res["class"] = _f1_macro(cp, list(CLASSES))
    res["class_macro_f1_ci"] = _boot(cp, lambda s: _f1_macro(s, list(CLASSES))[0])
    res["shipper_recall"] = res["class"]["DEMAND_SHIPPER"]["recall"] if res["class"]["DEMAND_SHIPPER"]["support"] else None
    res["kind_confusion"] = {f"{g}→{p}": n for (p, g), n in Counter(kp).items() if p != g}
    loads = [(p, g, d) for p, g, d in rows if g.get("kind") == "load"]
    route_ok = [int(_same_place(p["origin"], g.get("origin")) and _same_place(p["destination"], g.get("destination")))
                for p, g, _ in loads if g.get("origin") or g.get("destination")]
    res["route_acc"] = round(sum(route_ok) / len(route_ok), 3) if route_ok else None
    res["route_acc_ci"] = _boot(route_ok, lambda s: sum(s) / len(s))
    nr = [int(str(p["n_routes"]) == str(g.get("n_routes"))) for p, g, _ in loads if g.get("n_routes") not in (None, "")]
    res["n_routes_acc"] = round(sum(nr) / len(nr), 3) if nr else None
    ip = [(p["intl"], g.get("intl")) for p, g, _ in loads if g.get("intl") in ("yes", "no")]
    tp = sum(1 for p, g in ip if p == "yes" and g == "yes")
    fp = sum(1 for p, g in ip if p == "yes" and g == "no")
    fn = sum(1 for p, g in ip if p != "yes" and g == "yes")
    P = tp / (tp + fp) if tp + fp else None
    R = tp / (tp + fn) if tp + fn else None
    res["intl"] = {"precision": P and round(P, 3), "recall": R and round(R, 3),
                   "f1": round(2 * P * R / (P + R), 3) if P and R else None, "support_yes": tp + fn,
                   "system_unsure_on_gold_yes": sum(1 for p, g in ip if p == "unsure" and g == "yes")}
    res["intl_f1"] = res["intl"]["f1"]
    vv = [int((p["vehicle"] or "") == VEH_FAMILY.get(g.get("vehicle", ""), g.get("vehicle", ""))) for p, g, _ in loads
          if g.get("vehicle")]
    res["vehicle_acc"] = round(sum(vv) / len(vv), 3) if vv else None
    tt = [int(_num(p["tons"]) is not None and abs(_num(p["tons"]) - _num(g["tons"])) <= 0.5) for p, g, _ in loads
          if _num(g.get("tons")) is not None]
    res["tons_acc"] = round(sum(tt) / len(tt), 3) if tt else None
    bb = [int(_same_place(p["border"], g.get("border"))) for p, g, _ in loads if g.get("border")]
    res["border_acc"] = round(sum(bb) / len(bb), 3) if bb else None
    res["acceptance"] = {k: {"target": v, "value": res.get(k), "pass": (res.get(k) is not None and res[k] >= v)}
                         for k, v in ACCEPT.items() if k != "kappa"}
    if split == "tune":            # روی آزمون نهایی فهرست خطا نوشته نمیشود (برای جلوگیری از تنظیم روی آن)
        errs = []
        for p, g, d in rows:
            why = []
            if p["kind"] != g.get("kind"):
                why.append(f"نوع: {g.get('kind')}→{p['kind']}")
            if p["class"] != g.get("class"):
                why.append(f"دسته: {g.get('class')}→{p['class']}")
            if g.get("kind") == "load" and (g.get("origin") or g.get("destination")) and not (
                    _same_place(p["origin"], g.get("origin")) and _same_place(p["destination"], g.get("destination"))):
                why.append(f"مسیر: {g.get('origin')}→{g.get('destination')} | سامانه: {p['origin']}→{p['destination']}")
            if g.get("intl") in ("yes", "no") and g.get("kind") == "load" and p["intl"] != g["intl"]:
                why.append(f"بینالمللی: {g['intl']}→{p['intl']}")
            if why:
                errs.append({"doc_id": d["doc_id"], "channel": d["channel"], "errors": why, "text": (d["text"] or "")[:200]})
        res["errors"] = errs[:errors_limit]
        res["errors_total"] = len(errs)
    return res


def agreement(docs, labels_a, labels_b):
    from .labeling import cohen_kappa
    common = [d["doc_id"] for d in docs if d["doc_id"] in labels_a and d["doc_id"] in labels_b]
    A, B = labels_a, labels_b
    k = {f: cohen_kappa([A[i].get(f) for i in common], [B[i].get(f) for i in common]) for f in ("kind", "class", "intl")}
    route = [int(_same_place(A[i].get("origin"), B[i].get("origin")) and _same_place(A[i].get("destination"), B[i].get("destination")))
             for i in common if A[i].get("kind") == "load" and B[i].get("kind") == "load"]
    return {"common": len(common), "kappa": k, "route_agreement": round(sum(route) / len(route), 3) if route else None,
            "pass": all(v is not None and v >= ACCEPT["kappa"] for v in (k["kind"], k["class"]))}


def report_md(res_tune, res_hold=None, agree=None):
    def pct(x):
        return "—" if x is None else f"{100 * x:.1f}٪"
    L = [f"# گزارش سنجش مجموعه طلایی — موتور {res_tune['engine_version']} ({res_tune['at'][:10]})", ""]
    if agree:
        L += [f"**توافق دو برچسبگذار** ({agree['common']} پست مشترک): کاپای نوع {agree['kappa']['kind']} · دسته {agree['kappa']['class']} · "
              f"بینالمللی {agree['kappa']['intl']} · توافق مسیر {pct(agree['route_agreement'])} — "
              + ("✅ قابل اتکا" if agree["pass"] else "⚠️ کمتر از ۰٫۸؛ راهنما را بازبینی و اختلافها را داوری کنید"), ""]
    L += ["| شاخص | هدف | اصلاح (tune) | آزمون نهایی (holdout) |", "|---|---|---|---|"]
    names = {"kind_macro_f1": "macro-F1 نوع پست", "class_macro_f1": "macro-F1 دسته", "shipper_recall": "recall صاحب بار",
             "route_acc": "دقت مسیر اول", "intl_f1": "F1 بینالمللی"}
    for k, nm in names.items():
        h = res_hold.get(k) if res_hold else None
        L.append(f"| {nm} | {pct(ACCEPT[k])} | {pct(res_tune.get(k))} | {pct(h)} |")
    for k, nm in (("vehicle_acc", "دقت خودرو"), ("tons_acc", "دقت تن (±۰٫۵)"), ("n_routes_acc", "دقت تعداد مسیر"), ("border_acc", "دقت مرز خروج")):
        L.append(f"| {nm} | — | {pct(res_tune.get(k))} | {pct(res_hold.get(k) if res_hold else None)} |")
    L += ["", f"بازه اطمینان ۹۵٪ (bootstrap) macro-F1 نوع: {res_tune.get('kind_macro_f1_ci')} · دسته: {res_tune.get('class_macro_f1_ci')} · "
              f"مسیر: {res_tune.get('route_acc_ci')}", "", "## بیشترین درهمریختگی نوع پست (برچسب→سامانه)"]
    for k, v in sorted(res_tune.get("kind_confusion", {}).items(), key=lambda x: -x[1])[:8]:
        L.append(f"- {k}: {v}")
    if res_tune.get("errors"):
        L += ["", f"## نمونه خطاها (فقط اصلاح؛ {res_tune['errors_total']} پست)"]
        for e in res_tune["errors"][:25]:
            L.append(f"- `{e['doc_id']}` — {'؛ '.join(e['errors'])}  \n  > {e['text'][:140].replace(chr(10), ' / ')}")
    return "\n".join(L)
