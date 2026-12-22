"""مهاجرت از MVP قبلی (مخزن kashf و kashf_doc) به این سامانه — v2.6.

  python -m freightmvp import-kashf --repo ./kashf-main --doc ./kashf_doc-main [--process]

چه چیزهایی منتقل می‌شود:
  ۱) data/channels.xlsx: ۱۸۶ کانال با بخش، دسته محتوا، زبان/کشور، منبع کشف و یادداشت (نه فقط یوزرنیم)
  ۲) پست‌های واقعی برگه‌های هر کانال در out/*.xlsx و kashf_bar_*.xlsx (ستون‌های ۳۰گانه همان قالب)
     ← پست‌های ساختگی که MVP قبلی هنگام راه‌اندازی در کانال‌های واقعی می‌کاشت (seedInitialData، شناسه ۱۰۱..۵۰۲)
       شناسایی و کنار گذاشته می‌شوند تا داده واقعی آلوده نشود.
  ۳) data/gazetteer.yaml: مکان‌هایی که در فرهنگ‌نامه این سامانه نیستند → data/gazetteer_extra.txt
  ۴) data/source_registry_phase1.yaml: ۱۳ منبع رده A/B/C با وضعیت دسترسی → جدول sources (unverified)
  ۵) دانشنامه کالا و پرسش‌های تکمیلی (load_demand_sample_test_*.xlsx) → data/commodity_kb.csv و cargo_questions.csv
  ۶) data/codal_monthly.yaml → data/codal_monthly_kashf.yaml (مرجع نگاشت ستون‌ها)
آنچه عمداً منتقل نمی‌شود: داده شبیه‌سازی‌شده بازار سرمایه/کدال (deterministicRand در codal_mcp.ts)،
پیکربندی LLM با پراکسی شخص ثالث، و توکن‌ها.
"""
import csv
import glob
import os
import re
import shutil
from datetime import datetime, timezone

from .gazetteer import GAZ
from .telegram import parse_ref, save_post, _to_pipeline, _refresh_channel_stats
from .util import utcnow, iso

SEED_KEYS = {("asanbar", i) for i in range(101, 106)} | {("bargostar", i) for i in (201, 202, 203)} | \
            {("shahabtir", i) for i in (301, 302)} | {("transport_iran", i) for i in (401, 402)} | \
            {("elambar_bandar", i) for i in (501, 502)}
SKIP_SHEETS = {"راهنما", "فهرست کانال‌ها", "فهرست کانالها", "تازه‌ها", "تازهها", "آگهی‌های بار", "آگهیهای بار", "خلاصه"}
KIND_MAP = {"port": "port", "city": "city", "border": "border", "border_crossing": "border", "country": "country",
            "airport": "city", "rail": "city", "region": "city"}


def _cell(row, ix, *names):
    for n in names:
        if n in ix and ix[n] < len(row):
            v = row[ix[n]]
            if v not in (None, ""):
                return v
    return None


def _utc(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return iso(v.replace(tzinfo=v.tzinfo or timezone.utc))
    s = str(v).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return iso(datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc))
        except ValueError:
            pass
    return None


def import_channels(store, path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    it = ws.iter_rows(values_only=True)
    hdr = [str(c or "").strip() for c in next(it)]
    ix = {h: i for i, h in enumerate(hdr)}
    n, kinds = 0, {}
    for r in it:
        ref = _cell(r, ix, "یوزرنیم / لینک", "یوزرنیم", "لینک")
        if not ref:
            continue
        p = parse_ref(str(ref))
        if not p["username"]:
            continue
        st = {"public": "new", "invite": "needs_api", "private": "needs_api", "bot": "unsupported_bot"}[p["kind"]]
        store.x("INSERT OR IGNORE INTO telegram_channels(username, ref, kind, status) VALUES(?,?,?,?)",
                (p["username"], p["ref"], p["kind"], st))
        mem = _cell(r, ix, "تعداد اعضا")
        store.x("UPDATE telegram_channels SET title=COALESCE(title, ?), section=?, category=?, lang_country=?, list_type=?, "
                "members_listed=?, discovery_src=?, note=? WHERE username=?",
                (_cell(r, ix, "نام کانال / گروه"), _cell(r, ix, "بخش"), _cell(r, ix, "دستهٔ محتوا", "دسته محتوا"),
                 _cell(r, ix, "زبان / کشور"), _cell(r, ix, "نوع"), int(mem) if isinstance(mem, (int, float)) else None,
                 _cell(r, ix, "منبع کشف"), _cell(r, ix, "یادداشت"), p["username"]))
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        n += 1
    return {"channels": n, "by_kind": kinds}


def import_post_workbooks(store, cfg, paths, to_pipeline=True, now=None, include_samples=False, fetch_images=False):
    from openpyxl import load_workbook
    now = now or utcnow()
    rep = {"files": 0, "sheets": 0, "posts_new": 0, "posts_same": 0, "seeds_skipped": 0, "to_pipeline": 0,
           "channels": set()}
    for path in paths:
        if os.path.basename(path).lower().startswith("sample") and not include_samples:
            rep.setdefault("skipped_files", []).append(os.path.basename(path) + " (نمونه ساختگی MVP)")
            continue
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except Exception as e:      # فایل خراب/ناقص → گزارش و ادامه
            rep.setdefault("errors", []).append(os.path.basename(path) + ": " + str(e)[:120])
            continue
        rep["files"] += 1
        for sn in wb.sheetnames:
            if sn in SKIP_SHEETS:
                continue
            it = wb[sn].iter_rows(values_only=True)
            try:
                hdr = [str(c or "").strip() for c in next(it)]
            except StopIteration:
                continue
            ix = {h: i for i, h in enumerate(hdr)}
            if "شناسه پست" not in ix or "متن پست" not in ix:
                continue
            body = [r for r in it if r and len(r) > ix["شناسه پست"] and r[ix["شناسه پست"]] is not None]
            ids = []
            for r in body:
                try:
                    ids.append(int(r[ix["شناسه پست"]]))
                except (TypeError, ValueError):
                    pass
            # برگه ساختگی: شناسه‌های پیوسته ۱..N (کانال واقعی هرگز از ۱ تا N بی‌فاصله ذخیره نمی‌شود)
            if ids and min(ids) == 1 and max(ids) == len(set(ids)) and len(ids) < 1000:
                rep["synthetic_sheets"] = rep.get("synthetic_sheets", 0) + 1
                rep["seeds_skipped"] += len(ids)
                continue
            rep["sheets"] += 1
            for r in body:
                mid = _cell(r, ix, "شناسه پست")
                if mid is None:
                    continue
                try:
                    mid = int(mid)
                except (TypeError, ValueError):
                    continue
                u = str(_cell(r, ix, "یوزرنیم") or sn.split("_", 1)[-1]).strip().lstrip("@")
                if (u.lower(), mid) in SEED_KEYS:
                    rep["seeds_skipped"] += 1
                    continue
                typ = str(_cell(r, ix, "نوع محتوا") or "text")
                p = {"msg_id": mid, "date": _utc(_cell(r, ix, "تاریخ و ساعت UTC")), "text": _cell(r, ix, "متن پست") or "",
                     "views": _cell(r, ix, "بازدید"), "forwarded_from": _cell(r, ix, "بازارسال از"),
                     "author": _cell(r, ix, "نویسنده / فرستنده", "نویسنده"), "hashtags": _cell(r, ix, "هشتگ‌ها", "هشتگها"),
                     "media": "" if typ == "text" else typ.replace("service", ""), "service": typ == "service",
                     "edited": bool(_cell(r, ix, "ویرایش‌شده", "ویرایششده")), "origin_src": "kashf_import",
                     "photo_url": (re.search(r"https://\S+\.(?:jpg|jpeg|png|webp)", str(_cell(r, ix, "رسانه / پیوست") or ""))
                                   or [None])[0] if typ.startswith("photo") else None}
                store.x("INSERT OR IGNORE INTO telegram_channels(username, ref, kind, status) VALUES(?,?,?,?)",
                        (u, "https://t.me/" + u, "public", "imported"))
                res = save_post(store, u, p, "kashf-import")
                rep["posts_new" if res != "same" else "posts_same"] += 1
                rep["channels"].add(u)
                if not fetch_images and p.get("photo_url"):     # نشانی CDN خروجیهای قدیمی منقضی شده است
                    p["photo_url"] = None
                if to_pipeline and res != "same" and p["date"] and _to_pipeline(store, cfg, u, p, now):
                    rep["to_pipeline"] += 1
    for u in rep["channels"]:
        _refresh_channel_stats(store, u)
    rep["channels"] = len(rep["channels"])
    return rep


def import_gazetteer_yaml(path, out_path):
    try:
        import yaml
    except ImportError:
        return {"error": "PyYAML نصب نیست"}
    with open(path, encoding="utf-8") as f:
        y = yaml.safe_load(f) or {}
    have = set()
    if os.path.exists(out_path):
        with open(out_path, encoding="utf-8") as f:
            have = {ln.split("|")[0] for ln in f if "|" in ln}
    new = []
    for loc in y.get("locations") or []:
        names = [str(x) for x in (loc.get("names") or []) if x]
        if not names or any(GAZ.lookup_place(nm) for nm in names):
            continue
        code = str(loc.get("locode") or ("K-" + str(loc.get("id") or names[0]))).replace("|", "")
        if code in have:
            continue
        kind = KIND_MAP.get(str(loc.get("type") or "city"), "city")
        new.append("|".join([code, str(loc.get("country") or "IR"), kind, "0", ";".join(n.replace(";", " ") for n in names)]))
    if new:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "a", encoding="utf-8") as f:
            f.write("# از data/gazetteer.yaml مخزن kashf — " + iso(utcnow()) + "\n" + "\n".join(new) + "\n")
    return {"locations": len(y.get("locations") or []), "added": len(new)}


def import_source_registry(store, cfg, path, out_csv):
    try:
        import yaml
    except ImportError:
        return {"error": "PyYAML نصب نیست"}
    with open(path, encoding="utf-8") as f:
        txt = f.read().rstrip().rstrip('"')           # فایل اصلی یک «"» اضافه در انتها دارد
    y = yaml.safe_load(txt) or {}
    rows = []
    for s in y.get("sources") or []:
        sid = "kashf_" + str(s.get("id"))
        store.ensure_source(sid, tier=s.get("tier") or "C", name=s.get("name"), cfg=cfg,
                            access_method=s.get("access"), notes=s.get("note"))
        rows.append([sid, s.get("name"), s.get("tier"), s.get("kind"), s.get("access"), s.get("note")])
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "name", "tier", "kind", "access", "note"])
        w.writerows(rows)
    return {"sources": len(rows)}


def import_cargo_kb(xlsx, data_dir):
    from openpyxl import load_workbook
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    out = {}
    for sheet, fname, key in (("دانشنامه_کالا", "commodity_kb.csv", 1), (None, "cargo_questions.csv", 0)):
        sn = sheet if sheet in wb.sheetnames else next((x for x in wb.sheetnames if "پرسش" in x), None)
        if not sn:
            continue
        rows = list(wb[sn].iter_rows(values_only=True))
        hi = next((i for i, r in enumerate(rows[:8]) if r and r[0] in ("ردیف", "شناسه")), 3)
        hdr = [str(c).strip() if c else "col" + str(i) for i, c in enumerate(rows[hi])]
        n = 0
        with open(os.path.join(data_dir, fname), "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(hdr)
            for r in rows[hi + 1:]:
                if r and r[key]:
                    w.writerow(["" if c is None else str(c).strip() for c in r[:len(hdr)]])
                    n += 1
        out[fname] = n
    return out


def import_repo(store, cfg, repo=None, doc=None, data_dir="data", posts=True, to_pipeline=True, now=None):
    os.makedirs(data_dir, exist_ok=True)
    rep = {}
    if repo:
        p = os.path.join(repo, "data", "channels.xlsx")
        if os.path.exists(p):
            rep["channels"] = import_channels(store, p)
        p = os.path.join(repo, "data", "gazetteer.yaml")
        if os.path.exists(p):
            rep["gazetteer"] = import_gazetteer_yaml(p, os.path.join(data_dir, "gazetteer_extra.txt"))
        p = os.path.join(repo, "data", "source_registry_phase1.yaml")
        if os.path.exists(p):
            rep["sources"] = import_source_registry(store, cfg, p, os.path.join(data_dir, "source_registry_kashf.csv"))
        p = os.path.join(repo, "data", "codal_monthly.yaml")
        if os.path.exists(p):
            shutil.copyfile(p, os.path.join(data_dir, "codal_monthly_kashf.yaml"))
            rep["codal_mapping"] = "data/codal_monthly_kashf.yaml"
    books = []
    for d in (repo, doc):
        if d:
            books += sorted(glob.glob(os.path.join(d, "out", "*.xlsx"))) + sorted(glob.glob(os.path.join(d, "*kashf_bar*.xlsx")))
    books = list(dict.fromkeys(books))
    if posts and books:
        with store.batch():
            rep["posts"] = import_post_workbooks(store, cfg, books, to_pipeline=to_pipeline, now=now)
    if doc:
        kb = sorted(glob.glob(os.path.join(doc, "load_demand_sample*.xlsx")))
        if kb:
            rep["cargo_kb"] = import_cargo_kb(kb[-1], data_dir)
    store.audit("import", "import_kashf", {k: (v if not isinstance(v, dict) else {a: b for a, b in v.items()
                                                                                   if not isinstance(b, (list, set))})
                                           for k, v in rep.items()})
    return rep
