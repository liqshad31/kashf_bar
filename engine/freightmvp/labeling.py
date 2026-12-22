"""بخش ۱۶: برچسب‌گذاری و سنجش دقت با مجموعه طلایی ۵۰۰ سندی.

- نمونه‌گیری: حذف متن تکراری، طبقه‌بندی به تفکیک رده و دسته (≥۱۰ سند از هر طبقه) + ۲۰٪ سندهای نامطمئن
- صفحه برچسب‌گذاری HTML آفلاین با ذخیره خودکار؛ پیش‌فرض «کور» (پیشنهاد سامانه نمایش داده نمی‌شود)
- تقسیم ثابت ۸۰٪ اصلاح / ۲۰٪ آزمون نهایی با هش شناسه؛ روی آزمون نهایی فهرست خطا نوشته نمی‌شود
- معیار پذیرش: F1 فیلدهای کلیدی ≥۰٫۸۵، macro-F1 ≥۰٫۸۵، recall صاحب بار ≥۰٫۹۰، کاپای کوهن ≥۰٫۸
"""
import hashlib
import html
import json
import os
import random
from collections import Counter, defaultdict

from . import RULES_VERSION
from .classify import classify
from .dedup import hamming, simhash
from .extract import extract, check_fields
from .util import utcnow, iso, sha256_hex

KEY_FIELDS = ["origin", "destination", "commodity", "quantity_tons", "mode", "phone"]
CLASSES = ["DEMAND_SHIPPER", "DEMAND_BROKER", "SUPPLY_OR_OTHER"]


def split_of(doc_id: str) -> str:
    return "tune" if int(hashlib.sha1(doc_id.encode()).hexdigest(), 16) % 100 < 80 else "holdout"


def sample(store, n=500, seed=42, min_per_stratum=10, uncertain_frac=0.2):
    rnd = random.Random(seed)
    rows = store.q("SELECT evidence_id, text, published_at, tier, class, rule_conf, norm_text, source_id "
                   "FROM evidence WHERE status != 'new' ORDER BY evidence_id")
    uniq, hashes = [], []
    for r in rows:
        h = simhash(r["norm_text"] or "")
        if any(hamming(h, x) <= 3 for x in hashes):
            continue
        hashes.append(h)
        uniq.append(r)
    strata = defaultdict(list)
    for r in uniq:
        strata[(r["tier"], r["class"])].append(r)
    chosen = {}
    for k, lst in strata.items():
        for r in rnd.sample(lst, min(min_per_stratum, len(lst))):
            chosen[r["evidence_id"]] = r
    unsure = [r for r in uniq if (r["rule_conf"] or 0) < 0.7 and r["evidence_id"] not in chosen]
    for r in rnd.sample(unsure, min(len(unsure), int(n * uncertain_frac))):
        chosen[r["evidence_id"]] = r
    rest = [r for r in uniq if r["evidence_id"] not in chosen]
    for r in rnd.sample(rest, max(0, min(len(rest), n - len(chosen)))):
        chosen[r["evidence_id"]] = r
    docs = [{"doc_id": r["evidence_id"], "text": r["text"], "published_at": r["published_at"], "tier": r["tier"],
             "source_id": r["source_id"], "split": split_of(r["evidence_id"])} for r in list(chosen.values())[:n]]
    return docs


def labeling_html(docs, out_path, blind=True):
    sugg = {}
    if not blind:
        for d in docs:
            ex = extract(d["text"], d["published_at"])
            f, _ = check_fields(d["text"], ex["fields"], d["published_at"])
            sugg[d["doc_id"]] = _pred(f, classify(ex["norm"], f, d.get("tier"))["label"])
    data = json.dumps({"docs": docs, "suggest": sugg}, ensure_ascii=False)
    page = """<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>برچسب‌گذاری طلایی</title>
<style>body{font-family:Tahoma,Vazirmatn,sans-serif;margin:20px;background:#f6f7f9}.doc{background:#fff;padding:14px;margin:12px 0;border-radius:8px;box-shadow:0 1px 3px #0002}
pre{white-space:pre-wrap;background:#fafafa;padding:8px;border:1px solid #eee}label{display:inline-block;margin:4px 10px 4px 0}input{padding:3px}
.bar{position:sticky;top:0;background:#1f4e78;color:#fff;padding:10px;border-radius:6px}button{padding:6px 14px}</style></head><body>
<div class="bar">برچسب‌گذار: <input id="who" placeholder="نام"> <button onclick="dl()">دانلود JSON</button> <span id="cnt"></span>
<br><small>کدها: مکان = کد UN/LOCODE یا ISO کشور (مثل IRBND، TRMER، IR)؛ کالا = کلید فرهنگ‌نامه؛ روش = road/rail/sea/air/multimodal؛ تلفن = E.164</small></div>
<div id="list"></div><script>
const D=__DATA__;const KEY='gold_labels_v1';let S=JSON.parse(localStorage.getItem(KEY)||'{}');
const F=["origin","destination","commodity","quantity_tons","mode","phone"];const C=["DEMAND_SHIPPER","DEMAND_BROKER","SUPPLY_OR_OTHER"];
function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function save(){localStorage.setItem(KEY,JSON.stringify(S));document.getElementById('cnt').textContent=Object.keys(S).length+' / '+D.docs.length+' برچسب‌خورده';}
function set(id,k,v){S[id]=S[id]||{};S[id][k]=v;save()}
let h='';for(const d of D.docs){const s=S[d.doc_id]||D.suggest[d.doc_id]||{};
h+=`<div class="doc"><b>${d.doc_id}</b> · رده ${d.tier} · ${d.published_at||''}<pre>${esc(d.text)}</pre>`;
for(const c of C)h+=`<label><input type="radio" name="c_${d.doc_id}" ${s.class==c?'checked':''} onchange="set('${d.doc_id}','class','${c}')">${c}</label>`;h+='<br>';
for(const f of F)h+=`<label>${f}: <input value="${esc(s[f]==null?'':String(s[f]))}" onchange="set('${d.doc_id}','${f}',this.value)"></label>`;h+='</div>';}
document.getElementById('list').innerHTML=h;save();
function dl(){const out=D.docs.filter(d=>S[d.doc_id]).map(d=>({...d,labeler:document.getElementById('who').value,labels:S[d.doc_id]}));
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{type:'application/json'}));a.download='gold_'+(document.getElementById('who').value||'labels')+'.json';a.click();}
</script></body></html>""".replace("__DATA__", data.replace("</", "<\\/"))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    return out_path


def _pred(fields, cls):
    v = lambda k, s=None: (((fields.get(k) or {}).get("value") or {}).get(s) if s else (fields.get(k) or {}).get("value"))
    ph = (v("contact") or {}).get("phones", []) if v("contact") else []
    return {"class": cls, "origin": v("origin", "code"), "destination": v("destination", "code"),
            "commodity": v("commodity", "key"), "quantity_tons": v("quantity", "tons"), "mode": v("mode"),
            "phone": ph[0] if ph else None}


def _eq(field, p, g):
    if g in (None, "") and p in (None, ""):
        return None
    if field == "quantity_tons":
        try:
            return p is not None and g not in (None, "") and abs(float(p) - float(g)) <= 0.01 * max(1.0, float(g))
        except ValueError:
            return False
    if field == "phone":
        dp, dg = "".join(c for c in str(p or "") if c.isdigit()), "".join(c for c in str(g or "") if c.isdigit())
        return bool(dp) and bool(dg) and dp[-10:] == dg[-10:]
    return str(p or "").strip().upper() == str(g or "").strip().upper()


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def evaluate(gold, split="tune", n_boot=1000, seed=1, store=None):
    docs = [d for d in gold if (d.get("split") or split_of(d["doc_id"])) == split]
    per_doc, preds = [], []
    for d in docs:
        ex = extract(d["text"], d.get("published_at"))
        f, _ = check_fields(d["text"], ex["fields"], d.get("published_at"))
        p = _pred(f, classify(ex["norm"], f, d.get("tier"))["label"])
        preds.append(p)
        g = d.get("labels") or {}
        row = {}
        for fld in KEY_FIELDS:
            gv, pv = g.get(fld), p.get(fld)
            e = _eq(fld, pv, gv)
            gp, pp = gv not in (None, ""), pv not in (None, "")
            row[fld] = (int(bool(e) and gp), int(pp and not e), int(gp and not e))  # tp, fp, fn
        per_doc.append((row, p["class"], g.get("class"), d))
    rnd = random.Random(seed)
    res = {"split": split, "n": len(docs), "rules_version": RULES_VERSION, "fields": {}, "at": iso(utcnow())}
    for fld in KEY_FIELDS:
        tp = sum(r[0][fld][0] for r in per_doc); fp = sum(r[0][fld][1] for r in per_doc); fn = sum(r[0][fld][2] for r in per_doc)
        P, R, F1 = _prf(tp, fp, fn)
        boots = []
        for _ in range(n_boot if per_doc else 0):
            s = [per_doc[rnd.randrange(len(per_doc))] for _ in per_doc]
            boots.append(_prf(sum(x[0][fld][0] for x in s), sum(x[0][fld][1] for x in s), sum(x[0][fld][2] for x in s))[2])
        boots.sort()
        ci = (boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]) if boots else (0, 0)
        res["fields"][fld] = {"precision": round(P, 3), "recall": round(R, 3), "f1": round(F1, 3),
                              "ci95": [round(ci[0], 3), round(ci[1], 3)], "pass": F1 >= 0.85}
    cm = defaultdict(Counter)
    for _, pc, gc, _ in per_doc:
        if gc:
            cm[gc][pc] += 1
    f1s = []
    for c in CLASSES:
        tp = cm[c][c]; fp = sum(cm[g][c] for g in CLASSES if g != c); fn = sum(cm[c][p] for p in CLASSES if p != c)
        f1s.append(_prf(tp, fp, fn)[2])
    rec_ship = _prf(cm["DEMAND_SHIPPER"]["DEMAND_SHIPPER"], 0,
                    sum(cm["DEMAND_SHIPPER"][p] for p in CLASSES if p != "DEMAND_SHIPPER"))[1]
    res["classes"] = {"confusion": {g: dict(cm[g]) for g in CLASSES}, "macro_f1": round(sum(f1s) / 3, 3),
                      "recall_shipper": round(rec_ship, 3)}
    res["pass"] = all(v["pass"] for v in res["fields"].values()) and res["classes"]["macro_f1"] >= 0.85 \
        and rec_ship >= 0.90
    if split == "tune":   # فقط روی بخش اصلاح فهرست خطا نوشته می‌شود
        res["errors"] = [{"doc_id": d["doc_id"], "field": fld, "gold": (d.get("labels") or {}).get(fld),
                          "pred": preds[i].get(fld)} for i, (row, _, _, d) in enumerate(per_doc)
                         for fld in KEY_FIELDS if row[fld][1] or row[fld][2]][:300]
    elif store is not None:
        cnt = int(store.get_meta("holdout_evals", "0")) + 1
        store.set_meta("holdout_evals", str(cnt))
        res["holdout_evaluations_so_far"] = cnt
        store.audit("system", "holdout_eval", {"rules_version": RULES_VERSION, "pass": res["pass"]})
    return res


def cohen_kappa(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if not pairs:
        return None
    n = len(pairs)
    po = sum(1 for x, y in pairs if x == y) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else round((po - pe) / (1 - pe), 4)


def agreement(gold_a, gold_b):
    A = {d["doc_id"]: d.get("labels", {}) for d in gold_a}
    B = {d["doc_id"]: d.get("labels", {}) for d in gold_b}
    common = sorted(set(A) & set(B))
    k = cohen_kappa([A[i].get("class") for i in common], [B[i].get("class") for i in common])
    fields = {f: round(sum(1 for i in common if _eq(f, A[i].get(f), B[i].get(f)) is not False) / max(1, len(common)), 3)
              for f in KEY_FIELDS}
    verdict = "پذیرفته" if (k or 0) >= 0.8 else ("مرزی؛ راهنما بازبینی شود" if (k or 0) >= 0.6 else
                                               "مردود؛ راهنمای برچسب‌گذاری مبهم است")
    return {"n_common": len(common), "kappa_class": k, "field_agreement": fields, "verdict": verdict}
