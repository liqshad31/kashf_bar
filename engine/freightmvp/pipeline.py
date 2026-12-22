"""بخش ۱۵-۱: خط لوله کامل
منبع → بایگانی خام → نرمال‌سازی → استخراج (+LLM اختیاری) با کنترل بازه → دسته → فیلتر بین‌المللی →
حذف تکرار و شواهد مستقل → بررسی صادرکننده، پرچم خطر، تحریم → Score → ارجاع → صف بررسی."""
import re
from collections import defaultdict
from datetime import timedelta

from . import MODEL_VERSION, RULES_VERSION, WEIGHTS_VERSION
from .classify import classify, SUPPLY_OR_OTHER
from .dedup import cluster, independent_count, simhash
from .extract import extract, check_fields
from .feedback import publisher_R, latest_label
from .learn import active_model, calibrate
from .sanctions import screen_opportunity
from .score import completeness, p_valid, freshness, value, route, explain
from .util import utcnow, iso, parse_iso, sha256_hex, jdump, jload
from .verify import consistency, risk_flags, issuer_checks
from .loadboard import enrich as lb_enrich, parse as lb_parse, segment_texts

TIER_RANK = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}
RE_CLOSED = re.compile(r"(?:بار رفت|بارگیری شد|تکمیل شد|واگذار شد|لغو شد|loaded|closed|cancelled|груз ушел|"
                       r"закрыт|kapandı|yüklendi|تم التحميل)")


def ingest(store, cfg, *, source_id, text, published_at, url=None, publisher_id=None, title=None, meta=None,
           raw_bytes=None, kind="post", tier=None, source_name=None):
    """ورود یک سند/پست: نسخه خام در بایگانی تغییرناپذیر ثبت و یک «شاهد» ساخته می‌شود."""
    src = store.ensure_source(source_id, tier=tier or "D", name=source_name, cfg=cfg)
    payload = raw_bytes if raw_bytes is not None else jdump(
        {"text": text, "url": url, "published_at": iso(published_at), "title": title, "meta": meta}).encode("utf-8")
    sid, sha = store.archive_raw(source_id, url, payload, published_at=published_at, kind=kind, headers=meta)
    eid = "EV-" + sha256_hex(f"{source_id}|{url or ''}|{sha256_hex(text or '')}")[:16]
    if publisher_id:
        store.ensure_publisher(publisher_id, source_id, published_at)
    cur = store.x("INSERT OR IGNORE INTO evidence(evidence_id,snapshot_id,source_id,publisher_id,tier,url,text,title,"
                  "meta_json,published_at,created_at,status) VALUES(?,?,?,?,?,?,?,?,?,?,?, 'new')",
                  (eid, sid, source_id, publisher_id, src["tier"], url, text, title, jdump(meta or {}),
                   iso(published_at), iso(utcnow())))
    if cur.rowcount:      # v2.6.1: افزایشی به‌جای شمارش کل جدول در هر ورود (پیچیدگی خطی به‌جای درجه دو)
        store.x("UPDATE sources SET evidence_n=COALESCE(evidence_n,0)+1 WHERE source_id=?", (source_id,))
    return eid


def _ev(row):
    e = dict(row)
    e["fields"] = jload(e.get("fields_json"), {}) or {}
    e["meta"] = jload(e.get("meta_json"), {}) or {}
    e["simhash"] = int(e["simhash"]) if e.get("simhash") else None
    return e


def _behavior(store, now):
    idx = defaultdict(lambda: {"posts": 0, "channels": set(), "routes": set()})
    for r in store.q("SELECT phones, publisher_id, fields_json FROM evidence WHERE phones IS NOT NULL AND phones!='' "
                     "AND published_at >= ?", (iso(now - timedelta(days=7)),)):
        f = jload(r["fields_json"], {}) or {}
        o = ((f.get("origin") or {}).get("value") or {}).get("code")
        d = ((f.get("destination") or {}).get("value") or {}).get("code")
        for p in r["phones"].split(","):
            idx[p]["posts"] += 1
            idx[p]["channels"].add(r["publisher_id"])
            if o or d:
                idx[p]["routes"].add((o, d))
    return idx


LB_STATUS = {"status": "status_update", "service": "service", "noise": "noise", "needs_ocr": "needs_ocr"}


def _split_multi(store, cfg) -> int:
    """پست چندباره پیام‌رسان → یک شاهد مستقل برای هر مسیر (والد با وضعیت split نگه داشته می‌شود)."""
    if not (cfg.get("loadboard") or {}).get("split", True):
        return 0
    n = 0
    for row in store.q("SELECT * FROM evidence WHERE status='new' AND tier IN ('C','D')"):
        meta = jload(row["meta_json"], {}) or {}
        if meta.get("segment"):
            continue
        r = lb_parse(row["text"] or "", meta.get("type"))
        if r["kind"] != "load" or len(r["segments"]) < 2:
            continue
        texts = segment_texts(r, row["text"] or "")
        for k, txt in enumerate(texts, 1):
            m2 = dict(meta)
            m2.update({"parent": row["evidence_id"], "segment": k, "segments": len(texts)})
            store.x("INSERT OR IGNORE INTO evidence(evidence_id,snapshot_id,source_id,publisher_id,tier,url,text,title,"
                    "meta_json,published_at,created_at,status) VALUES(?,?,?,?,?,?,?,?,?,?,?, 'new')",
                    (row["evidence_id"] + "-s" + str(k), row["snapshot_id"], row["source_id"], row["publisher_id"],
                     row["tier"], (row["url"] + "#s" + str(k)) if row["url"] else None, txt, row["title"],
                     jdump(m2), row["published_at"], iso(utcnow())))
        store.x("UPDATE evidence SET status='split', class='SPLIT' WHERE evidence_id=?", (row["evidence_id"],))
        n += 1
    return n


def _close_by_source(store, cfg, publisher_id, when, actor) -> int:
    """«تمامی بارهای بالا تمام شد» → بارهای همان ناشر در N ساعت پیش بسته می‌شوند (پیش‌فرض ۷۲ ساعت)."""
    hrs = (cfg.get("loadboard") or {}).get("close_window_hours", 72)
    t1 = parse_iso(when)
    if not t1:
        return 0
    ids = [r["evidence_id"] for r in store.q(
        "SELECT evidence_id FROM evidence WHERE publisher_id=? AND status IN ('demand','domestic') "
        "AND published_at>=? AND published_at<?", (publisher_id, iso(t1 - timedelta(hours=hrs)), iso(t1)))]
    for e in ids:
        store.x("UPDATE evidence SET status='closed_by_source' WHERE evidence_id=?", (e,))
    if ids:
        store.audit(actor, "closed_by_source", {"publisher_id": publisher_id, "at": iso(t1), "evidence": ids})
    return len(ids)


def _apply_closures(store, now, win) -> int:
    """فرصتی که همه شواهدش را ناشر بسته اعلام کرده → وضعیت closed_by_source (از صف بررسی خارج می‌شود)."""
    closed = {r["evidence_id"] for r in store.q(
        "SELECT evidence_id FROM evidence WHERE status='closed_by_source' AND published_at>=?",
        (iso(now - timedelta(days=win)),))}
    if not closed:
        return 0
    n = 0
    for o in store.q("SELECT opp_id, evidence_ids_json, status FROM opportunities WHERE status IN ('open','broker')"):
        ids = set(jload(o["evidence_ids_json"], []) or [])
        if ids and ids <= closed:
            store.x("UPDATE opportunities SET status='closed_by_source', updated_at=? WHERE opp_id=?",
                    (iso(now), o["opp_id"]))
            n += 1
    return n


def process(store, cfg, now=None, llm=None, sanctions=None, actor="system", rescore_only=False, _ocr_pass=False) -> dict:
    now = parse_iso(now) or utcnow()
    stats = {"processed": 0, "demand": 0, "supply": 0, "domestic": 0, "opportunities": 0, "candidate_pairs": 0,
             "llm_used": 0, "rejected_fields": 0}
    wm = active_model(store, "weights")
    stats["weights_version"] = (wm or {}).get("version") or WEIGHTS_VERSION
    tm = None
    try:
        from .textmodel import load_active
        tm = load_active(store)
    except Exception as e:
        stats["text_model_error"] = str(e)[:200]
    stats["classifier_version"] = tm.version if tm else "rules-only"
    if not rescore_only:
      with store.batch():
        stats["split_posts"] = _split_multi(store, cfg)
        beh = _behavior(store, now)
        for row in store.q("SELECT * FROM evidence WHERE status='new' ORDER BY published_at"):
            stats["processed"] += 1
            ex = extract(row["text"] or "", row["published_at"])
            fields, rejected = check_fields(row["text"] or "", ex["fields"], row["published_at"])
            llm_used = 0
            if llm is not None and cfg["llm"].get("enabled") and ex["rule_conf"] < cfg["llm"]["min_rule_conf"]:
                try:
                    fields, llm_rej = llm.fill(row["text"] or "", fields, row["published_at"], store=store)
                    rejected += llm_rej
                    llm_used = 1
                    stats["llm_used"] += 1
                except Exception as e:  # بخش ۱۸: خطای مدل → ادامه با قواعد
                    store.audit(actor, "llm_error", {"evidence_id": row["evidence_id"], "error": str(e)[:300]})
            stats["rejected_fields"] += len(rejected)
            phones = (fields.get("contact") or {}).get("value", {}).get("phones", [])
            for p in phones:
                store.x("INSERT OR IGNORE INTO phone_first_seen VALUES(?,?)", (p, row["published_at"]))
            b = beh.get(phones[0]) if phones else None
            behavior = {"phone_posts_7d": b["posts"], "phone_channels": len(b["channels"]),
                        "phone_routes": len(b["routes"])} if b else {}
            cls = classify(ex["norm"], fields, row["tier"], behavior, row["title"], text_model=tm)
            lbk, lbr = None, None
            if (cfg.get("loadboard") or {}).get("enabled", True) and row["tier"] in ("C", "D"):
                meta = jload(row["meta_json"], {}) or {}
                lbr = lb_enrich(row["text"] or "", fields, cls, row["tier"], meta.get("type"))
                fields, cls, lbk = lbr["fields"], lbr["cls"], lbr["kind"]
            if (cfg.get("cargo_kb") or {}).get("enabled", True):
                try:      # دانشنامه کالا: خطرناک بودن، کاربری مجاز، پرسش‌های مسدودکننده تماس
                    from .cargo_kb import kb as _cargo_kb
                    fields = _cargo_kb().enrich(row["text"] or "", fields)
                except Exception as e:
                    stats["cargo_kb_error"] = str(e)[:200]
            oc = ((fields.get("origin") or {}).get("value") or {}).get("country")
            dc = ((fields.get("destination") or {}).get("value") or {}).get("country")
            intl = (oc != dc) if (oc and dc) else None
            if lbk == "load":
                intl = lbr["intl"]      # مرز خروج، پلمپ، کرایه ارزی و مقصد ناشناخته داخلی را تجزیه‌گر می‌شناسد
            if lbk in LB_STATUS:
                status = LB_STATUS[lbk]
            elif cls["label"] == SUPPLY_OR_OTHER:
                status = "supply"
            elif intl is False:
                status = "domestic"   # خارج از دامنه فاز اول
            else:
                status = "demand"
            stats[status] = stats.get(status, 0) + 1
            if lbk == "status" and lbr["closed"] and row["publisher_id"]:
                stats["closed_by_source"] = stats.get("closed_by_source", 0) + _close_by_source(
                    store, cfg, row["publisher_id"], row["published_at"], actor)
            store.x("UPDATE evidence SET lang=?, norm_text=?, fields_json=?, class=?, class_json=?, status=?, simhash=?,"
                    " phones=?, rule_conf=?, rejected_json=?, llm_used=?, international=?, iran_related=? "
                    "WHERE evidence_id=?",
                    (ex["lang"], ex["norm"], jdump(fields), cls["label"], jdump(cls), status, str(simhash(ex["norm"])),
                     ",".join(phones), ex["rule_conf"], jdump(rejected), llm_used,
                     None if intl is None else int(intl), int("IR" in (oc, dc)), row["evidence_id"]))
    if not rescore_only and not _ocr_pass and (cfg.get("ocr") or {}).get("enabled", True):
        try:      # v2.6.2: پست تصویری → OCR (یا صف رونویسی) → شاهد فرزند در همین اجرا پردازش میشود
            from .ocr import run_ocr
            stats["ocr"] = run_ocr(store, cfg, limit=int((cfg.get("ocr") or {}).get("per_run", 100)), actor=actor)
            if stats["ocr"]["accepted"]:
                sub = process(store, cfg, now=now, llm=llm, sanctions=sanctions, actor=actor, _ocr_pass=True)
                for k2 in ("processed", "demand", "domestic", "supply"):
                    sub[k2] = sub.get(k2, 0) + stats.get(k2, 0)
                sub["ocr"] = stats["ocr"]
                return sub
        except Exception as e:
            stats["ocr_error"] = str(e)[:200]
    # خوشه‌بندی و امتیازدهی
    win = cfg["dedup"].get("window_days", 30)
    evs = [_ev(r) for r in store.q("SELECT * FROM evidence WHERE status='demand' AND published_at >= ?",
                                   (iso(now - timedelta(days=win)),))]
    by_id = {e["evidence_id"]: e for e in evs}
    groups, cands = cluster(evs, cfg["dedup"]["merge"], cfg["dedup"]["candidate"], cfg["dedup"]["simhash_max_hamming"])
    for a, b, s in cands:
        store.x("INSERT OR IGNORE INTO review_pairs VALUES(?,?,?,?)", (a, b, s, iso(now)))
    stats["candidate_pairs"] = len(cands)
    touched = set()
    with store.batch():
        for g in groups:
            opp = score_cluster(store, cfg, [by_id[x] for x in g], now, sanctions, actor, wm=wm)
            touched.add(opp["opp_id"])
        sc = cfg.get("scope") or {}
        if sc.get("domestic"):     # v2.6.3: بار داخلی — خوشهبندی و امتیاز جدا، صف جدا (kind='domestic')
            dwin = sc.get("domestic_window_days", 7)
            devs = [_ev(r) for r in store.q("SELECT * FROM evidence WHERE status='domestic' AND published_at >= ?",
                                            (iso(now - timedelta(days=dwin)),))]
            dby = {e["evidence_id"]: e for e in devs}
            dgroups, _ = cluster(devs, cfg["dedup"]["merge"], cfg["dedup"]["candidate"], cfg["dedup"]["simhash_max_hamming"])
            for g in dgroups:
                touched.add(score_cluster(store, cfg, [dby[x] for x in g], now, sanctions, actor, wm=wm,
                                          kind="domestic")["opp_id"])
            stats["domestic_opportunities"] = len(dgroups)
        _refresh_old(store, cfg, now, touched)
        stats["closed_opportunities"] = _apply_closures(store, now, win)
    stats["opportunities"] = len(groups)
    try:
        from .predictive import update_forecasts
        stats["forecasts"] = update_forecasts(store, cfg, now)
    except Exception as e:
        stats["forecasts_error"] = str(e)[:200]
    try:
        from .metrics import snapshot_daily_top
        snapshot_daily_top(store, now)
    except Exception as e:
        stats["daily_top_error"] = str(e)[:200]
    store.audit(actor, "process", stats)
    return stats


def merge_fields(evs):
    order = sorted(evs, key=lambda e: (TIER_RANK.get(e.get("tier"), 9), e.get("published_at") or ""))
    out = {}
    for e in order:
        for k, f in (e.get("fields") or {}).items():
            if k == "contact":
                continue
            cur = out.get(k)
            if cur is None or (cur.get("src") == "llm" and f.get("src") == "rule"):
                out[k] = {**f, "evidence_id": e["evidence_id"]}
    phones, emails = [], []
    for e in order:
        c = (e.get("fields") or {}).get("contact", {}).get("value") or {}
        phones += [p for p in c.get("phones", []) if p not in phones]
        emails += [m for m in c.get("emails", []) if m not in emails]
    if phones or emails:
        out["contact"] = {"value": {"phones": phones, "emails": emails}, "src": "rule"}
    return out


def _opp_intl(evs, oc, dc):
    """بین‌المللی بودن فرصت: اگر هر شاهد (با مرز خروج/پلمپ/مقصد مرزی) بین‌المللی باشد → ۱؛ ورنه مقایسه کشورها."""
    flags = [e.get("international") for e in evs]
    if 1 in flags:
        return 1
    if oc and dc:
        return int(oc != dc)
    return 0 if flags and all(f == 0 for f in flags) else None


def _opp_id(evs):
    first = min(evs, key=lambda e: (e.get("published_at") or "", e["evidence_id"]))
    return "OPP-" + sha256_hex(first["evidence_id"])[:12].upper()


def _tender_verified(store, evs, fields):
    tn = (fields.get("tender_number") or {}).get("value")
    if not tn:
        return False
    if any(e.get("tier") == "A" and (e["fields"].get("tender_number") or {}).get("value") == tn for e in evs):
        return True
    for r in store.q("SELECT fields_json FROM evidence WHERE tier='A' AND fields_json LIKE ?", (f'%"{tn}"%',)):
        if ((jload(r["fields_json"], {}) or {}).get("tender_number") or {}).get("value") == tn:
            return True
    return False


def score_cluster(store, cfg, evs, now, sl=None, actor="system", wm=None, kind="demand") -> dict:
    opp_id = _opp_id(evs)
    fields = merge_fields(evs)
    tiers = sorted({e.get("tier") for e in evs if e.get("tier")})
    N, _ = independent_count(evs)
    R = max(publisher_R(store, e["source_id"], e.get("publisher_id")) for e in evs)
    tv = _tender_verified(store, evs, fields)
    iss = issuer_checks(fields, store.org_lookup, tv, cfg)
    first_pub = min((e.get("published_at") for e in evs if e.get("published_at")), default=iso(now))
    cons = consistency(fields, first_pub)
    phones = (fields.get("contact") or {}).get("value", {}).get("phones", [])
    pfs = {r["phone"]: r["first_seen"] for r in store.q(
        "SELECT * FROM phone_first_seen WHERE phone IN (%s)" % ",".join("?" * len(phones)), phones)} if phones else {}
    installed = parse_iso(store.get_meta("installed_at")) or now
    norm_all = "\n".join(e.get("norm_text") or "" for e in evs)
    ctx = {"phone_first_seen": pfs, "published_at": first_pub, "system_age_days": (now - installed).days,
           "issuer_flags": iss["flags"]}
    flags, seen = [], set()
    for c, m in risk_flags(norm_all, fields, ctx, cfg):
        if c not in seen:
            seen.add(c); flags.append((c, m))
    from .crm import blocked_phones
    for ph, why in blocked_phones(store, phones).items():     # v2.6.1: فهرست سیاه شماره
        if "blocked_phone" not in seen:
            seen.add("blocked_phone"); flags.append(("blocked_phone", "شماره " + ph + " مسدود است: " + why))
    C = completeness(fields)
    wp = (wm or {}).get("params") or {}
    P_raw, z, terms = p_valid(R, iss["V"], N, C, cons["score"], len(flags), wp.get("weights") or cfg["weights"])
    P = calibrate(P_raw, wp.get("calibrator"))
    wver = (wm or {}).get("version") or WEIGHTS_VERSION
    label = latest_label(store, opp_id)
    latest = max(evs, key=lambda e: e.get("published_at") or "")
    closed = bool(RE_CLOSED.search(latest.get("norm_text") or "")) or label == "VALID_EXPIRED"
    is_tender = any(e.get("tier") == "A" for e in evs) and bool(fields.get("tender_number"))
    mode = (fields.get("mode") or {}).get("value") or "unknown"
    F = freshness(mode, first_pub, now, (fields.get("deadline") or {}).get("value"), closed, is_tender,
                  cfg["half_life_days"])
    if kind == "domestic":      # v2.6.3: حاشیه سود بار داخلی جدا (پیشفرض ۰٫۴ در برابر ۰٫۷)
        sc = cfg.get("scope") or {}
        cfg = {**cfg, "company": {**cfg["company"], "default_margin": sc.get("domestic_margin", 0.4)}}
    val = value(fields, cfg)
    sanc = screen_opportunity(sl, fields, cfg)
    opp = {"opp_id": opp_id, "p_valid": P, "value": val["value"], "tiers": tiers, "label": label,
           "sanctions": sanc["result"], "n_independent": N, "checks": iss["checks"], "risk_flags": flags,
           "violations": cons["violations"], "deadline": (fields.get("deadline") or {}).get("value")}
    opp["score"] = round(P * F * val["value"], 4)
    opp["route"] = route(opp, cfg)
    expl = explain(opp, now)
    status = {"VALID_CURRENT": "confirmed", "BROKER": "broker", "FAKE": "fake", "WON": "won"}.get(label, "open")
    if F == 0 or (kind == "domestic" and F < 0.05):
        status = "expired"
    old = store.one("SELECT route, status, first_seen FROM opportunities WHERE opp_id=?", (opp_id,))
    oc = ((fields.get("origin") or {}).get("value") or {}).get("country")
    dc = ((fields.get("destination") or {}).get("value") or {}).get("country")
    row = {"opp_id": opp_id, "kind": kind, "evidence_ids_json": jdump(sorted(e["evidence_id"] for e in evs)),
           "fields_json": jdump(fields), "n_independent": N, "r_source": round(R, 4), "v_issuer": iss["V"],
           "completeness": C, "consistency": cons["score"], "risk_n": len(flags), "p_valid": round(P, 4),
           "freshness": round(F, 4), "value": val["value"], "score": opp["score"], "status": status,
           "route": opp["route"], "label": label, "explanation": expl,
           "components_json": jdump({"p_raw": round(P_raw, 4), "logit": round(z, 4), "terms": {k: round(v, 4) for k, v in terms.items()},
                                     "value": val, "tiers": tiers}),
           "sanctions": sanc["result"], "sanctions_json": jdump(sanc), "risk_flags_json": jdump(flags),
           "checks_json": jdump(iss["checks"]), "violations_json": jdump(cons["violations"]),
           "international": _opp_intl(evs, oc, dc), "iran_related": int("IR" in (oc, dc) or bool(fields.get("route_text"))),
           "model_version": MODEL_VERSION, "rules_version": RULES_VERSION, "weights_version": wver,
           "first_seen": (old or {}).get("first_seen") or iso(now), "created_at": first_pub, "updated_at": iso(now)}
    store.upsert("opportunities", row, "opp_id")
    for ct, res in iss["checks"]:
        store.x("INSERT INTO verifications(opp_id,check_type,result,evidence_uri,checked_at) VALUES(?,?,?,?,?)",
                (opp_id, ct, str(res), "", iso(now)))
    if not old or old["route"] != opp["route"] or old["status"] != status:
        store.audit(actor, "opp_route", {"opp_id": opp_id, "from": (old or {}).get("route"), "to": opp["route"],
                                         "status": status, "score": opp["score"], "model_version": MODEL_VERSION,
                                         "rules_version": RULES_VERSION, "weights_version": wver})
    return row


def _refresh_old(store, cfg, now, touched):
    """فرصت‌هایی که شاهد تازه‌ای ندارند: فقط تازگی و امتیاز به‌روز می‌شود."""
    for o in store.q("SELECT * FROM opportunities WHERE kind IN ('demand','domestic') AND status NOT IN ('expired','fake')"):
        if o["opp_id"] in touched:
            continue
        f = jload(o["fields_json"], {}) or {}
        mode = (f.get("mode") or {}).get("value") or "unknown"
        F = freshness(mode, o["created_at"], now, (f.get("deadline") or {}).get("value"),
                      o["label"] == "VALID_EXPIRED", bool(f.get("tender_number")) and '"A"' in (o["components_json"] or ""),
                      cfg["half_life_days"])
        s = round((o["p_valid"] or 0) * F * (o["value"] or 0), 4)
        st = "expired" if F == 0 or (o["kind"] == "domestic" and F < 0.05) else o["status"]   # بار داخلی سرد → بایگانی
        store.x("UPDATE opportunities SET freshness=?, score=?, status=?, updated_at=? WHERE opp_id=?",
                (round(F, 4), s, st, iso(now), o["opp_id"]))
