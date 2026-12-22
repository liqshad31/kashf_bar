"""بخش ۹-۱ و ۱۰: حلقه بازخورد — به‌روزرسانی بیزی اعتبار منبع و منتشرکننده."""
import math

from .score import logit
from .util import utcnow, iso, jload, jdump, parse_iso

LABELS = {
    "VALID_CURRENT": "واقعی و جاری",
    "VALID_EXPIRED": "واقعی ولی منقضی",
    "BROKER": "بار واقعی از طرف واسطه",
    "FAKE": "جعلی یا کلاهبرداری",
    "UNREACHABLE": "تماس ممکن نشد",
    "WON": "به قرارداد منجر شد",
}
POSITIVE = {"VALID_CURRENT", "VALID_EXPIRED", "WON"}


def source_R(src: dict) -> float:
    return (src["alpha"] + (src["verified_n"] or 0)) / (src["alpha"] + src["beta"] + (src["reviewed_n"] or 0))


def publisher_R(store, source_id, publisher_id, k=10.0) -> float:
    """منتشرکننده تازه = اعتبار سطح منبع؛ با بازخورد، پسین منتشرکننده با پیشین برگرفته از منبع."""
    src = store.one("SELECT * FROM sources WHERE source_id=?", (source_id,))
    if not src:
        return 0.5
    Rs = source_R(src)
    pub = store.one("SELECT * FROM publishers WHERE publisher_id=?", (publisher_id,)) if publisher_id else None
    if not pub or not (pub["reviewed_n"] or 0):
        return Rs
    a0, b0 = Rs * k, (1 - Rs) * k
    return (a0 + pub["verified_n"]) / (a0 + b0 + pub["reviewed_n"])


def apply_label(store, opp_id: str, label: str, reviewer: str, notes: str = "") -> dict:
    if label not in LABELS:
        raise ValueError(f"برچسب نامعتبر: {label}. مجاز: {', '.join(LABELS)}")
    opp = store.one("SELECT * FROM opportunities WHERE opp_id=?", (opp_id,))
    if not opp:
        raise KeyError(f"فرصت {opp_id} پیدا نشد")
    now = utcnow()
    f = jload(opp["fields_json"], {}) or {}
    snap = None
    if opp["r_source"] is not None:       # ویژگیها پیش از اثر همین برچسب (بدون نشت)
        snap = jdump({"logit_R": logit(opp["r_source"]), "V": opp["v_issuer"] or 0.0,
                      "lnN": math.log(1 + (opp["n_independent"] or 0)), "C": opp["completeness"] or 0.0,
                      "Cons": 1.0 if opp["consistency"] is None else opp["consistency"], "risk": opp["risk_n"] or 0})
    created = parse_iso(opp["created_at"])
    age = (now - created).total_seconds() / 86400 if created else None
    mode = ((f.get("mode") or {}).get("value")) or "unknown"
    if f.get("tender_number") and '"A"' in (opp["components_json"] or ""):
        mode = "tender"
    store.x("INSERT INTO feedback(opp_id,label,reviewer,notes,created_at,features_json,p_at_label,route_at_label,"
            "age_days,mode,score_at_label) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (opp_id, label, reviewer, notes, iso(now), snap, opp["p_valid"], opp["route"], age, mode, opp["score"]))
    evs = store.q("SELECT evidence_id, source_id, publisher_id FROM evidence WHERE evidence_id IN (%s)"
                  % ",".join("?" * len(jload(opp["evidence_ids_json"], []))), jload(opp["evidence_ids_json"], []))
    srcs = {e["source_id"] for e in evs}
    pubs = {e["publisher_id"] for e in evs if e["publisher_id"]}
    try:   # v2.6.1: برچسب = اولین اقدام روی فرصت؛ FAKE → شماره‌های آگهی مسدود (پرچم خطر برای آگهی‌های بعدی)
        from .crm import ensure as crm_ensure, set_contact
        crm_ensure(store)
        store.x("UPDATE assignments SET first_action_at=COALESCE(first_action_at, ?), done=CASE WHEN ? THEN 1 ELSE done END "
                "WHERE opp_id=?", (iso(now), int(label in ("FAKE", "WON", "VALID_EXPIRED")), opp_id))
        if label == "FAKE":
            for ph in ((f.get("contact") or {}).get("value") or {}).get("phones", []):
                set_contact(store, ph, reviewer, blocked=1, block_reason="برچسب جعلی روی " + opp_id)
    except Exception as ex:
        store.audit(reviewer, "crm_hook_error", {"opp_id": opp_id, "error": str(ex)[:200]})
    for s in srcs:
        if label in POSITIVE:
            store.x("UPDATE sources SET verified_n=verified_n+1, reviewed_n=reviewed_n+1 WHERE source_id=?", (s,))
        elif label == "FAKE":
            store.x("UPDATE sources SET fake_n=fake_n+1, reviewed_n=reviewed_n+1 WHERE source_id=?", (s,))
    for p in pubs:
        if label in POSITIVE:
            store.x("UPDATE publishers SET verified_n=verified_n+1, reviewed_n=reviewed_n+1 WHERE publisher_id=?", (p,))
        elif label == "FAKE":
            store.x("UPDATE publishers SET fake_n=fake_n+1, reviewed_n=reviewed_n+1 WHERE publisher_id=?", (p,))
        elif label == "BROKER":
            store.x("UPDATE publishers SET broker_n=broker_n+1, reviewed_n=reviewed_n+1 WHERE publisher_id=?", (p,))
    status = {"VALID_CURRENT": "confirmed", "VALID_EXPIRED": "expired", "BROKER": "broker", "FAKE": "fake",
              "WON": "won"}.get(label, opp["status"])
    store.x("UPDATE opportunities SET label=?, status=?, updated_at=? WHERE opp_id=?",
            (label, status, iso(utcnow()), opp_id))
    store.audit(reviewer or "unknown", "label", {"opp_id": opp_id, "label": label, "notes": notes,
                                                 "sources": sorted(srcs), "publishers": sorted(pubs)})
    return {"opp_id": opp_id, "label": label, "sources": sorted(srcs), "publishers": sorted(pubs)}


def latest_label(store, opp_id):
    r = store.one("SELECT label FROM feedback WHERE opp_id=? AND label != 'UNREACHABLE' ORDER BY id DESC LIMIT 1",
                  (opp_id,))
    return r["label"] if r else None


def decay(store, factor: float = 0.98, actor="system"):
    """فراموشی ماهانه: شمارش‌های مشاهده‌شده × ۰٫۹۸؛ پیشین (α, β) حفظ می‌شود."""
    for t in ("sources", "publishers"):
        store.x(f"UPDATE {t} SET verified_n=verified_n*?, fake_n=fake_n*?, reviewed_n=reviewed_n*?",
                (factor, factor, factor))
    store.set_meta("last_decay", iso(utcnow()))
    store.audit(actor, "decay", {"factor": factor})
