"""اشتراک مسیر و برگه روزانه لید برای هر کارشناس فروش (v2.6.1).

سند «طرح مکانیسم» §۵-۲: فیلترهای قابل تنظیم کاربر (مسیر، روش حمل، کالا، حداقل تناژ، حداقل امتیاز).
هر کارشناس چند اشتراک دارد؛ هر صبح (ساعت تهران، پیش‌فرض ۸) یک فایل Excel «کارت لید» و یک پیام خلاصه در
تلگرام/بله به گفت‌وگوی خود کارشناس فرستاده می‌شود. فرصت تکراری در دو برگه پشت سر هم نمی‌آید.

فیلترها (همه اختیاری):
  origin_countries / dest_countries: ["IR"], ["IQ","TR"] · corridor_contains: "مرز" یا "TR"
  borders: ["بازرگان","سرو"] · vehicles: ["trailer","tent"] · reefer: true/false
  min_tons · min_score · international_only (پیش‌فرض true) · routes: ["direct","human"] · hazardous: "yes"/"no"
"""
import os
from datetime import timedelta

from .util import utcnow, iso, parse_iso, jload, jdump, to_tehran, jalali_date_str

SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT, name TEXT, filters_json TEXT, target TEXT, chat_id TEXT,
  active INTEGER DEFAULT 1, created_at TEXT, last_sent_at TEXT);
CREATE TABLE IF NOT EXISTS digest_sent(sub_id INTEGER, opp_id TEXT, sent_at TEXT, PRIMARY KEY(sub_id, opp_id));
"""
COLS = ["امتیاز", "مسیر", "کریدور", "مرز/پلمپ", "خودرو", "تن", "کالا", "خطرناک", "مدارک لازم", "پرسش‌های تماس",
        "تلفن آگهی", "نام/شرکت", "ساعت باقی‌مانده", "کانال/منبع", "پیوند منبع", "شناسه فرصت", "دلیل امتیاز"]


def ensure(store):
    """جدول‌ها در Store.__init__ ساخته می‌شوند؛ این تابع فقط برای Store قدیمی بیرون از تراکنش اجرا می‌شود."""
    if getattr(store, "_defer", 0) or store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                                 (SCHEMA.split("EXISTS ")[1].split("(")[0].strip(),)):
        return
    with store.lock:
        store.db.executescript(SCHEMA)
        store.db.commit()


def _fv(F, k, sub=None):
    v = (F.get(k) or {}).get("value")
    return v.get(sub) if isinstance(v, dict) and sub else v


def add_sub(store, owner, name, filters, target="none", chat_id=None):
    ensure(store)
    cur = store.x("INSERT INTO subscriptions(owner,name,filters_json,target,chat_id,created_at) VALUES(?,?,?,?,?,?)",
                  (owner, name, jdump(filters or {}), target, chat_id, iso(utcnow())))
    store.audit(owner, "sub_add", {"name": name, "filters": filters, "target": target})
    return cur.lastrowid


def subs(store, owner=None):
    ensure(store)
    rows = store.q("SELECT * FROM subscriptions" + (" WHERE owner=?" if owner else "") + " ORDER BY id",
                   (owner,) if owner else ())
    for r in rows:
        r["filters"] = jload(r["filters_json"], {}) or {}
    return rows


def match(o, flt):
    from .lanes import corridor_of
    F = jload(o["fields_json"], {}) or {}
    if flt.get("international_only", flt.get("scope") != "domestic") and o.get("international") != 1:
        return False
    rt = _fv(F, "route_text") or {}
    on = _fv(F, "origin", "name") or rt.get("origin") or ""
    dn = _fv(F, "destination", "name") or rt.get("destination") or ""
    if flt.get("origin_names") and not any(x in on for x in flt["origin_names"]):
        return False
    if flt.get("dest_names") and not any(x in dn for x in flt["dest_names"]):
        return False
    if (o.get("score") or 0) < float(flt.get("min_score") or 0):
        return False
    if flt.get("routes") and o.get("route") not in flt["routes"]:
        return False
    oc = _fv(F, "origin", "country") or ("IR" if _fv(F, "route_text") else None)
    dc = _fv(F, "destination", "country")
    if flt.get("origin_countries") and oc not in flt["origin_countries"]:
        return False
    if flt.get("dest_countries") and dc not in flt["dest_countries"]:
        return False
    corr = corridor_of(F)
    if flt.get("corridor_contains") and flt["corridor_contains"] not in corr:
        return False
    if flt.get("borders"):
        names = {_fv(F, "customs_or_border", "name"), _fv(F, "destination", "name"), _fv(F, "customs_seal", "name")}
        if not names & set(flt["borders"]):
            return False
    v = _fv(F, "vehicle") or {}
    if flt.get("vehicles") and v.get("type") not in flt["vehicles"]:
        return False
    if flt.get("reefer") is not None and bool(v.get("reefer")) != bool(flt["reefer"]):
        return False
    if flt.get("min_tons"):
        t = (_fv(F, "quantity") or {}).get("tons") or (_fv(F, "quantity_est") or {}).get("tons") or 0
        if t < float(flt["min_tons"]):
            return False
    if flt.get("hazardous") and (_fv(F, "cargo_profile") or {}).get("hazardous") != flt["hazardous"]:
        return False
    return True


def lead_row(store, cfg, o, now):
    from .crm import hours_left
    from .lanes import corridor_of
    F = jload(o["fields_json"], {}) or {}
    rt = _fv(F, "route_text") or {}
    org = (_fv(F, "origin", "name") or rt.get("origin") or "؟") + " → " + (_fv(F, "destination", "name") or rt.get("destination") or "؟")
    v = _fv(F, "vehicle") or {}
    q = _fv(F, "quantity") or {}
    qe = _fv(F, "quantity_est") or {}
    cp = _fv(F, "cargo_profile") or {}
    ids = jload(o["evidence_ids_json"], []) or []
    ev = store.q("SELECT publisher_id, url FROM evidence WHERE evidence_id IN (%s) ORDER BY published_at DESC LIMIT 3"
                 % ",".join("?" * len(ids)), ids) if ids else []
    bp = " / ".join(x for x in (_fv(F, "customs_or_border", "name"),
                                ("پلمپ " + (_fv(F, "customs_seal", "name") or "")) if _fv(F, "customs_seal") else None) if x)
    return [round(o["score"] or 0, 3), org, corridor_of(F), bp,
            (v.get("label") or "") + (" یخچالدار" if v.get("reefer") else "") + (f" ×{v['count']}" if v.get("count") else ""),
            q.get("tons") or (("~" + str(qe["tons"])) if qe.get("tons") else ""),
            _fv(F, "commodity", "name") or cp.get("name") or "",
            {"yes": "بله", "conditional": "مشروط", "no": "خیر"}.get(cp.get("hazardous"), ""),
            cp.get("documents") or "", " | ".join(x["ask"] for x in (cp.get("questions") or [])[:4]),
            "، ".join((_fv(F, "contact") or {}).get("phones", [])), _fv(F, "issuer_name") or "",
            round(hours_left(o, cfg, now), 1), "، ".join(sorted({e["publisher_id"] or "" for e in ev})),
            (ev[0]["url"] if ev else ""), o["opp_id"], (o["explanation"] or "")[:300]]


def build(store, cfg, sub, now=None, since_hours=24, mark=True):
    ensure(store)
    now = parse_iso(now) or utcnow()
    flt = sub["filters"] if "filters" in sub else (jload(sub["filters_json"], {}) or {})
    sent = {r["opp_id"] for r in store.q("SELECT opp_id FROM digest_sent WHERE sub_id=?", (sub["id"],))}
    kind = "domestic" if flt.get("scope") == "domestic" else "demand"
    rows = store.q("SELECT * FROM opportunities WHERE kind=? AND status IN ('open','broker','confirmed') "
                   "AND updated_at>=? ORDER BY score DESC", (kind, iso(now - timedelta(hours=since_hours))))
    hits = [o for o in rows if o["opp_id"] not in sent and match(o, flt)][: int(flt.get("max_rows") or 200)]
    leads = [lead_row(store, cfg, o, now) for o in hits]
    path = None
    if leads:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        wb = Workbook()
        ws = wb.active
        ws.title = "لیدها"
        ws.sheet_view.rightToLeft = True
        ws.append(COLS)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E78")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for r in leads:
            ws.append([("'" + x) if isinstance(x, str) and x[:1] in "=+-@" else x for x in r])
        for col, w in zip("ABCDEFGHIJKLMNOPQ", (8, 26, 18, 16, 16, 7, 16, 8, 30, 45, 18, 22, 10, 18, 30, 22, 40)):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        d = cfg["paths"]["exports"]
        os.makedirs(d, exist_ok=True)
        stamp = jalali_date_str(iso(now)).replace("/", "")
        path = os.path.join(d, f"leads_{sub['owner']}_{sub['id']}_{stamp}.xlsx")
        wb.save(path)
    if mark:
        for o in hits:
            store.x("INSERT OR IGNORE INTO digest_sent VALUES(?,?,?)", (sub["id"], o["opp_id"], iso(now)))
        store.x("UPDATE subscriptions SET last_sent_at=? WHERE id=?", (iso(now), sub["id"]))
    text = summary_text(sub, leads)
    return {"sub_id": sub["id"], "owner": sub["owner"], "name": sub["name"], "leads": len(leads), "file": path,
            "text": text}


def summary_text(sub, leads):
    if not leads:
        return f"«{sub['name']}»: امروز لید تازه‌ای نیست."
    lines = [f"🚚 برگه لید «{sub['name']}» — {len(leads)} فرصت تازه"]
    for r in leads[:8]:
        lines.append(f"• {r[1]} | {r[4] or '—'} | {r[5] or '؟'} تن | امتیاز {r[0]} | {r[12]} ساعت")
    if len(leads) > 8:
        lines.append(f"… و {len(leads) - 8} مورد دیگر در فایل Excel")
    return "\n".join(lines)


def due(sub, cfg, now):
    hour = int((cfg.get("digest") or {}).get("hour_tehran", 8))
    t = to_tehran(now)
    if t.hour < hour:
        return False
    last = parse_iso(sub.get("last_sent_at"))
    return not last or to_tehran(last).date() < t.date()


def run_digests(store, cfg, now=None, force=False, senders=None):
    """برای هر اشتراک فعال سررسیدشده: ساخت برگه + ارسال خلاصه به گفت‌وگوی کارشناس (اگر توکن ربات تنظیم شده)."""
    from .alerts import BotSender, BaleSender, AlertError
    now = parse_iso(now) or utcnow()
    out = []
    a = cfg["alerts"]
    for s in subs(store):
        if not s["active"] or (not force and not due(s, cfg, now)):
            continue
        r = build(store, cfg, s, now)
        if r["leads"] and s["target"] in ("telegram", "bale") and s["chat_id"]:
            snd = (senders or {}).get(s["target"])
            if snd is None:
                tok = a[s["target"]].get("token")
                if tok:
                    snd = (BotSender(tok, s["chat_id"], a["telegram"].get("proxy") or None) if s["target"] == "telegram"
                           else BaleSender(tok, s["chat_id"]))
            if snd is not None:
                try:
                    snd.send(r["text"])
                    r["sent"] = True
                except AlertError as ex:
                    r["error"] = str(ex)
                    store.x("INSERT INTO alert_errors(channel,error,at) VALUES(?,?,?)", ("digest:" + s["target"], str(ex), iso(now)))
        out.append(r)
    return out
