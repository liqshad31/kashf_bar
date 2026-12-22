"""بخش ۹-۲ (یادگیری و کالیبرهکردن وزنها)، ۹-۳ (تنظیم نیمهعمر) و ۱۰-۴ (چرخه بهروزرسانی و ثبت نسخه مدلها).

- داده آموزشی: برچسب نهایی هر فرصت + «عکس فوری» ویژگیها در لحظه اولین برچسب. اعتبار منبع که پس از همان
  برچسب بهروز میشود در ویژگی دیده نمیشود (جلوگیری از نشت اطلاعات).
- تقسیم زمانی، نه تصادفی: ۶۰٪ آموزش، ۲۰٪ کالیبراسیون، ۲۰٪ آزمون.
- رگرسیون لجستیک با تنظیم L2؛ جریمه حول وزنهای فعلی است تا با داده کم از نقطه شروع دستی دور نشود.
- کالیبراسیون Isotonic (یا Platt وقتی داده کالیبراسیون کمتر از ۲۰۰ است)؛ Brier، ECE، log-loss و AUC.
- استقرار فقط اگر روی آزمون زمانی از نسخه فعلی بدتر نباشد. هر نسخه با شماره در model_versions ثبت میشود
  و قابل بازگشت است.
"""
import bisect
import math
import random
from collections import defaultdict

from .util import utcnow, iso, parse_iso, jdump, jload

FEATURES = ["logit_R", "V", "lnN", "C", "Cons", "risk"]
POSITIVE = {"VALID_CURRENT", "VALID_EXPIRED", "WON", "BROKER"}   # بار واقعی
NEGATIVE = {"FAKE"}


# ---------------------------------------------------------------- ریاضیات پایه
def _sig(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)
    return ez / (1.0 + ez)


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def solve(A, b):
    """حذف گاوسی با محورگیری جزئی."""
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-12:
            raise ValueError("ماتریس منفرد است")
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c] / M[c][c]
                for k in range(c, n + 1):
                    M[r][k] -= f * M[c][k]
    return [M[i][n] / M[i][i] for i in range(n)]


def weights_to_coef(w):
    """ضرایب مدل: [عرض, logit_R, V, lnN, C, Cons, risk]؛ در فرمول سند جمله خطر با علامت منفی (−w6) میآید."""
    return [w["w0"], w["w1"], w["w2"], w["w3"], w["w4"], w["w5"], -w["w6"]]


def coef_to_weights(c):
    return {"w0": c[0], "w1": c[1], "w2": c[2], "w3": c[3], "w4": c[4], "w5": c[5], "w6": -c[6]}


def predict(coef, x):
    return _sig(coef[0] + sum(a * b for a, b in zip(coef[1:], x)))


def fit_logistic(X, y, l2=1.0, prior=None, iters=100, tol=1e-9):
    """نیوتن-رافسون (IRLS) با جریمه L2 حول prior؛ عرض از مبدأ جریمه نمیشود."""
    d = len(X[0]) + 1
    prior = list(prior) if prior else [0.0] * d
    b = list(prior)
    for _ in range(iters):
        g = [0.0] * d
        H = [[0.0] * d for _ in range(d)]
        for xi, yi in zip(X, y):
            xa = [1.0] + list(xi)
            p = _sig(sum(bj * xj for bj, xj in zip(b, xa)))
            r, wt = p - yi, p * (1 - p)
            for j in range(d):
                g[j] += r * xa[j]
                wxj = wt * xa[j]
                Hj = H[j]
                for k in range(j, d):
                    Hj[k] += wxj * xa[k]
        for j in range(d):
            for k in range(j):
                H[j][k] = H[k][j]
        for j in range(1, d):
            g[j] += l2 * (b[j] - prior[j])
            H[j][j] += l2
        H[0][0] += 1e-6
        step = solve(H, g)
        b = [bj - sj for bj, sj in zip(b, step)]
        if max(abs(s) for s in step) < tol:
            break
    return b


# ---------------------------------------------------------------- کالیبراسیون
def fit_platt(p, y):
    c = fit_logistic([[_logit(v)] for v in p], y, l2=1e-3, prior=[0.0, 1.0])
    return {"type": "platt", "a": round(c[1], 5), "b": round(c[0], 5)}


def fit_isotonic(p, y):
    """الگوریتم PAV؛ خروجی نقاط (x, y) یکنوا برای درونیابی خطی."""
    blocks = []                      # [مجموع y، تعداد، کمینه x، بیشینه x]
    for x, t in sorted(zip(p, y)):
        blocks.append([float(t), 1, x, x])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            s, n, lo, hi = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += n
            blocks[-1][3] = hi
    return {"type": "isotonic", "x": [round((b[2] + b[3]) / 2, 6) for b in blocks],
            "y": [round(b[0] / b[1], 6) for b in blocks]}


def calibrate(p, cal):
    if p is None or not cal:
        return p
    if cal.get("type") == "platt":
        q = _sig(cal["a"] * _logit(p) + cal["b"])
    else:
        xs, ys = cal["x"], cal["y"]
        if p <= xs[0]:
            q = ys[0]
        elif p >= xs[-1]:
            q = ys[-1]
        else:
            i = bisect.bisect_right(xs, p)
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            q = y0 if x1 == x0 else y0 + (y1 - y0) * (p - x0) / (x1 - x0)
    return min(0.999, max(0.001, q))


# ---------------------------------------------------------------- سنجهها
def brier(p, y):
    return sum((a - b) ** 2 for a, b in zip(p, y)) / len(p) if p else None


def log_loss(p, y):
    if not p:
        return None
    return -sum(t * math.log(max(a, 1e-9)) + (1 - t) * math.log(max(1 - a, 1e-9)) for a, t in zip(p, y)) / len(p)


def auc(p, y):
    pos, neg = sum(1 for t in y if t), sum(1 for t in y if not t)
    if not pos or not neg:
        return None
    order = sorted(range(len(p)), key=lambda i: p[i])
    ranks = [0.0] * len(p)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and p[order[j + 1]] == p[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    rp = sum(r for r, t in zip(ranks, y) if t)
    return (rp - pos * (pos + 1) / 2) / (pos * neg)


def ece(p, y, bins=10):
    B = [[0, 0.0, 0.0] for _ in range(bins)]
    for a, t in zip(p, y):
        b = B[min(bins - 1, int(a * bins))]
        b[0] += 1; b[1] += a; b[2] += t
    n, e, out = len(p), 0.0, []
    for i, (c, sp, sy) in enumerate(B):
        if c:
            e += c / n * abs(sp / c - sy / c)
            out.append({"lo": i / bins, "hi": (i + 1) / bins, "n": c, "mean_p": round(sp / c, 4),
                        "frac_pos": round(sy / c, 4)})
    return (round(e, 4) if n else None), out


def evaluate_probs(p, y):
    e, bins = ece(p, y)
    r = lambda v, k=5: None if v is None else round(v, k)
    return {"n": len(p), "brier": r(brier(p, y)), "log_loss": r(log_loss(p, y)), "auc": r(auc(p, y), 4), "ece": e,
            "pos_rate": r(sum(y) / len(y), 3) if y else None, "bins": bins}


# ---------------------------------------------------------------- ثبت نسخه مدلها
def register(store, kind, version, params, metrics, activate=False, notes=""):
    store.upsert("model_versions", {"version": version, "kind": kind, "params_json": jdump(params),
                                    "metrics_json": jdump(metrics), "created_at": iso(utcnow()), "active": 0,
                                    "notes": notes}, "version")
    if activate:
        activate_version(store, version)
    return version


def activate_version(store, version, actor="system"):
    r = store.one("SELECT kind FROM model_versions WHERE version=?", (version,))
    if not r:
        raise KeyError(f"نسخه {version} پیدا نشد")
    store.x("UPDATE model_versions SET active=0 WHERE kind=?", (r["kind"],))
    store.x("UPDATE model_versions SET active=1 WHERE version=?", (version,))
    store.audit(actor, "model_activate", {"version": version, "kind": r["kind"]})


def deactivate(store, kind, actor="system"):
    """بازگشت به وزنهای دستی config.yaml (یا دستهبند فقط قاعدهمحور)."""
    store.x("UPDATE model_versions SET active=0 WHERE kind=?", (kind,))
    store.audit(actor, "model_deactivate", {"kind": kind})


def active_model(store, kind="weights"):
    r = store.one("SELECT * FROM model_versions WHERE kind=? AND active=1", (kind,))
    return {"version": r["version"], "params": jload(r["params_json"], {}) or {}} if r else None


def list_models(store):
    out = []
    for r in store.q("SELECT version, kind, active, created_at, metrics_json FROM model_versions ORDER BY created_at DESC"):
        m = jload(r["metrics_json"], {}) or {}
        out.append({"version": r["version"], "kind": r["kind"], "active": bool(r["active"]), "created_at": r["created_at"],
                    "summary": {k: v for k, v in (m.get("new") or m).items() if k not in ("bins", "confusion")}})
    return out


# ---------------------------------------------------------------- یادگیری وزنها
def training_set(store):
    first, last = {}, {}
    for r in store.q("SELECT * FROM feedback ORDER BY id"):
        if r.get("features_json"):
            first.setdefault(r["opp_id"], r)
        if r["label"] != "UNREACHABLE":
            last[r["opp_id"]] = r
    data = []
    for oid, lr in last.items():
        if oid not in first or lr["label"] not in POSITIVE | NEGATIVE:
            continue
        f = jload(first[oid]["features_json"], {}) or {}
        if not all(k in f for k in FEATURES):
            continue
        data.append({"opp_id": oid, "x": [float(f[k]) for k in FEATURES], "y": int(lr["label"] in POSITIVE),
                     "t": first[oid]["created_at"]})
    data.sort(key=lambda d: (d["t"] or "", d["opp_id"]))
    return data


def learn_weights(store, cfg, force=False, deploy=True, now=None, actor="system"):
    L = cfg.get("learning", {})
    now = parse_iso(now) or utcnow()
    data = training_set(store)
    n, need = len(data), L.get("min_samples", 300)
    if n < need and not force:
        return {"status": "insufficient", "n": n, "required": need,
                "message": f"برای یادگیری وزنها دستکم {need} فرصت با نتیجه واقعی لازم است؛ اکنون {n} مورد ثبت شده است."}
    if len({d["y"] for d in data}) < 2:
        return {"status": "single_class", "n": n, "message": "همه برچسبها از یک کلاساند؛ یادگیری ممکن نیست."}
    a, b = int(0.6 * n), int(0.8 * n)
    tr, ca, te = data[:a], data[a:b], data[b:]
    cur = active_model(store, "weights")
    cur_p = (cur or {}).get("params") or {}
    cur_w, cur_cal = cur_p.get("weights") or cfg["weights"], cur_p.get("calibrator")
    prior = weights_to_coef(cur_w)
    coef = fit_logistic([d["x"] for d in tr], [d["y"] for d in tr], l2=L.get("l2", 1.0), prior=prior)
    cal, yc = None, [d["y"] for d in ca]
    if len(ca) >= 10 and len(set(yc)) == 2:
        pc = [predict(coef, d["x"]) for d in ca]
        cal = fit_isotonic(pc, yc) if len(ca) >= L.get("isotonic_min", 200) else fit_platt(pc, yc)
    yt = [d["y"] for d in te]
    m_new = evaluate_probs([calibrate(predict(coef, d["x"]), cal) for d in te], yt)
    m_old = evaluate_probs([calibrate(predict(prior, d["x"]), cur_cal) for d in te], yt)
    enough = len(te) >= L.get("min_test", 30) or force
    better = m_new["brier"] is not None and m_old["brier"] is not None and m_new["brier"] <= m_old["brier"]
    version = "lr-" + now.strftime("%Y%m%d-%H%M%S")
    weights = {k: round(v, 4) for k, v in coef_to_weights(coef).items()}
    params = {"weights": weights, "calibrator": cal, "features": FEATURES, "split": "time 60/20/20",
              "n_train": len(tr), "n_calib": len(ca), "n_test": len(te), "trained_through": tr[-1]["t"] if tr else None,
              "l2": L.get("l2", 1.0), "prior_version": (cur or {}).get("version", "manual")}
    activate = bool(deploy and better and enough)
    register(store, "weights", version, params, {"new": m_new, "old": m_old}, activate)
    store.audit(actor, "learn_weights", {"version": version, "activated": activate, "brier_new": m_new["brier"],
                                         "brier_old": m_old["brier"], "n": n})
    reason = ("مستقر شد" if activate else
              ("بخش آزمون کوچکتر از حد لازم است" if not enough else
               ("روی آزمون زمانی بهتر از نسخه فعلی نبود" if not better else "استقرار خواسته نشد")))
    return {"status": "registered", "version": version, "activated": activate, "reason": reason, "n": n,
            "weights": weights, "calibrator": (cal or {}).get("type"), "test_new": m_new, "test_old": m_old}


# ---------------------------------------------------------------- نیمهعمر از برچسبهای VALID_CURRENT / VALID_EXPIRED
def exp_half_life(alive, dead):
    """برآورد درستنمایی بیشینه نرخ انقضای نمایی با دادههای سانسورشده:
    فرصت «جاری» در سن a ⇒ T > a ؛ «منقضی» در سن b ⇒ T ≤ b.
    L(λ) = −λΣa + Σ ln(1 − e^(−λb)) ؛ مشتق یکنوا ⇒ دوبخشی."""
    SA = sum(alive)
    dead = [max(1e-3, b) for b in dead]
    if not dead or SA <= 0:
        return None

    def d(lam):
        return -SA + sum(b * math.exp(-lam * b) / (1 - math.exp(-lam * b)) for b in dead)
    lo, hi = 1e-5, 50.0
    if d(hi) > 0:
        lam = hi
    elif d(lo) < 0:
        lam = lo
    else:
        for _ in range(100):
            mid = (lo + hi) / 2
            if d(mid) > 0:
                lo = mid
            else:
                hi = mid
        lam = (lo + hi) / 2
    return math.log(2) / lam


def tune_half_life(store, cfg, apply=False, min_n=20, min_dead=5, n_boot=200, seed=11):
    first = {}
    for r in store.q("SELECT * FROM feedback WHERE age_days IS NOT NULL ORDER BY id"):
        if r["label"] in ("VALID_CURRENT", "VALID_EXPIRED", "WON"):
            first.setdefault(r["opp_id"], r)
    groups = defaultdict(lambda: ([], []))
    for r in first.values():
        mode = r.get("mode") or "unknown"
        if mode == "tender":          # مناقصه با مهلت مدیریت میشود، نه نیمهعمر
            continue
        groups[mode][1 if r["label"] == "VALID_EXPIRED" else 0].append(max(0.01, float(r["age_days"])))
    rnd, out, patch = random.Random(seed), {}, {}
    for mode, (alive, dead) in sorted(groups.items()):
        cur = cfg["half_life_days"].get(mode)
        row = {"alive": len(alive), "expired": len(dead), "current_days": cur}
        if len(alive) + len(dead) < min_n or len(dead) < min_dead or not alive:
            row["status"] = "insufficient"
            out[mode] = row
            continue
        est = exp_half_life(alive, dead)
        obs = [(a, 0) for a in alive] + [(b, 1) for b in dead]
        boots = []
        for _ in range(n_boot):
            s = [obs[rnd.randrange(len(obs))] for _ in obs]
            h = exp_half_life([a for a, t in s if not t], [a for a, t in s if t])
            if h:
                boots.append(h)
        boots.sort()
        row.update(status="ok", estimate_days=round(est, 2),
                   ci95=[round(boots[int(0.025 * len(boots))], 2), round(boots[int(0.975 * len(boots)) - 1], 2)] if boots else None)
        out[mode] = row
        patch[mode] = round(est, 2)
    if apply and patch:
        from .config import save_settings
        save_settings(cfg, {"half_life_days": patch})
        store.audit("system", "tune_half_life", {"applied": patch})
    return {"modes": out, "applied": patch if apply else {}}
