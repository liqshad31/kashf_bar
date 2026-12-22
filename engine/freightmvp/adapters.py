"""بخش ۱۵-۲: ورود داده از منابع — CSV (آگهی B2B/اخبار/بورس کالا)، متن/PDF (مناقصه، ستاد)، JSON، ثبت سازمان‌ها، OCR."""
import csv
import json
import os
import shutil

from .pipeline import ingest
from .util import utcnow, parse_iso


def import_csv(store, cfg, path, source_id, tier="C", text_col="text", date_col="published_at", url_col="url",
               publisher_col="publisher", title_col="title", source_name=None):
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            text = (r.get(text_col) or "").strip()
            if not text:
                continue
            ingest(store, cfg, source_id=source_id, tier=tier, source_name=source_name, text=text,
                   published_at=parse_iso(r.get(date_col)) or utcnow(), url=r.get(url_col) or f"file://{path}#{n}",
                   publisher_id=(f"{source_id}:{r[publisher_col]}" if r.get(publisher_col) else None),
                   title=r.get(title_col), meta={k: v for k, v in r.items() if k not in (text_col,)}, kind="csv_row")
            n += 1
    store.audit("system", "import_csv", {"file": os.path.basename(path), "source_id": source_id, "n": n})
    return n


def import_json(store, cfg, path, source_id, tier="C"):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data if isinstance(data, list) else data.get("items", [])
    for i, it in enumerate(items):
        ingest(store, cfg, source_id=source_id, tier=tier, text=it.get("text", ""),
               published_at=parse_iso(it.get("published_at")) or utcnow(), url=it.get("url") or f"file://{path}#{i}",
               publisher_id=it.get("publisher"), title=it.get("title"), meta=it.get("meta"), kind="json_item")
    return len(items)


def pdf_text(path):
    """pdftotext (poppler) → pypdf → pdfplumber؛ اگر متنی نبود، PDF اسکن‌شده است و OCR لازم است."""
    import subprocess
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.decode("utf-8", "replace")
        except (subprocess.SubprocessError, OSError):
            pass
    try:
        from pypdf import PdfReader
        t = "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)
        if t.strip():
            return t
    except Exception:
        pass
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        return ""


def ocr_image(path, lang="fas+eng"):
    """OCR فارسی با Tesseract (مدل fas باید نصب باشد: tesseract-ocr-fas)."""
    import subprocess
    if not shutil.which("tesseract"):
        raise RuntimeError("Tesseract نصب نیست. نصب: apt install tesseract-ocr tesseract-ocr-fas")
    out = subprocess.run(["tesseract", path, "-", "-l", lang], capture_output=True, timeout=180)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace")[:300])
    return out.stdout.decode("utf-8", "replace")


def import_document(store, cfg, path, source_id, tier="A", published_at=None, title=None, url=None):
    import subprocess
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        text = pdf_text(path)
        if not text.strip():
            if shutil.which("pdftoppm") and shutil.which("tesseract"):
                tmp = path + "_ocr"
                subprocess.run(["pdftoppm", "-r", "300", "-png", path, tmp], timeout=300)
                pages = sorted(p for p in os.listdir(os.path.dirname(path) or ".") if p.startswith(os.path.basename(tmp)))
                text = "\n".join(ocr_image(os.path.join(os.path.dirname(path) or ".", p)) for p in pages)
            else:
                raise RuntimeError("PDF اسکن‌شده است و OCR در دسترس نیست (pdftoppm + tesseract لازم است).")
    elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"):
        text = ocr_image(path)
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    with open(path, "rb") as f:
        raw = f.read()
    return ingest(store, cfg, source_id=source_id, tier=tier, text=text, published_at=parse_iso(published_at) or utcnow(),
                  url=url or f"file://{os.path.basename(path)}", title=title or text.strip().split("\n")[0][:200],
                  raw_bytes=raw, kind="document")


def import_orgs(store, path):
    """ثبت سازمان‌ها (از روزنامه رسمی/درگاه ثبت شرکت‌ها/سایت رسمی): پایه احراز هویت صاحب بار و تلفن رسمی."""
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if not r.get("national_id"):
                continue
            split = lambda s: [x.strip() for x in (s or "").replace("،", ";").split(";") if x.strip()]
            store.add_org(r["national_id"].strip(), r.get("name", "").strip(), name_latin=r.get("name_latin"),
                          official_phones=split(r.get("official_phones")), official_emails=split(r.get("official_emails")),
                          domain=r.get("domain"), codal_member=int(r.get("codal_member") or 0),
                          chamber_member=int(r.get("chamber_member") or 0),
                          domain_age_years=float(r.get("domain_age_years") or 0), verified_level=r.get("verified_level"),
                          source=r.get("source"))
            n += 1
    store.audit("system", "import_orgs", {"file": os.path.basename(path), "n": n})
    return n
