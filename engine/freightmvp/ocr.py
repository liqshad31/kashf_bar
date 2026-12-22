"""OCR پستهای تصویری اعلام بار (v2.6.2).

یافته از داده واقعی: ۱۱۸ پست asanbar فقط «بار #تریلی + تلفن» دارند و همه جزئیات در یک «کارت» ثابت ۶۴۰×۸۰۰ است:
مبدا / مقصد / کرایه / نوع بار / ناوگان / تماس (۱۲ کارت در tests/fixtures/ocr_gold_asanbar.json رونویسی شده است).

مسیر کار:
  ۱) تصویر هنگام جمعآوری دانلود و در بایگانی تغییرناپذیر با SHA-256 ذخیره میشود (نشانی CDN تلگرام چند روزه منقضی میشود).
  ۲) اگر قالب شناخته باشد (asanbar_card_v1): برش جداگانه هر ردیف مقدار + بزرگنمایی ۳× + آستانه Otsu → OCR تکخطی؛
     در غیر این صورت کل تصویر.
  ۳) موتور: tesseract (fas) از خط فرمان، یا مدل بینایی سازگار با OpenAI روی سرور خودتان (Qwen-VL و مانند آن
     با vLLM/Ollama)، یا «هیچ» (فقط صف رونویسی انسانی).
  ۴) کنترل ضدتوهم: تلفن کارت باید با تلفن زیرنویس پست یکی باشد؛ هشتگ خودرو زیرنویس با «ناوگان» سازگار باشد؛
     مبدأ و مقصد هر دو خوانده شوند. امتیاز اطمینان < آستانه → صف بررسی انسانی (/ocr)، نه موتور امتیاز.
  ۵) متن OCR + زیرنویس یک «شاهد» تازه میسازد (والد needs_ocr → ocr_done)؛ همه فیلدها بازه همین متن را دارند و
     src=ocr ثبت میشود. تصحیح انسانی کنار خروجی موتور ذخیره میشود تا دقت هر موتور قابل سنجش باشد (ocr-eval).
"""
import base64
import io
import json
import os
import re
import tempfile
import urllib.request
from datetime import timedelta

from .normalize import normalize, norm_text
from .util import utcnow, iso, jload, jdump, sha256_hex

SCHEMA = """
CREATE TABLE IF NOT EXISTS ocr_results(
  evidence_id TEXT PRIMARY KEY, photo_sha TEXT, template TEXT, engine TEXT, ocr_json TEXT, conf REAL, checks_json TEXT,
  status TEXT, reviewed_json TEXT, reviewer TEXT, created_at TEXT, reviewed_at TEXT, child_id TEXT);
CREATE INDEX IF NOT EXISTS ix_ocr_status ON ocr_results(status);
"""
KEYS = ["origin", "destination", "rate", "cargo", "fleet", "phone"]
KEY_FA = {"origin": "مبدا", "destination": "مقصد", "rate": "کرایه", "cargo": "نوع بار", "fleet": "ناوگان", "phone": "تماس"}
FA_KEY = {"مبدا": "origin", "مبدأ": "origin", "مقصد": "destination", "کرایه": "rate", "نوع بار": "cargo", "کالا": "cargo",
          "ناوگان": "fleet", "بارگیر": "fleet", "تماس": "phone", "تلفن": "phone"}

# کسرهای ابعاد تصویر (x0, y0, x1, y1)؛ از ۱۲ کارت واقعی ۶۴۰×۸۰۰ اندازه گرفته شد
TEMPLATES = {
    "asanbar_card_v1": {
        "size": (640, 800), "channels": ["asanbar"],
        "rows": {"origin": (0.20, 0.195, 0.62, 0.262), "destination": (0.20, 0.274, 0.62, 0.341),
                 "rate": (0.20, 0.349, 0.62, 0.416), "cargo": (0.19, 0.420, 0.62, 0.487),
                 "fleet": (0.19, 0.502, 0.62, 0.570), "phone": (0.44, 0.680, 0.77, 0.735)},
        "label_probe": (0.62, 0.195, 0.78, 0.262),          # باید «مبدا» خوانده شود
        "ink": "dark", "ink_rows": {"phone": "light"},
    },
}
VEH_GROUP = {"تریلی": {"trailer", "transit_truck", "flatbed", "lowbed", "tent", "sideloader", "tanker"},
             "ترانزیت": {"transit_truck", "trailer"}, "تک": {"single", "truck"}, "جفت": {"tandem", "truck"},
             "خاور": {"khavar", "light_truck"}, "نیسان": {"nissan", "pickup"}, "وانت": {"pickup", "nissan", "arisan", "mazda"},
             "آریسان": {"arisan", "pickup"}, "کمپرسی": {"dump"}, "ده چرخ": {"ten_wheeler"}}
DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def ensure(store):
    if not store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ocr_results'"):
        with store.lock:
            store.db.executescript(SCHEMA)
            store.db.commit()


# ---------------------------------------------------------------- پیشپردازش (Pillow)
def _otsu(hist):
    total = sum(hist)
    sm = sum(i * h for i, h in enumerate(hist))
    sb = wb = 0.0
    best, thr = -1.0, 127
    for t in range(256):
        wb += hist[t]
        if not wb:
            continue
        wf = total - wb
        if not wf:
            break
        sb += t * hist[t]
        mb, mf = sb / wb, (sm - sb) / wf
        between = wb * wf * (mb - mf) ** 2
        if between > best:
            best, thr = between, t
    return thr


def prep(img, scale=3, ink=None):
    """آمادهسازی برش برای OCR.
    ink="dark": متن تیره کارت (جمع RGB ≈ ۱۰۰) روی پنل نیمهشفاف (≥ ۳۸۰): آستانه ثابت ۲۴۰ — تصویر کامیون پشت پنل حذف میشود.
    ink="light": رقم سفید (≈ ۷۵۰) روی زمینه رنگی (۴۵۰ تا ۶۰۰): آستانه ۶۹۰ و وارونه.
    بدون ink (قالب ناشناخته): Otsu + حذف مؤلفههای متصل به لبه بالا/پایین."""
    from PIL import Image, ImageOps
    rgb = img.convert("RGB")
    W, H = rgb.size
    if ink in ("dark", "light", "navy"):
        thr = 690 if ink == "light" else 240
        dark = [(r + g + b) > thr if ink == "light" else (r + g + b) < thr for r, g, b in rgb.getdata()]
        dark = _filter_components(dark, W, H, left_small=True, edges=False)
    else:
        g = ImageOps.autocontrast(rgb.convert("L"))
        t = _otsu(g.histogram())
        dark = [v <= t for v in g.getdata()]
        if sum(dark) > W * H * 0.6:
            dark = [not x for x in dark]
        dark = _filter_components(dark, W, H)
    b = Image.new("L", (W, H), 255)
    b.putdata([0 if k else 255 for k in dark])
    b = b.resize((max(1, W * scale), max(1, H * scale)), Image.LANCZOS).point(lambda v: 0 if v < 140 else 255)
    return ImageOps.expand(b, border=20, fill=255)


def _filter_components(dark, W, H, rgb=None, left_small=False, edges=True):
    """مؤلفههای پیوسته متصل به لبه بالا/پایین (و با rgb: مؤلفه بزرگ غیرسرمهای) حذف میشوند."""
    keep = list(dark)
    seen = bytearray(W * H)
    for start in range(W * H):
        if not dark[start] or seen[start]:
            continue
        comp, stack, edge = [], [start], False
        seen[start] = 1
        while stack:
            i = stack.pop()
            comp.append(i)
            y, x = divmod(i, W)
            if y == 0 or y == H - 1:
                edge = True
            for j in ((i - 1) if x > 0 else -1, (i + 1) if x < W - 1 else -1, i - W, i + W):
                if 0 <= j < W * H and dark[j] and not seen[j]:
                    seen[j] = 1
                    stack.append(j)
        drop = edges and edge and len(comp) > 3
        if left_small and not drop:                     # لکه کوچک چسبیده به لبه چپ (چراغ کامیون پشت پنل)
            xs = [i % W for i in comp]
            drop = min(xs) == 0 and max(xs) < W * 0.05
        if rgb is not None and not drop and len(comp) > 25:
            bl = sum(rgb[i][2] - (rgb[i][0] + rgb[i][1]) / 2 for i in comp) / len(comp)
            drop = bl < 18
        if drop:
            for i in comp:
                keep[i] = False
    return keep


def drop_border_blobs(b):
    """سازگاری با نسخههای قبل: حذف مؤلفههای سیاه متصل به لبه بالا/پایین."""
    W, H = b.size
    keep = _filter_components([v == 0 for v in b.getdata()], W, H)
    b.putdata([0 if k else 255 for k in keep])
    return b


def detect_template(img, channel=None):
    for name, tp in TEMPLATES.items():
        w, h = tp["size"]
        if abs(img.width / img.height - w / h) < 0.02 and (not channel or channel.lower() in tp["channels"]):
            return name
    return None


def crops(img, template):
    tp = TEMPLATES[template]
    W, H = img.size
    return {k: img.crop((int(a * W), int(b * H), int(c * W), int(d * H))) for k, (a, b, c, d) in tp["rows"].items()}


# ---------------------------------------------------------------- موتورها
class Engine:
    name = "none"

    def line(self, img, digits=False, ink=None):
        raise NotImplementedError

    def page(self, img):
        raise NotImplementedError


class TesseractEngine(Engine):
    """نیازمند: apt install tesseract-ocr tesseract-ocr-fas (یا tessdata_best/fas.traineddata برای دقت بیشتر)."""
    name = "tesseract"

    def __init__(self, cmd="tesseract", lang="fas", tessdata=None, runner=None):
        self.cmd, self.lang, self.tessdata, self._run = cmd, lang, tessdata, runner

    def _exec(self, img, args):
        d = tempfile.mkdtemp(prefix="ocr_")
        p = os.path.join(d, "in.png")
        img.save(p)
        cmd = [self.cmd, p, "stdout"] + args + (["--tessdata-dir", self.tessdata] if self.tessdata else [])
        try:
            if self._run:
                return self._run(cmd)
            import subprocess
            r = subprocess.run(cmd, capture_output=True, timeout=60)
            if r.returncode != 0:
                raise RuntimeError("tesseract: " + r.stderr.decode("utf-8", "replace")[:300])
            return r.stdout.decode("utf-8", "replace")
        finally:
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
            os.rmdir(d)

    def line(self, img, digits=False, ink=None):
        if digits:
            return self._exec(prep(img, ink=ink), ["-l", "eng", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789+"]).strip()
        return self._exec(prep(img, ink=ink), ["-l", self.lang, "--psm", "7", "-c", "preserve_interword_spaces=1"]).strip()

    def page(self, img):
        return self._exec(prep(img, 2), ["-l", self.lang + "+eng", "--psm", "6"])


class VisionEngine(Engine):
    """مدل بینایی سازگار با OpenAI روی سرور خودتان. فقط «رونویسی» میخواهد؛ استخراج فیلد همیشه با قواعد است."""
    name = "vision"
    PROMPT = ("متن این تصویر را دقیقاً و خط به خط با همان املا و ارقام بنویس. هیچ توضیح، ترجمه یا حدسی اضافه نکن. "
              "اگر بخشی خوانا نیست بنویس [ناخوانا]. قالب هر خط: «برچسب: مقدار» اگر برچسب دارد.")

    def __init__(self, base_url, model, api_key=None, timeout=90, opener=None):
        self.base_url, self.model, self.key, self.timeout = base_url.rstrip("/"), model, api_key, timeout
        self.opener = opener or urllib.request.build_opener()

    def page(self, img):
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=90)
        body = {"model": self.model, "temperature": 0, "max_tokens": 400, "messages": [{"role": "user", "content": [
            {"type": "text", "text": self.PROMPT},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}]}]}
        h = {"Content-Type": "application/json"}
        if self.key:
            h["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(), headers=h)
        with self.opener.open(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode())["choices"][0]["message"]["content"]

    def line(self, img, digits=False, ink=None):
        t = self.page(img).strip()
        return t.splitlines()[0] if t else ""


class FixedEngine(Engine):
    """برای آزمون و برای ورود متنی که بیرون از سامانه OCR شده است."""
    name = "fixed"

    def __init__(self, text):
        self.text = text

    def page(self, img):
        return self.text


def engine_from_cfg(cfg):
    o = cfg.get("ocr") or {}
    e = o.get("engine", "none")
    if e == "tesseract":
        return TesseractEngine(o.get("tesseract_cmd", "tesseract"), o.get("lang", "fas"), o.get("tessdata") or None)
    if e == "vision" and o.get("vision_base_url"):
        return VisionEngine(o["vision_base_url"], o.get("vision_model", ""), os.environ.get(o.get("vision_key_env", ""), None))
    return None


# ---------------------------------------------------------------- خواندن و کنترل
RE_KV = re.compile(r"^\s*[\W_]{0,3}\s*(مبدا|مبدأ|مقصد|کرایه|نوع\s*بار|کالا|ناوگان|بارگیر|تماس|تلفن)\s*[:：]?\s*(.*?)\s*$")
RE_PHONE = re.compile(r"(?:\+?98|0)?9\d{9}")


def clean(v):
    v = re.sub(r"[|_~«»\"'`]+", " ", v or "")
    return re.sub(r"\s+", " ", v).strip(" :：-")


def parse_page(text):
    """متن آزاد (کل تصویر) → فیلدهای کارت از خطوط «برچسب: مقدار»."""
    out = {}
    for ln in (text or "").splitlines():
        m = RE_KV.match(norm_text(ln))
        if m:
            k = FA_KEY.get(re.sub(r"\s+", " ", m.group(1)))
            if k and k not in out and clean(m.group(2)):
                out[k] = clean(m.group(2))
    if "phone" not in out:
        m = RE_PHONE.search((text or "").translate(DIG).replace(" ", ""))
        if m:
            out["phone"] = m.group(0)
    return out


def read_image(img, engine, template=None):
    if template:
        f = {}
        for k, c in crops(img, template).items():
            try:
                tp = TEMPLATES[template]
                f[k] = clean(engine.line(c, digits=(k == "phone"), ink=tp.get("ink_rows", {}).get(k, tp.get("ink"))))
            except NotImplementedError:
                return {"fields": parse_page(engine.page(img)), "mode": "page"}
        if f.get("phone"):
            f["phone"] = re.sub(r"\D", "", f["phone"].translate(DIG))
        return {"fields": {k: v for k, v in f.items() if v}, "mode": "template"}
    return {"fields": parse_page(engine.page(img)), "mode": "page"}


def _phone_tail(s):
    d = re.sub(r"\D", "", (s or "").translate(DIG))
    return d[-10:] if len(d) >= 10 else None


def validate(fields, caption):
    """امتیاز اطمینان ۰..۱ و دلیلها؛ سه کنترل مستقل از موتور OCR."""
    from .gazetteer import GAZ
    checks, score = [], 0.0
    if fields.get("origin") and fields.get("destination"):
        score += 0.4
        known = sum(1 for k in ("origin", "destination") if GAZ.lookup_place(fields[k]))
        score += 0.1 * known
        checks.append(("route", True, f"مبدأ و مقصد خوانده شد ({known} از ۲ در فرهنگنامه)"))
    else:
        checks.append(("route", False, "مبدأ یا مقصد خوانده نشد"))
    cap_ph = [_phone_tail(m) for m in RE_PHONE.findall((caption or "").translate(DIG).replace(" ", ""))]
    if fields.get("phone") and cap_ph:
        ok = _phone_tail(fields["phone"]) in cap_ph
        score += 0.3 if ok else -0.3
        checks.append(("phone", ok, "تلفن کارت با زیرنویس " + ("یکی است" if ok else "متفاوت است")))
    elif cap_ph:
        score += 0.1
        checks.append(("phone", None, "تلفن کارت خوانده نشد؛ تلفن زیرنویس استفاده میشود"))
    tags = re.findall(r"#([\w\u200c]+)", norm_text(caption or ""))
    if tags and fields.get("fleet"):
        from .loadboard import RE_VEH, _vehicle_type
        m = RE_VEH.search(norm_text(fields["fleet"]))
        vt = _vehicle_type(m.group(1))[0] if m else None
        allowed = set().union(*[VEH_GROUP.get(t.replace("_", " "), set()) for t in tags])
        if vt and allowed:
            ok = vt in allowed
            score += 0.2 if ok else -0.1
            checks.append(("vehicle", ok, f"ناوگان «{fields['fleet']}» با هشتگ #{'، #'.join(tags)} " + ("سازگار" if ok else "ناسازگار")))
    return round(max(0.0, min(1.0, score)), 2), checks


def card_text(fields):
    return "\n".join(f"{KEY_FA[k]}: {fields[k]}" for k in KEYS if fields.get(k))


# ---------------------------------------------------------------- اتصال به خط لوله
def fetch_image(url, max_bytes=3_000_000, timeout=20, opener=None):
    op = opener or urllib.request.build_opener()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (FreightMVP OCR)"})
    with op.open(req, timeout=timeout) as r:
        ct = (r.headers.get("Content-Type") or "") if hasattr(r, "headers") else "image/jpeg"
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes or not (ct.startswith("image/") or data[:3] in (b"\xff\xd8\xff", b"\x89PN")):
        raise ValueError("پاسخ تصویر معتبر نیست")
    return data


def archive_photo(store, url, opener=None):
    data = fetch_image(url, opener=opener)
    sid, sha = store.archive_raw("telegram_media", url, data, kind="image")
    return sha


def image_bytes(store, sha):
    r = store.one("SELECT * FROM raw_snapshots WHERE sha256=? AND kind='image' LIMIT 1", (sha,))
    if not r:
        return None
    return store.read_raw(r["snapshot_id"])


def _child(store, cfg, row, meta, fields, engine, conf, checks, actor):
    from .pipeline import ingest
    text = (row["text"] or "").rstrip() + "\n[متن تصویر · " + ("رونویسی انسانی" if engine == "human" else "OCR " + engine) + \
        "]\n" + card_text(fields)
    m2 = dict(meta)
    m2.update({"parent": row["evidence_id"], "type": "photo_ocr", "ocr_engine": engine, "ocr_conf": conf})
    eid = ingest(store, cfg, source_id=row["source_id"], tier=row["tier"], text=text,
                 published_at=row["published_at"], url=(row["url"] or "") + "#ocr", publisher_id=row["publisher_id"],
                 meta=m2, kind="photo_ocr")
    store.x("UPDATE evidence SET status='ocr_done' WHERE evidence_id=?", (row["evidence_id"],))
    store.audit(actor, "ocr_child", {"parent": row["evidence_id"], "child": eid, "engine": engine, "conf": conf})
    return eid


def run_ocr(store, cfg, engine=None, limit=100, actor="ocr", opener=None):
    """شواهد needs_ocr: دریافت تصویر (بایگانی یا CDN) → OCR → شاهد فرزند یا صف بررسی انسانی."""
    ensure(store)
    o = cfg.get("ocr") or {}
    engine = engine if engine is not None else engine_from_cfg(cfg)
    rep = {"seen": 0, "accepted": 0, "review": 0, "no_image": 0, "errors": 0, "engine": getattr(engine, "name", "none")}
    from PIL import Image
    # مورد قبلاً دیدهشده فقط وقتی دوباره خوانده میشود که موتور عوض شده باشد (مثلاً none → tesseract)
    for row in store.q("SELECT * FROM evidence WHERE status='needs_ocr' AND evidence_id NOT IN "
                       "(SELECT evidence_id FROM ocr_results WHERE status IN ('accepted','reviewed') OR engine=?) "
                       "ORDER BY published_at DESC LIMIT ?", (getattr(engine, "name", "none"), limit)):
        rep["seen"] += 1
        meta = jload(row["meta_json"], {}) or {}
        sha = meta.get("photo_sha")
        try:
            if not sha and meta.get("photo_url"):
                sha = archive_photo(store, meta["photo_url"], opener=opener)
            data = image_bytes(store, sha) if sha else None
        except Exception as ex:
            data = None
            rep["errors"] += 1
            store.audit(actor, "ocr_fetch_error", {"evidence_id": row["evidence_id"], "error": str(ex)[:200]})
        if not data:
            rep["no_image"] += 1
            store.upsert("ocr_results", {"evidence_id": row["evidence_id"], "status": "no_image", "created_at": iso(utcnow()),
                                         "engine": getattr(engine, "name", "none")}, "evidence_id")
            continue
        img = Image.open(io.BytesIO(data))
        tpl = detect_template(img, meta.get("channel"))
        res, conf, checks, status = {"fields": {}}, 0.0, [], "review"
        if engine is not None:
            try:
                res = read_image(img, engine, tpl)
                conf, checks = validate(res["fields"], row["text"])
                status = "accepted" if conf >= float(o.get("min_conf", 0.7)) else "review"
            except Exception as ex:
                rep["errors"] += 1
                checks = [("engine", False, str(ex)[:200])]
        store.upsert("ocr_results", {"evidence_id": row["evidence_id"], "photo_sha": sha, "template": tpl,
                                     "engine": getattr(engine, "name", "none"), "ocr_json": jdump(res["fields"]),
                                     "conf": conf, "checks_json": jdump(checks), "status": status,
                                     "created_at": iso(utcnow())}, "evidence_id")
        if status == "accepted":
            cid = _child(store, cfg, row, meta, res["fields"], engine.name, conf, checks, actor)
            store.x("UPDATE ocr_results SET child_id=? WHERE evidence_id=?", (cid, row["evidence_id"]))
            rep["accepted"] += 1
        else:
            rep["review"] += 1
    return rep


def submit_review(store, cfg, evidence_id, fields, reviewer):
    """رونویسی/تصحیح انسانی از صفحه /ocr یا بات → شاهد فرزند با src انسانی؛ خروجی موتور برای سنجش میماند."""
    ensure(store)
    row = store.one("SELECT * FROM evidence WHERE evidence_id=?", (evidence_id,))
    if not row:
        raise KeyError(evidence_id)
    fields = {k: clean(v) for k, v in (fields or {}).items() if k in KEYS and clean(v)}
    if not (fields.get("origin") and fields.get("destination")):
        raise ValueError("مبدأ و مقصد لازم است")
    meta = jload(row["meta_json"], {}) or {}
    old = store.one("SELECT child_id FROM ocr_results WHERE evidence_id=?", (evidence_id,))
    if old and old["child_id"]:
        store.x("UPDATE evidence SET status='superseded' WHERE evidence_id=?", (old["child_id"],))
    cid = _child(store, cfg, row, meta, fields, "human", 1.0, [], reviewer)
    store.upsert("ocr_results", {"evidence_id": evidence_id, "status": "reviewed", "reviewed_json": jdump(fields),
                                 "reviewer": reviewer, "reviewed_at": iso(utcnow()), "child_id": cid}, "evidence_id")
    return cid


def queue(store, limit=100):
    ensure(store)
    rows = store.q("SELECT e.evidence_id, e.text, e.published_at, e.publisher_id, e.meta_json, r.ocr_json, r.conf, "
                   "r.checks_json, r.status, r.photo_sha, r.engine FROM evidence e LEFT JOIN ocr_results r ON "
                   "r.evidence_id=e.evidence_id WHERE e.status='needs_ocr' ORDER BY e.published_at DESC LIMIT ?", (limit,))
    for r in rows:
        r["ocr"] = jload(r["ocr_json"], {}) or {}
        r["checks"] = jload(r["checks_json"], []) or []
        r["photo_sha"] = r["photo_sha"] or (jload(r["meta_json"], {}) or {}).get("photo_sha")
    return rows


def _norm_cmp(a):
    return re.sub(r"\s+", "", norm_text((a or "").translate(DIG))).replace("ي", "ی").replace("ك", "ک")


def evaluate(pairs):
    """pairs: [(خروجی موتور, رونویسی درست)] → دقت دقیق هر فیلد و کل کارت."""
    tot = {k: [0, 0] for k in KEYS}
    full = 0
    for pred, gold in pairs:
        allok = True
        for k in KEYS:
            if gold.get(k):
                tot[k][1] += 1
                ok = _norm_cmp(pred.get(k)) == _norm_cmp(gold[k]) or (k == "phone" and _phone_tail(pred.get(k)) == _phone_tail(gold[k]))
                tot[k][0] += ok
                allok &= ok
        full += allok
    return {"cards": len(pairs), "all_fields_correct": round(full / len(pairs), 3) if pairs else None,
            "fields": {k: round(a / b, 3) if b else None for k, (a, b) in tot.items()}}


def eval_store(store):
    """دقت موتور در برابر رونویسیهای انسانی ذخیرهشده."""
    ensure(store)
    pairs = [(jload(r["ocr_json"], {}) or {}, jload(r["reviewed_json"], {}) or {}) for r in store.q(
        "SELECT ocr_json, reviewed_json FROM ocr_results WHERE reviewed_json IS NOT NULL AND ocr_json IS NOT NULL")]
    return evaluate(pairs)
