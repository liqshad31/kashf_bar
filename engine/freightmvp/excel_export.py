"""بخش ۲۰-۳: خروجی Excel کانال‌های تلگرام (راهنما، فهرست کانال‌ها، تازه‌ها، آگهی‌های بار، یک شیت برای هر کانال).

همه متن‌ها به‌صورت رشته نوشته می‌شوند (جلوگیری از اجرای فرمول مخرب/CSV injection)، نویسه‌های کنترلی حذف و
متن‌های بلندتر از سقف خانه Excel با علامت بریده می‌شوند.
"""
import os
import re

from .util import utcnow, iso, jalali_date_str, tehran_time_str, jload

MAX_CELL = 32767
ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
COLUMNS = ["شناسه پست", "کانال", "تاریخ شمسی", "ساعت تهران", "تاریخ میلادی (UTC)", "متن کامل", "نوع رسانه",
           "بازدید", "بازارسال از", "نویسنده", "پاسخ به", "ویرایش‌شده", "زمان ویرایش", "هشتگ‌ها", "پیوندهای متن",
           "آگهی بار؟", "کلاس", "زبان", "مبدأ", "کشور مبدأ", "مقصد", "کشور مقصد", "کالا", "وزن (تن)", "روش حمل",
           "تجهیزات", "تلفن", "بین‌المللی", "مرتبط با ایران", "پیوند پست"]
CLS_FA = {"DEMAND_SHIPPER": "تقاضای صاحب بار", "DEMAND_BROKER": "آگهی واسطه", "SUPPLY_OR_OTHER": "عرضه/نامرتبط"}
MODE_FA = {"road": "جاده‌ای", "rail": "ریلی", "sea": "دریایی", "air": "هوایی", "multimodal": "ترکیبی"}


def safe(v):
    if v is None:
        return ""
    s = ILLEGAL.sub("", str(v))
    if len(s) > MAX_CELL:
        s = s[:MAX_CELL - 20] + " …[بریده شد]"
    return s


def _sheet_name(u, used):
    base = re.sub(r"[\[\]\*\?/\\:]", "_", u)[:28] or "channel"
    name, i = base, 1
    while name.lower() in used:
        i += 1
        name = f"{base[:26]}_{i}"
    used.add(name.lower())
    return name


def _row(p):
    f = jload(p["fields_json"], {}) or {}
    g = lambda k, sub=None: (((f.get(k) or {}).get("value") or {}).get(sub) if sub else (f.get(k) or {}).get("value"))
    eq = g("equipment") or {}
    return [p["msg_id"], p["channel"], jalali_date_str(p["date"]), tehran_time_str(p["date"]), p["date"], p["text"],
            p["media"], p["views"], p["forwarded_from"], p["author"], p["reply_to"], "بله" if p["edited"] else "",
            p["edit_date"], p["hashtags"], p["links"], "بله" if p["is_cargo"] else "", CLS_FA.get(p["cls"], p["cls"]),
            p["lang"], g("origin", "text"), g("origin", "country"), g("destination", "text"),
            g("destination", "country"), g("commodity", "name"), g("quantity", "tons"),
            MODE_FA.get(g("mode"), g("mode")), (eq.get("type", "") + " " + str(eq.get("size", ""))).strip() if eq else "",
            "، ".join((g("contact") or {}).get("phones", [])) if g("contact") else "",
            {1: "بله", 0: "خیر"}.get(p["international"], "نامعلوم"), "بله" if p["iran_related"] else "",
            f"https://t.me/{p['channel']}/{p['msg_id']}"]


def export_excel(store, path, channels=None, only_cargo_sheet_rows=None, last_run_id=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    bold = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F4E78")
    rtl = Alignment(horizontal="right", vertical="top", wrap_text=False)

    def write(ws, r, c, v, link=None):
        cell = ws.cell(row=r, column=c)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            cell.value = v
        else:
            cell.value = safe(v)
            cell.data_type = "s"      # هرگز فرمول نشود
        if link:
            cell.hyperlink = link
            cell.font = Font(color="0563C1", underline="single")
        return cell

    def header(ws, cols):
        ws.sheet_view.rightToLeft = True
        for i, h in enumerate(cols, 1):
            c = write(ws, 1, i, h)
            c.font, c.fill = bold, fill
        ws.freeze_panes = "A2"

    chans = store.q("SELECT * FROM telegram_channels ORDER BY username")
    if channels:
        chans = [c for c in chans if c["username"] in channels]
    used = {"راهنما", "فهرست کانال‌ها", "تازه‌ها", "آگهی‌های بار"}
    names = {c["username"]: _sheet_name(c["username"], used) for c in chans}

    ws = wb.active
    ws.title = "راهنما"
    ws.sheet_view.rightToLeft = True
    guide = [("زمان ساخت (تهران)", jalali_date_str(utcnow()) + " " + tehran_time_str(utcnow())),
             ("کانال‌ها", len(chans)), ("فیلتر", "همه پست‌ها" if not channels else "، ".join(channels)),
             ("آگهی بار؟", "تشخیص موتور قاعده‌محور تقاضای حمل؛ «پیشنهاد» است، نه تأیید."),
             ("هشدار حریم خصوصی", "این فایل شامل اطلاعات تماس اشخاص است؛ فقط برای کار مجاز نگه‌داری و "
                                  "پس از پایان نیاز حذف شود. انتشار عمومی ممنوع."),
             ("ستون‌ها", " | ".join(COLUMNS))]
    for i, (k, v) in enumerate(guide, 1):
        write(ws, i, 1, k).font = Font(bold=True)
        write(ws, i, 2, v)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 22, 120

    ws = wb.create_sheet("فهرست کانال‌ها")
    cols = ["کانال", "عنوان", "نوع", "وضعیت", "تعداد پست", "آگهی بار", "اولین پست", "آخرین پست",
            "آخرین به‌روزرسانی", "پست تازه آخرین اجرا", "تا اولین پست رسیده؟", "خطا", "شیت"]
    header(ws, cols)
    for r, c in enumerate(chans, 2):
        vals = [c["username"], c["title"], c["kind"], c["status"], c["posts_n"], c["cargo_n"],
                jalali_date_str(c["first_post_at"]), jalali_date_str(c["last_post_at"]),
                jalali_date_str(c["last_update_at"]) + " " + tehran_time_str(c["last_update_at"]),
                c["last_run_new"], "بله" if c["reached_start"] else "خیر", c["last_error"]]
        for i, v in enumerate(vals, 1):
            write(ws, r, i, v)
        write(ws, r, len(vals) + 1, names[c["username"]], link=f"#'{names[c['username']]}'!A1")

    run = last_run_id or (store.one("SELECT MAX(run_id) r FROM telegram_posts") or {}).get("r")
    sel = "SELECT * FROM telegram_posts WHERE channel IN (%s)" % ",".join("?" * len(chans)) if chans else None
    allp = store.q(sel + " ORDER BY date DESC", [c["username"] for c in chans]) if sel else []
    for title, rows in (("تازه‌ها", [p for p in allp if run and p["run_id"] == run]),
                        ("آگهی‌های بار", [p for p in allp if p["is_cargo"]])):
        ws = wb.create_sheet(title)
        header(ws, COLUMNS)
        for r, p in enumerate(rows, 2):
            for i, v in enumerate(_row(p), 1):
                write(ws, r, i, v, link=v if i == len(COLUMNS) else None)
    for c in chans:
        ws = wb.create_sheet(names[c["username"]])
        header(ws, COLUMNS)
        rows = [p for p in allp if p["channel"] == c["username"]]
        for r, p in enumerate(rows, 2):
            for i, v in enumerate(_row(p), 1):
                write(ws, r, i, v, link=v if i == len(COLUMNS) else None)
        ws.column_dimensions["F"].width = 80
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return {"path": path, "channels": len(chans), "posts": len(allp)}
