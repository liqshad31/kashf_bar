"""بخش ۶-۱ و ۱۰-۴: مدل متنی دستهبند (Naive Bayes چندجملهای دودویی روی n-gram نویسهای ۲ تا ۴ + واژه و دوواژه).

جایگزین سبک و بدون وابستگی برای ParsBERT تا زمانی که سرور GPU و داده کافی فراهم شود؛ همان رابط proba() را دارد
و میتوان بعداً مدل ParsBERT/LightGBM را با همین رابط جایگزین کرد.
- فقط روی بخش «اصلاح» (tune) مجموعه طلایی آموزش میبیند؛ بخش آزمون نهایی دستنخورده میماند.
- انتخاب: تقسیم زمانی ۸۰/۲۰ داخل بخش اصلاح؛ فقط وقتی فعال میشود که دستهبندی ترکیبی (قواعد + مدل)
  macro-F1 بالاتری از قواعد تنها داشته باشد.
- ترکیب: مدل فقط وقتی تصمیم قواعد را عوض میکند که اطمینان قواعد < gate (۰٫۷) و احتمال مدل ≥ min_p (۰٫۶) باشد.
"""
import math
import re
from collections import Counter, defaultdict

from .normalize import norm_text
from .util import utcnow, parse_iso

CLASSES = ["DEMAND_SHIPPER", "DEMAND_BROKER", "SUPPLY_OR_OTHER"]


def grams(text):
    t = re.sub(r"\d+", "0", norm_text(text or ""))
    toks = [w for w in re.split(r"[\s\u200c،,.:;!؟?()«»\"'\-/]+", t) if w]
    out = set()
    for w in toks:
        p = f" {w} "
        for n in (2, 3, 4):
            for i in range(len(p) - n + 1):
                out.add("c:" + p[i:i + n])
        out.add("w:" + w)
    for a, b in zip(toks, toks[1:]):
        out.add("b:" + a + " " + b)
    return out


class TextNB:
    def __init__(self, version="nb", params=None, gate=0.7, min_p=0.6):
        p = params or {}
        self.version, self.gate, self.min_p = version, gate, min_p
        self.classes = p.get("classes", CLASSES)
        self.logprior = p.get("logprior", {})
        self.loglik = p.get("loglik", {})
        self.unk = p.get("unk", {})
        self.vocab = set()
        for c in self.classes:
            self.vocab.update(self.loglik.get(c, {}))

    @classmethod
    def fit(cls, texts, labels, alpha=0.5, max_features=30000, version="nb"):
        feats = [grams(t) for t in texts]
        df = Counter()
        for f in feats:
            df.update(f)
        vocab = {g for g, n in df.most_common(max_features) if n >= 2} or set(df)
        per, cc = defaultdict(Counter), Counter(labels)
        for f, y in zip(feats, labels):
            per[y].update(g for g in f if g in vocab)
        N, K, V = len(labels), len(CLASSES), len(vocab)
        params = {"classes": CLASSES, "logprior": {}, "loglik": {}, "unk": {}}
        for c in CLASSES:
            tot = sum(per[c].values())
            den = tot + alpha * V
            params["logprior"][c] = math.log((cc[c] + 1) / (N + K))
            params["loglik"][c] = {g: round(math.log((n + alpha) / den), 4) for g, n in per[c].items()}
            params["unk"][c] = math.log(alpha / den)
        return cls(version, params)

    def params(self):
        return {"classes": self.classes, "logprior": self.logprior, "loglik": self.loglik, "unk": self.unk}

    def proba(self, text):
        g = [x for x in grams(text) if x in self.vocab]
        s = {}
        for c in self.classes:
            ll, u = self.loglik.get(c, {}), self.unk[c]
            s[c] = self.logprior[c] + sum(ll.get(k, u) for k in g)
        m = max(s.values())
        ex = {c: math.exp(v - m) for c, v in s.items()}
        z = sum(ex.values())
        return {c: v / z for c, v in ex.items()}


def macro_f1(gold, pred):
    f1s = []
    for c in CLASSES:
        tp = sum(1 for g, p in zip(gold, pred) if g == c and p == c)
        fp = sum(1 for g, p in zip(gold, pred) if g != c and p == c)
        fn = sum(1 for g, p in zip(gold, pred) if g == c and p != c)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * pr * rc / (pr + rc) if pr + rc else 0.0)
    return round(sum(f1s) / len(f1s), 4)


def _predict_rules(doc, model=None):
    from .classify import classify
    from .extract import extract, check_fields
    ex = extract(doc["text"] or "", doc.get("published_at"))
    f, _ = check_fields(doc["text"] or "", ex["fields"], doc.get("published_at"))
    return classify(ex["norm"], f, doc.get("tier"), None, None, text_model=model)["label"]


def train_classifier(store, cfg, gold, activate=True, force=False, now=None, actor="system"):
    from .labeling import split_of
    from .learn import register
    now = parse_iso(now) or utcnow()
    docs = [d for d in gold if (d.get("labels") or {}).get("class") in CLASSES
            and (d.get("split") or split_of(d["doc_id"])) == "tune" and d.get("text")]
    need = cfg.get("learning", {}).get("min_classifier_docs", 100)
    if len(docs) < need and not force:
        return {"status": "insufficient", "n": len(docs), "required": need,
                "message": f"دستکم {need} سند برچسبخورده از بخش اصلاح لازم است."}
    docs.sort(key=lambda d: (d.get("published_at") or "", d["doc_id"]))
    cut = max(1, int(0.8 * len(docs)))
    tr, va = docs[:cut], docs[cut:]
    version = "nb-" + now.strftime("%Y%m%d-%H%M%S")
    m = TextNB.fit([d["text"] for d in tr], [d["labels"]["class"] for d in tr], version=version)
    gold_va = [d["labels"]["class"] for d in va]
    f_rules = macro_f1(gold_va, [_predict_rules(d) for d in va]) if va else None
    f_hyb = macro_f1(gold_va, [_predict_rules(d, m) for d in va]) if va else None
    f_model = macro_f1(gold_va, [max(m.proba(d["text"]).items(), key=lambda kv: kv[1])[0] for d in va]) if va else None
    better = f_rules is not None and f_hyb > f_rules
    final = TextNB.fit([d["text"] for d in docs], [d["labels"]["class"] for d in docs], version=version) if better else m
    metrics = {"n_tune_docs": len(docs), "n_val": len(va), "macro_f1_rules": f_rules, "macro_f1_hybrid": f_hyb,
               "macro_f1_model_only": f_model, "acceptance_macro_f1": 0.85}
    act = bool(activate and better)
    register(store, "classifier", version, final.params(), metrics, act,
             notes="Naive Bayes n-gram; آموزش روی بخش اصلاح")
    store.audit(actor, "train_classifier", {"version": version, "activated": act, **metrics})
    return {"status": "registered", "version": version, "activated": act, **metrics,
            "reason": "مستقر شد" if act else "ترکیب قواعد و مدل بهتر از قواعد تنها نبود؛ نسخه فقط ثبت شد"}


def load_active(store, gate=0.7, min_p=0.6):
    from .learn import active_model
    m = active_model(store, "classifier")
    return TextNB(m["version"], m["params"], gate, min_p) if m else None
