"""لایه عملیات فروش (v2.6.1): پروفایل تماس، صف کار شخصی، پیگیری، یادداشت و فوریت.

۱) پروفایل تماس (جدول ۴ ردیف ۲ «load_demand_sample_test»: «پروفایل آگهی‌دهندگان → پیش‌بینی آگهی بعدی
   صاحبان بار تکراری»): همه شواهد یک شماره تلفن کنار هم: مسیرها، کریدورها، کانال‌ها، خودرو، سهم بین‌المللی،
   سابقه برچسب، نقش محتمل (صاحب بار تکراری / شرکت حمل / واسطه پخش‌کننده) و «مسیرهای تکرارشونده» با
   فاصله میانه و تاریخ مورد انتظار آگهی بعدی. این پیش‌بینی برچسب «پیش‌بینی» دارد و هرگز فرصت نمی‌سازد.
۲) فهرست سیاه شماره: شماره «مسدود» (مثلاً پس از برچسب FAKE) → پرچم خطر در امتیاز همه فرصت‌های بعدی.
۳) صف کار: واگذاری فرصت به کارشناس، زمان پیگیری، یادداشت؛ «زمان پاسخ» (اولین اقدام − اولین کشف).
۴) فوریت: ساعت باقی‌مانده تا مهلت یا تا افت تازگی به ۰٫۲۵ با نیمه‌عمر همان روش حمل؛ اولویت = امتیاز ÷ ساعت^۰٫۳۵.
"""
import math
import re
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from .util import utcnow, iso, parse_iso, jload, jdump

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts(
  key TEXT PRIMARY KEY, display_name TEXT, role TEXT, owner TEXT, blocked INTEGER DEFAULT 0, block_reason TEXT,
  tags TEXT, notes TEXT, updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS assignments(
  opp_id TEXT PRIMARY KEY, assignee TEXT, assigned_at TEXT, assigned_by TEXT, followup_at TEXT, followup_note TEXT,
  first_action_at TEXT, done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS opp_notes(id INTEGER PRIMARY KEY AUTOINCREMENT, opp_id TEXT, author TEXT, at TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS ix_asg_user ON assignments(assignee, done);
CREATE INDEX IF NOT EXISTS ix_notes_opp ON opp_notes(opp_id);
"""

RE_COMPANY = re.compile(r"(شرکت\s+[^\n\d]{3,45}|باربری\s+[^\n\d]{2,30}|حمل\s*و\s*نقل\s+[^\n\d]{3,40})")
RE_NAME_LINE = re.compile(r"^[\u0600-\u06FF\u200c ]{4,28}$")
STOPNAME = re.compile(r"سلام|بار|تن|تریلی|یخچال|بارگیری|کرایه|مرز|خروج|تماس|فوری|تعداد|دستگاه")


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


def _route_name(F):
    o = _fv(F, "origin", "name") or (_fv(F, "route_text") or {}).get("origin")
    d = _fv(F, "destination", "name") or (_fv(F, "route_text") or {}).get("destination")
    return (o + " → " + d) if o and d else None


def _name_guess(text, phone_tail):
    m = RE_COMPANY.search(text or "")
    if m:
        return m.group(1).strip()
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if phone_tail and phone_tail in re.sub(r"\D", "", ln.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))):
            around = [x for x in (lines[i - 1] if i else "", lines[i + 1] if i + 1 < len(lines) else "",
                                  re.sub(r"[\d۰-۹+\s]{7,}", "", ln).strip()) if x]
            for x in around:
                if RE_NAME_LINE.match(x) and not STOPNAME.search(x):
                    return x
    return None


def recurring(days, max_gap=30, min_n=3):
    """روزهای متمایز یک مسیر → (فاصله میانه، نظم ۰..۱، تاریخ مورد انتظار بعدی) یا None."""
    ds = sorted(set(days))
    if len(ds) < min_n:
        return None
    gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
    if not gaps:
        return None
    m = median(gaps)
    if m > max_gap:
        return None
    mad = median(abs(g - m) for g in gaps)
    reg = max(0.0, 1.0 - mad / max(m, 1))
    return {"median_gap_days": m, "regularity": round(reg, 2), "n_days": len(ds), "last": ds[-1].isoformat(),
            "next_expected": (ds[-1] + timedelta(days=max(1, round(m)))).isoformat()}


def profiles(store, days=120, now=None, key=None):
    """پروفایل همه شماره‌ها (یا یک شماره) از شواهد بار. یک گذر روی evidence؛ برای ده‌ها هزار شاهد کافی است."""
    ensure(store)
    now = parse_iso(now) or utcnow()
    sql = ("SELECT evidence_id, publisher_id, phones, fields_json, published_at, text, status, international "
           "FROM evidence WHERE phones IS NOT NULL AND phones<>'' AND status NOT IN ('split','noise','service') "
           "AND published_at>=?")
    args = [iso(now - timedelta(days=days))]
    if key:
        sql += " AND (phones=? OR phones LIKE ? OR phones LIKE ?)"
        args += [key, key + ",%", "%," + key]
    acc = defaultdict(lambda: {"n": 0, "pubs": set(), "routes": Counter(), "route_days": defaultdict(list),
                               "corr": Counter(), "veh": Counter(), "com": Counter(), "intl": 0, "reefer": 0,
                               "first": None, "last": None, "names": Counter(), "ev": [], "forwarder": 0, "closed": 0})
    from .lanes import corridor_of
    for r in store.q(sql, args):
        F = jload(r["fields_json"], {}) or {}
        d = parse_iso(r["published_at"])
        for ph in list(dict.fromkeys(p for p in (r["phones"] or "").split(",") if p))[:2]:
            if key and ph != key:
                continue
            a = acc[ph]
            a["n"] += 1
            a["pubs"].add(r["publisher_id"])
            rn = _route_name(F)
            if rn:
                a["routes"][rn] += 1
                a["route_days"][rn].append(d.date())
            a["corr"][corridor_of(F)] += 1
            v = _fv(F, "vehicle") or {}
            if v.get("label"):
                a["veh"][v["label"] + (" یخچالدار" if v.get("reefer") else "")] += 1
            if v.get("reefer"):
                a["reefer"] += 1
            c = _fv(F, "commodity", "name") or _fv(F, "cargo_profile", "name")
            if c:
                a["com"][c] += 1
            if r["international"] == 1:
                a["intl"] += 1
            if _fv(F, "poster_type") == "forwarder":
                a["forwarder"] += 1
            if r["status"] == "closed_by_source":
                a["closed"] += 1
            nm = _fv(F, "issuer_name") or _name_guess(r["text"], ph[-9:])
            if nm:
                a["names"][nm] += 1
            a["first"] = min(a["first"] or d, d)
            a["last"] = max(a["last"] or d, d)
            if len(a["ev"]) < 400:
                a["ev"].append(r["evidence_id"])
    crm = {c["key"]: c for c in store.q("SELECT * FROM contacts")}
    out = []
    for ph, a in acc.items():
        rec = []
        for rn, ds in a["route_days"].items():
            rr = recurring(ds)
            if rr:
                rec.append({"route": rn, **rr})
        rec.sort(key=lambda x: x["next_expected"])
        nr, nch = len(a["routes"]), len(a["pubs"])
        if nr == 0:
            role = "unknown"          # فقط پست تصویری/بدون مسیر (مثلاً «بار #تریلی» + تلفن سامانه)
        elif a["forwarder"] >= max(1, a["n"] // 3) or any(re.match(r"(?:شرکت\s*)?(?:حمل|باربری|ترابری)", nm)
                                                           for nm in a["names"]):
            role = "forwarder"
        elif nch >= 5 or nr >= 8:
            role = "dispatcher"
        elif nr <= 3 and (rec or a["n"] >= 3):
            role = "repeat_shipper"
        else:
            role = "occasional"
        c = crm.get(ph) or {}
        out.append({"key": ph, "name": c.get("display_name") or (a["names"].most_common(1)[0][0] if a["names"] else None),
                    "role": c.get("role") or role, "role_guess": role, "posts": a["n"], "channels": nch,
                    "routes_n": nr, "top_routes": a["routes"].most_common(6), "corridors": a["corr"].most_common(4),
                    "vehicles": a["veh"].most_common(3), "commodities": a["com"].most_common(3),
                    "intl": a["intl"], "intl_share": round(a["intl"] / a["n"], 2), "reefer_share": round(a["reefer"] / a["n"], 2),
                    "first_seen": iso(a["first"]), "last_seen": iso(a["last"]),
                    "days_since_last": (now - a["last"]).days, "recurring": rec,
                    "next_expected": rec[0]["next_expected"] if rec else None, "closed": a["closed"],
                    "owner": c.get("owner"), "blocked": bool(c.get("blocked")), "block_reason": c.get("block_reason"),
                    "notes": c.get("notes"), "evidence_ids": a["ev"]})
    out.sort(key=lambda x: (-x["intl"], -x["posts"]))
    return out


def outcomes(store, evidence_ids):
    """سابقه برچسب فرصت‌هایی که شواهد این شماره را دارند."""
    if not evidence_ids:
        return {}
    c = Counter()
    ids = set(evidence_ids)
    for o in store.q("SELECT evidence_ids_json, label FROM opportunities WHERE label IS NOT NULL"):
        if ids & set(jload(o["evidence_ids_json"], []) or []):
            c[o["label"]] += 1
    return dict(c)


def set_contact(store, key, actor, **kw):
    ensure(store)
    row = {"key": key, "updated_at": iso(utcnow()), "updated_by": actor}
    row.update({k: v for k, v in kw.items() if k in ("display_name", "role", "owner", "blocked", "block_reason",
                                                     "tags", "notes")})
    store.upsert("contacts", row, "key")
    store.audit(actor, "contact_set", {k: v for k, v in row.items() if k != "notes"})


def blocked_phones(store, phones):
    if not phones:
        return {}
    ensure(store)
    return {r["key"]: r["block_reason"] or "مسدود" for r in store.q(
        "SELECT key, block_reason FROM contacts WHERE blocked=1 AND key IN (%s)" % ",".join("?" * len(phones)), phones)}


# ---------------------------------------------------------------- صف کار
def assign(store, opp_id, assignee, actor):
    ensure(store)
    now = iso(utcnow())
    old = store.one("SELECT * FROM assignments WHERE opp_id=?", (opp_id,))
    store.upsert("assignments", {"opp_id": opp_id, "assignee": assignee, "assigned_at": now, "assigned_by": actor,
                                 "first_action_at": (old or {}).get("first_action_at") or now, "done": 0}, "opp_id")
    store.audit(actor, "assign", {"opp_id": opp_id, "assignee": assignee})


def followup(store, opp_id, when, note, actor):
    ensure(store)
    if not store.one("SELECT 1 FROM assignments WHERE opp_id=?", (opp_id,)):
        assign(store, opp_id, actor, actor)
    store.x("UPDATE assignments SET followup_at=?, followup_note=? WHERE opp_id=?", (iso(parse_iso(when)), note, opp_id))
    store.audit(actor, "followup", {"opp_id": opp_id, "at": when})


def add_note(store, opp_id, text, actor):
    ensure(store)
    text = (text or "").strip()[:2000]
    if text:
        store.x("INSERT INTO opp_notes(opp_id, author, at, text) VALUES(?,?,?,?)", (opp_id, actor, iso(utcnow()), text))
        store.x("UPDATE assignments SET first_action_at=COALESCE(first_action_at, ?) WHERE opp_id=?", (iso(utcnow()), opp_id))


def mark_done(store, opp_id, actor):
    ensure(store)
    store.x("UPDATE assignments SET done=1, first_action_at=COALESCE(first_action_at, ?) WHERE opp_id=?",
            (iso(utcnow()), opp_id))


def hours_left(o, cfg, now=None):
    """ساعت باقی‌مانده تا مهلت یا تا F=۰٫۲۵ (پس از آن فرصت عملاً سرد است)."""
    now = parse_iso(now) or utcnow()
    F = jload(o.get("fields_json"), {}) or {}
    dl = parse_iso(_fv(F, "deadline"))
    if dl:
        return max(0.0, (dl.replace(hour=23, minute=59) - now).total_seconds() / 3600)
    fr = o.get("freshness") or 0
    if fr <= 0.25:
        return 0.0
    mode = _fv(F, "mode") or "unknown"
    hl = cfg["half_life_days"].get(mode) or cfg["half_life_days"].get("unknown", 3.0)
    upd = parse_iso(o.get("updated_at")) or now                  # freshness آخرین امتیازدهی است
    left = hl * 24 * math.log2(fr / 0.25) - max(0.0, (now - upd).total_seconds() / 3600)
    return max(0.0, left)


def worklist(store, cfg, user=None, now=None, limit=200, kind="demand", where=None):
    """صف کار: فرصت‌های واگذارشده به کاربر + فرصت‌های بی‌صاحب صف بررسی/مستقیم، مرتب بر اساس فوریت."""
    ensure(store)
    now = parse_iso(now) or utcnow()
    asg = {a["opp_id"]: a for a in store.q("SELECT * FROM assignments WHERE done=0")}
    rows = store.q("SELECT * FROM opportunities WHERE kind=? AND route IN ('direct','human','legal') "
                   "AND status IN ('open','broker','confirmed') ORDER BY score DESC LIMIT 2000", (kind,))
    if where:
        rows = [o for o in rows if where(o)]
    out = []
    for o in rows:
        a = asg.get(o["opp_id"])
        if a and user and a["assignee"] != user:
            continue
        h = hours_left(o, cfg, now)
        if h <= 0 and not (a and a["followup_at"]):
            continue
        due = parse_iso(a["followup_at"]) if a and a["followup_at"] else None
        pr = (o["score"] or 0) / (max(h, 1.0) ** 0.35)      # فوریت ملایم: امتیاز بالا با چند روز فرصت بالاتر از امتیاز کم رو به انقضا
        if due and due <= now:
            pr += 10       # پیگیری سررسیدشده همیشه بالای صف
        out.append({**o, "hours_left": round(h, 1), "priority": round(pr, 4), "assignee": a["assignee"] if a else None,
                    "followup_at": a["followup_at"] if a else None, "followup_note": a["followup_note"] if a else None,
                    "overdue": bool(due and due <= now)})
    out.sort(key=lambda x: -x["priority"])
    return out[:limit]


def response_stats(store, days=7, now=None):
    """زمان پاسخ: از اولین کشف فرصت تا اولین اقدام (واگذاری/یادداشت/برچسب)."""
    ensure(store)
    now = parse_iso(now) or utcnow()
    t0 = iso(now - timedelta(days=days))
    hrs = []
    labeled = {r["opp_id"]: r["at"] for r in store.q("SELECT opp_id, MIN(created_at) at FROM feedback GROUP BY opp_id")}
    for o in store.q("SELECT o.opp_id, o.first_seen, a.first_action_at FROM opportunities o LEFT JOIN assignments a "
                     "ON a.opp_id=o.opp_id WHERE o.first_seen>=? AND o.route IN ('direct','human')", (t0,)):
        acts = [x for x in (o["first_action_at"], labeled.get(o["opp_id"])) if x]
        if acts and o["first_seen"]:
            hrs.append((parse_iso(min(acts)) - parse_iso(o["first_seen"])).total_seconds() / 3600)
    total = store.one("SELECT COUNT(*) n FROM opportunities WHERE first_seen>=? AND route IN ('direct','human')", (t0,))["n"]
    overdue = store.one("SELECT COUNT(*) n FROM assignments WHERE done=0 AND followup_at IS NOT NULL AND followup_at<?",
                        (iso(now),))["n"]
    return {"window_days": days, "opportunities": total, "actioned": len(hrs),
            "median_response_h": round(median(hrs), 1) if hrs else None,
            "untouched": total - len(hrs), "overdue_followups": overdue}
