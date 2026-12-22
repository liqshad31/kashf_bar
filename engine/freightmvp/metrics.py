"""بخش ۱۲ (شاخصهای سنجش)، ۱۳-۱ (پایش سلامت با Prometheus/Grafana) و ۱۰-۴ (پایش ماهانه رانش داده با PSI)."""
import bisect
import csv
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import timedelta

from .learn import POSITIVE, NEGATIVE, ece, brier, list_models
from .normalize import norm_text
from .util import utcnow, iso, parse_iso, to_tehran, jload, jdump, fa_num

TARGETS = {"precision_at_20": 0.70, "precision_at_20_phase3": 0.80, "latency_messenger_min": 15,
           "latency_tender_min": 60, "coverage": 0.95, "fake_pass_rate": 0.02, "ece": 0.05, "macro_f1": 0.85,
           "recall_shipper": 0.90, "field_f1": 0.85}
VALID_REAL = {"VALID_CURRENT", "WON"}


def tehran_day(dt):
    return to_tehran(dt).strftime("%Y-%m-%d")


def snapshot_daily_top(store, now=None, k=20):
    """«۲۰ فرصت برتر روز» را با بیشینه امتیاز همان روز نگه میدارد. فرصتی که بعداً FAKE شود از فهرست روز
    حذف نمیشود؛ بنابراین Precision@20 دچار سوگیری بازمانده نمیشود."""
    now = parse_iso(now) or utcnow()
    day = tehran_day(now)
    rows = store.q("SELECT opp_id, score, route FROM opportunities WHERE kind='demand' AND route IN ('direct','human') "
                   "AND status NOT IN ('expired','fake') ORDER BY score DESC LIMIT ?", (k,))
    for r in rows:
        store.x("INSERT INTO daily_top(day,opp_id,max_score,route) VALUES(?,?,?,?) ON CONFLICT(day,opp_id) DO UPDATE "
                "SET max_score=MAX(max_score, excluded.max_score), route=excluded.route",
                (day, r["opp_id"], r["score"] or 0, r["route"]))
    return len(rows)


def _fb(store):
    first, last = {}, {}
    for r in store.q("SELECT * FROM feedback ORDER BY id"):
        first.setdefault(r["opp_id"], r)
        if r["label"] != "UNREACHABLE":
            last[r["opp_id"]] = r
    return first, last


def precision_at_20(store, now=None, days=30, k=20):
    now = parse_iso(now) or utcnow()
    _, last = _fb(store)
    byday = defaultdict(list)
    for r in store.q("SELECT * FROM daily_top WHERE day >= ?", (tehran_day(now - timedelta(days=days)),)):
        byday[r["day"]].append(r)
    per, L, V = [], 0, 0
    for day in sorted(byday):
        top = sorted(byday[day], key=lambda r: -(r["max_score"] or 0))[:k]
        lab = [r for r in top if r["opp_id"] in last]
        v = sum(1 for r in lab if last[r["opp_id"]]["label"] in VALID_REAL)
        per.append({"day": day, "n": len(top), "labeled": len(lab), "valid": v,
                    "precision": round(v / len(lab), 3) if lab else None})
        L += len(lab)
        V += v
    val = round(V / L, 3) if L else None
    return {"value": val, "labeled": L, "days": per, "target": TARGETS["precision_at_20"],
            "target_phase3": TARGETS["precision_at_20_phase3"],
            "pass": None if val is None else val >= TARGETS["precision_at_20"]}


def detection_latency(store, now=None, days=7, backfill_days=7):
    """فاصله زمان انتشار تا نخستین نمایش در سامانه. موارد بالاتر از ۷ روز «پرکردن گذشته» (استخراج کامل) حسابند."""
    now = parse_iso(now) or utcnow()
    groups, backfill = defaultdict(list), 0
    for o in store.q("SELECT created_at, first_seen, components_json FROM opportunities WHERE kind='demand' AND first_seen >= ?",
                     (iso(now - timedelta(days=days)),)):
        a, b = parse_iso(o["created_at"]), parse_iso(o["first_seen"])
        if not a or not b:
            continue
        lat = max(0.0, (b - a).total_seconds() / 60)
        if lat > backfill_days * 1440:
            backfill += 1
            continue
        tiers = set((jload(o["components_json"], {}) or {}).get("tiers") or [])
        g = "tender" if "A" in tiers else ("messenger" if tiers and tiers <= {"D"} else "other")
        groups[g].append(lat)
    out = {"backfill_excluded": backfill}
    for g, xs in groups.items():
        xs.sort()
        med = statistics.median(xs)
        tgt = {"messenger": TARGETS["latency_messenger_min"], "tender": TARGETS["latency_tender_min"]}.get(g)
        out[g] = {"median_min": round(med, 1), "p90_min": round(xs[int(0.9 * (len(xs) - 1))], 1), "n": len(xs),
                  "target_min": tgt, "pass": None if tgt is None else med < tgt}
    return out


def fake_pass_rate(store, now=None, days=7):
    """سهم FAKE در فرصتهایی که در لحظه برچسب «نمایش مستقیم» (معتبر) بودهاند."""
    now = parse_iso(now) or utcnow()
    first, last = _fb(store)
    since = now - timedelta(days=days)
    shown = [o for o, r in last.items() if parse_iso(r["created_at"]) >= since and first[o].get("route_at_label") == "direct"]
    fake = sum(1 for o in shown if last[o]["label"] == "FAKE")
    val = round(fake / len(shown), 4) if shown else None
    return {"value": val, "fake": fake, "shown_labeled": len(shown), "target": TARGETS["fake_pass_rate"],
            "pass": None if val is None else val < TARGETS["fake_pass_rate"]}


def calibration_stats(store, now=None, days=30):
    now = parse_iso(now) or utcnow()
    first, last = _fb(store)
    since = now - timedelta(days=days)
    p, y = [], []
    for o, r in last.items():
        if r["label"] in POSITIVE | NEGATIVE and parse_iso(r["created_at"]) >= since and first[o].get("p_at_label") is not None:
            p.append(float(first[o]["p_at_label"]))
            y.append(int(r["label"] in POSITIVE))
    e, bins = ece(p, y)
    return {"n": len(p), "ece": e, "brier": None if not p else round(brier(p, y), 4), "bins": bins,
            "target": TARGETS["ece"], "pass": None if e is None or len(p) < 30 else e < TARGETS["ece"]}


def conversion(store, now=None, days=30):
    now = parse_iso(now) or utcnow()
    labs = defaultdict(set)
    for r in store.q("SELECT opp_id, label FROM feedback WHERE created_at >= ?", (iso(now - timedelta(days=days)),)):
        labs[r["opp_id"]].add(r["label"])
    confirmed = [o for o, s in labs.items() if s & {"VALID_CURRENT", "WON"}]
    won = [o for o in confirmed if "WON" in labs[o]]
    return {"confirmed": len(confirmed), "won": len(won),
            "rate": round(len(won) / len(confirmed), 3) if confirmed else None}


def _tn(s):
    return re.sub(r"[^0-9a-z]", "", norm_text(str(s or "")))


def coverage(store, path):
    """پوشش (بخش ۱۲): فهرست شماره مناقصههای حمل که دستی از ستاد پیدا شدهاند در برابر آنچه سامانه دیده است."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if rows and rows[0] and not re.search(r"\d", rows[0][0]):
        hdr = [h.strip().lower() for h in rows[0]]
        col = hdr.index("tender_number") if "tender_number" in hdr else 0
        rows = rows[1:]
    else:
        col = 0
    wanted = [r[col].strip() for r in rows if len(r) > col and r[col].strip()]
    seen = set()
    for r in store.q("SELECT fields_json FROM evidence WHERE fields_json LIKE '%tender_number%'"):
        v = ((jload(r["fields_json"], {}) or {}).get("tender_number") or {}).get("value")
        if v:
            seen.add(_tn(v))
    missing = [w for w in wanted if _tn(w) not in seen]
    val = round(1 - len(missing) / len(wanted), 4) if wanted else None
    return {"value": val, "total": len(wanted), "found": len(wanted) - len(missing), "missing": missing,
            "target": TARGETS["coverage"], "pass": None if val is None else val >= TARGETS["coverage"]}


# ---------------------------------------------------------------- رانش داده
def psi(ref, cur, eps=1e-4):
    R, C = sum(ref.values()), sum(cur.values())
    if not R or not C:
        return None
    s = 0.0
    for k in set(ref) | set(cur):
        r, c = max(ref.get(k, 0) / R, eps), max(cur.get(k, 0) / C, eps)
        s += (c - r) * math.log(c / r)
    return round(s, 4)


def _bin(ref_vals, vals, q=10):
    srt = sorted(ref_vals)
    edges = sorted({srt[int(i * (len(srt) - 1) / q)] for i in range(1, q)})
    return Counter(bisect.bisect_right(edges, v) for v in vals)


def drift(store, now=None, cur_days=30, ref_days=90):
    now = parse_iso(now) or utcnow()
    c0, r0 = iso(now - timedelta(days=cur_days)), iso(now - timedelta(days=cur_days + ref_days))
    cur = store.q("SELECT tier, lang, class FROM evidence WHERE created_at >= ? AND status != 'new'", (c0,))
    ref = store.q("SELECT tier, lang, class FROM evidence WHERE created_at >= ? AND created_at < ? AND status != 'new'", (r0, c0))
    out = {}
    for col in ("tier", "lang", "class"):
        out[col] = psi(Counter(r[col] for r in ref), Counter(r[col] for r in cur))
    pc = [r["p_valid"] for r in store.q("SELECT p_valid FROM opportunities WHERE kind='demand' AND p_valid IS NOT NULL "
                                        "AND created_at >= ?", (c0,))]
    pr = [r["p_valid"] for r in store.q("SELECT p_valid FROM opportunities WHERE kind='demand' AND p_valid IS NOT NULL "
                                        "AND created_at >= ? AND created_at < ?", (r0, c0))]
    out["p_valid"] = psi(_bin(pr, pr), _bin(pr, pc)) if len(pr) >= 20 and pc else None
    res = {}
    for k, v in out.items():
        res[k] = {"psi": v, "status": "insufficient" if v is None else ("stable" if v < 0.1 else
                                                                         ("watch" if v < 0.2 else "drift"))}
    return {"current_days": cur_days, "reference_days": ref_days, "n_current": len(cur), "n_reference": len(ref),
            "features": res, "alert": any(x["status"] == "drift" for x in res.values())}


# ---------------------------------------------------------------- سلامت
def health(store, now=None, verify_chain=True):
    now = parse_iso(now) or utcnow()
    src = store.q("SELECT source_id, notes, last_visit, next_visit FROM sources")
    errors = [s["source_id"] for s in src if (s["notes"] or "").startswith("error")]
    overdue = [s["source_id"] for s in src if s["next_visit"] and parse_iso(s["next_visit"]) < now - timedelta(hours=1)]
    tg = Counter(r["status"] for r in store.q("SELECT status FROM telegram_channels"))
    ae = store.one("SELECT COUNT(*) n FROM alert_errors WHERE at >= ?", (iso(now - timedelta(hours=24)),))["n"]
    out = {"sources": len(src), "source_errors": errors, "sources_overdue": overdue, "telegram": dict(tg),
           "alert_errors_24h": ae, "pending_evidence": store.one("SELECT COUNT(*) n FROM evidence WHERE status='new'")["n"]}
    if verify_chain:
        ok, n, bad = store.audit_verify()
        out.update(audit_chain_ok=ok, audit_entries=n, audit_first_bad=bad)
    return out


def all_metrics(store, cfg=None, now=None):
    now = parse_iso(now) or utcnow()
    ev = lambda k: jload(store.get_meta(k), None)
    tune, hold = ev("last_label_eval_tune"), ev("last_label_eval_holdout")
    lab = hold or tune
    cls = (lab or {}).get("classes") or {}
    return {"at": iso(now), "precision_at_20": precision_at_20(store, now), "latency": detection_latency(store, now),
            "fake_pass_rate": fake_pass_rate(store, now), "calibration": calibration_stats(store, now),
            "conversion": conversion(store, now),
            "classifier": {"source": "holdout" if hold else ("tune" if tune else None), "macro_f1": cls.get("macro_f1"),
                           "recall_shipper": cls.get("recall_shipper"),
                           "pass": None if not cls else (cls.get("macro_f1", 0) >= TARGETS["macro_f1"]
                                                         and cls.get("recall_shipper", 0) >= TARGETS["recall_shipper"])},
            "extraction": {k: v.get("f1") for k, v in ((lab or {}).get("fields") or {}).items()},
            "drift": drift(store, now), "health": health(store, now), "models": list_models(store)}


# ---------------------------------------------------------------- Prometheus
def _esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def prometheus(store, cfg=None, now=None):
    now = parse_iso(now) or utcnow()
    M = {}

    def g(name, val, help_, **labels):
        if val is None:
            return
        M.setdefault(name, [help_, []])[1].append((labels, float(val)))
    g("freightmvp_evidence_total", store.one("SELECT COUNT(*) n FROM evidence")["n"], "Evidence records")
    g("freightmvp_evidence_pending", store.one("SELECT COUNT(*) n FROM evidence WHERE status='new'")["n"], "Unprocessed evidence")
    for r in store.q("SELECT route, COUNT(*) n FROM opportunities WHERE status NOT IN ('expired','fake') GROUP BY route"):
        g("freightmvp_opportunities", r["n"], "Open opportunities by route", route=r["route"])
    for s in store.q("SELECT source_id, notes, last_visit FROM sources"):
        g("freightmvp_source_error", 1 if (s["notes"] or "").startswith("error") else 0, "Source last fetch failed",
          source=s["source_id"])
        lv = parse_iso(s["last_visit"])
        if lv:
            g("freightmvp_source_last_visit_age_seconds", (now - lv).total_seconds(), "Seconds since last visit",
              source=s["source_id"])
    for r in store.q("SELECT status, COUNT(*) n FROM telegram_channels GROUP BY status"):
        g("freightmvp_telegram_channels", r["n"], "Telegram channels by status", status=r["status"])
    g("freightmvp_telegram_posts_total", store.one("SELECT COUNT(*) n FROM telegram_posts")["n"], "Telegram posts stored")
    g("freightmvp_alert_errors_24h", store.one("SELECT COUNT(*) n FROM alert_errors WHERE at >= ?",
                                                (iso(now - timedelta(hours=24)),))["n"], "Alert delivery errors in 24h")
    for grp, v in detection_latency(store, now).items():
        if isinstance(v, dict):
            g("freightmvp_detection_latency_median_minutes", v["median_min"], "Median detection latency", group=grp)
    g("freightmvp_precision_at_20", precision_at_20(store, now)["value"], "Precision@20 (30 days)")
    g("freightmvp_fake_pass_rate", fake_pass_rate(store, now)["value"], "FAKE share among shown-as-valid (7 days)")
    g("freightmvp_calibration_ece", calibration_stats(store, now)["ece"], "Expected calibration error (30 days)")
    lines = []
    for name, (help_, vals) in M.items():
        lines += [f"# HELP {name} {help_}", f"# TYPE {name} gauge"]
        for labels, v in vals:
            lab = ",".join(f'{k}="{_esc(x)}"' for k, x in labels.items())
            lines.append(f"{name}{{{lab}}} {v:g}" if lab else f"{name} {v:g}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- HTML
def _svg_reliability(bins):
    pts = "".join(f"<circle cx='{20 + b['mean_p'] * 220:.1f}' cy='{240 - b['frac_pos'] * 220:.1f}' "
                  f"r='{3 + min(9.0, math.sqrt(b['n'])):.1f}' fill='#1f4e78' opacity='.7'><title>n={b['n']}</title></circle>"
                  for b in bins)
    return ("<svg width='260' height='270' viewBox='0 0 260 270' style='background:#fff;direction:ltr'>"
            "<line x1='20' y1='240' x2='240' y2='20' stroke='#999' stroke-dasharray='4'/>"
            "<line x1='20' y1='240' x2='240' y2='240' stroke='#333'/><line x1='20' y1='240' x2='20' y2='20' stroke='#333'/>"
            f"{pts}<text x='130' y='262' font-size='11' text-anchor='middle'>P predicted → observed valid rate</text></svg>")


def metrics_html(m):
    from .report import e
    st = lambda v: ("<span class='tag direct'>در هدف</span>" if v else
                    ("<span class='tag legal'>خارج از هدف</span>" if v is False else "<span class='tag'>داده ناکافی</span>"))
    num = lambda v, nd=3: "—" if v is None else fa_num(v if isinstance(v, int) else float(v), nd)
    p20, fk, cal, lat = m["precision_at_20"], m["fake_pass_rate"], m["calibration"], m["latency"]
    rows = [("Precision@20 (۳۰ روز)", num(p20["value"]), "≥ ۰٫۷۰ (فاز ۱) / ≥ ۰٫۸۰ (فاز ۳)", st(p20["pass"])),
            ("نرخ جعل عبورکرده (۷ روز)", num(fk["value"]), "< ۰٫۰۲", st(fk["pass"])),
            ("ECE کالیبراسیون (۳۰ روز)", num(cal["ece"]), "< ۰٫۰۵", st(cal["pass"])),
            ("macro-F1 دستهبند", num(m["classifier"]["macro_f1"]), "≥ ۰٫۸۵", st(m["classifier"]["pass"])),
            ("recall تقاضای صاحب بار", num(m["classifier"]["recall_shipper"]), "≥ ۰٫۹۰", st(m["classifier"]["pass"])),
            ("نرخ تبدیل به قرارداد (۳۰ روز)", num(m["conversion"]["rate"]), "روند صعودی", st(None))]
    for gname, fa in (("messenger", "تأخیر کشف پیامرسان (میانه، دقیقه)"), ("tender", "تأخیر کشف مناقصه (میانه، دقیقه)")):
        v = lat.get(gname) or {}
        rows.append((fa, num(v.get("median_min"), 1), "< ۱۵" if gname == "messenger" else "< ۶۰", st(v.get("pass"))))
    for k, v in (m["extraction"] or {}).items():
        rows.append((f"F1 استخراج «{k}»", num(v), "≥ ۰٫۸۵", st(None if v is None else v >= 0.85)))
    tbl = "".join(f"<tr><td>{e(a)}</td><td><b>{b}</b></td><td>{e(c)}</td><td>{d}</td></tr>" for a, b, c, d in rows)
    days = "".join(f"<tr><td>{e(d['day'])}</td><td>{d['n']}</td><td>{d['labeled']}</td><td>{d['valid']}</td>"
                   f"<td>{num(d['precision'])}</td></tr>" for d in p20["days"][-14:])
    dr = "".join(f"<tr><td>{e(k)}</td><td>{num(v['psi'])}</td><td>{e(v['status'])}</td></tr>" for k, v in m["drift"]["features"].items())
    h = m["health"]
    mods = "".join(f"<tr><td>{e(x['version'])}</td><td>{e(x['kind'])}</td><td>{'✔' if x['active'] else ''}</td>"
                   f"<td class='muted'>{e(jdump(x['summary'])[:220])}</td></tr>" for x in m["models"][:12])
    return (f"<div class='card'><h3>شاخصهای بخش ۱۲</h3><table><tr><th>شاخص</th><th>مقدار</th><th>هدف</th><th>وضعیت</th></tr>{tbl}</table></div>"
            f"<div class='card' style='display:flex;gap:24px;flex-wrap:wrap'><div><h4>نمودار قابلیت اطمینان (n={cal['n']})</h4>"
            f"{_svg_reliability(cal['bins'])}</div><div style='flex:1;min-width:320px'><h4>Precision@20 روزانه</h4><table><tr><th>روز</th>"
            f"<th>فرصت</th><th>برچسبخورده</th><th>معتبر</th><th>دقت</th></tr>{days}</table></div></div>"
            f"<div class='card'><h4>رانش داده (PSI: پایدار &lt;۰٫۱، مراقبت &lt;۰٫۲، رانش ≥۰٫۲)</h4><table>{dr}</table></div>"
            f"<div class='card'><h4>سلامت</h4>خطای منبع: {e('، '.join(h['source_errors']) or 'ندارد')} · "
            f"سررسید گذشته: {e('، '.join(h['sources_overdue']) or 'ندارد')} · کانالها: {e(jdump(h['telegram']))} · "
            f"خطای هشدار ۲۴ساعت: {h['alert_errors_24h']} · شاهد پردازشنشده: {h['pending_evidence']} · "
            f"زنجیره ممیزی: {'سالم' if h.get('audit_chain_ok') else 'شکسته!'}</div>"
            f"<div class='card'><h4>نسخههای مدل</h4><table><tr><th>نسخه</th><th>نوع</th><th>فعال</th><th>خلاصه</th></tr>{mods}</table>"
            f"<p class='muted'>Prometheus: /metrics</p></div>")
