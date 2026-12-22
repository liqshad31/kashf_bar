"""بخش ۱۵-۶: فرمان‌های خط فرمان  —  python -m freightmvp <command> ..."""
import argparse
import json
from datetime import timedelta
import os
import sys
import time

from .config import load_config
from .store import Store
from .util import utcnow, iso


def _sanctions(cfg):
    sc = cfg["sanctions"]
    if not (sc.get("ofac_csv") or sc.get("un_xml")):
        return None
    from .sanctions import SanctionsList
    sl = SanctionsList()
    if sc.get("ofac_csv") and os.path.exists(sc["ofac_csv"]):
        sl.load_ofac_sdn_csv(sc["ofac_csv"], sc.get("ofac_alt_csv") or None)
    if sc.get("un_xml") and os.path.exists(sc["un_xml"]):
        sl.load_un_xml(sc["un_xml"])
    return sl


def _llm(cfg):
    if not cfg["llm"].get("enabled"):
        return None
    from .llm import LLMExtractor
    return LLMExtractor.from_cfg(cfg)


def _out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def build_parser():
    p = argparse.ArgumentParser(prog="freightmvp", description="سامانه کشف بار هوشمند")
    p.add_argument("--config", default=None)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("init", help="ساخت پایگاه داده و ثبت منابع نمونه")
    a = sp.add_parser("import", help="ورود داده")
    a.add_argument("kind", choices=["csv", "json", "doc", "orgs", "sources", "telegram-export"])
    a.add_argument("path")
    a.add_argument("--source", default="manual")
    a.add_argument("--tier", default="C")
    a.add_argument("--published-at", default=None)
    a.add_argument("--channel", default=None)
    c = sp.add_parser("collect", help="یک دور جمع‌آوری منابع سررسیده ثبت منابع")
    c.add_argument("--limit", type=int, default=None)
    sp.add_parser("process", help="پردازش، حذف تکرار، اعتبارسنجی و امتیازدهی")
    sp.add_parser("rescore", help="امتیازدهی دوباره همه فرصت‌ها")
    r = sp.add_parser("report", help="داشبورد HTML")
    r.add_argument("--out", default="data/report.html")
    for name in ("review", "app"):
        x = sp.add_parser(name, help="برنامه وب محلی (صف بررسی، کانال‌ها، هشدارها)")
        x.add_argument("--port", type=int, default=8765)
        x.add_argument("--host", default="127.0.0.1", help="0.0.0.0 فقط با web.auth=true و پشت پراکسی TLS")
    lb = sp.add_parser("label", help="ثبت برچسب نتیجه تماس")
    lb.add_argument("opp_id")
    lb.add_argument("label")
    lb.add_argument("--reviewer", required=True)
    lb.add_argument("--notes", default="")
    sp.add_parser("audit-verify", help="بررسی زنجیره لاگ ممیزی و هش نسخه‌های خام")
    sp.add_parser("decay", help="ضریب فراموشی ماهانه ۰٫۹۸")
    ci = sp.add_parser("codal-inspect")
    ci.add_argument("path")
    cm = sp.add_parser("import-codal-monthly")
    cm.add_argument("path")
    sp.add_parser("codal-monthly", help="ساخت دوباره رویدادهای ماهانه کدال")
    ls = sp.add_parser("label-sample")
    ls.add_argument("--n", type=int, default=500)
    ls.add_argument("--out", default="data/labeling.html")
    ls.add_argument("--show-suggestions", action="store_true")
    le = sp.add_parser("label-eval")
    le.add_argument("gold")
    le.add_argument("--split", choices=["tune", "holdout"], default="tune")
    la = sp.add_parser("label-agree")
    la.add_argument("gold_a")
    la.add_argument("gold_b")
    lsp = sp.add_parser("label-split")
    lsp.add_argument("gold")
    ish = sp.add_parser("import-shipments")
    ish.add_argument("path")
    lt = sp.add_parser("leadtime")
    lt.add_argument("--horizon", type=int, default=90)
    lt2 = sp.add_parser("llm-try")
    lt2.add_argument("text")
    sa = sp.add_parser("source-audit", help="ممیزی دسترسی منابع از این نقطه (داخل یا بیرون ایران)")
    sa.add_argument("--vantage", default="inside")
    sa.add_argument("--out", default=None)
    sc = sp.add_parser("source-compare")
    sc.add_argument("inside")
    sc.add_argument("outside")
    ta = sp.add_parser("tg-add")
    ta.add_argument("refs", nargs="+")
    ti = sp.add_parser("tg-import-list")
    ti.add_argument("path")
    tc = sp.add_parser("tg-collect")
    tc.add_argument("--mode", choices=["update", "full"], default="update")
    tc.add_argument("--channel", default=None)
    tc.add_argument("--max-pages", type=int, default=None)
    sp.add_parser("tg-login", help="ورود یک‌باره به API تلگرام (Telethon)")
    te = sp.add_parser("tg-export")
    te.add_argument("--out", default=None)
    sp.add_parser("alerts-run")
    sp.add_parser("alerts-test")
    sch = sp.add_parser("run", help="اجرای پیوسته: جمع‌آوری منابع + تلگرام + پردازش + هشدار")
    sch.add_argument("--every-min", type=int, default=5)
    lw = sp.add_parser("learn-weights", help="یادگیری وزنها و کالیبراسیون از بازخورد (فاز ۳)")
    lw.add_argument("--force", action="store_true", help="اجرا با داده کمتر از حداقل (فقط آزمایش)")
    lw.add_argument("--no-deploy", action="store_true")
    tcl = sp.add_parser("train-classifier", help="آموزش مدل متنی دستهبند روی بخش اصلاح مجموعه طلایی")
    tcl.add_argument("gold", nargs="+")
    tcl.add_argument("--no-activate", action="store_true")
    tcl.add_argument("--force", action="store_true")
    sp.add_parser("models", help="فهرست نسخههای مدل")
    ma = sp.add_parser("model-activate")
    ma.add_argument("version")
    md = sp.add_parser("model-deactivate", help="بازگشت به وزن دستی / قواعد تنها")
    md.add_argument("kind", choices=["weights", "classifier"])
    me = sp.add_parser("metrics", help="شاخصهای بخش ۱۲")
    me.add_argument("--out", default=None, help="مسیر HTML")
    me.add_argument("--prometheus", action="store_true")
    cv = sp.add_parser("coverage", help="پوشش مناقصههای حمل ستاد از روی فهرست دستی")
    cv.add_argument("path")
    th = sp.add_parser("tune-halflife", help="برآورد نیمهعمر هر روش حمل از برچسبها")
    th.add_argument("--apply", action="store_true")
    sp.add_parser("drift", help="پایش رانش داده (PSI)")
    oc = sp.add_parser("official-collect", help="جمعآوری از APIهای کدال، بورس کالا، ستاد و ...")
    oc.add_argument("--source", default=None)
    oc.add_argument("--force", action="store_true")
    pr = sp.add_parser("source-probe", help="آزمون ساختار پاسخ واقعی یک منبع رسمی (از سرور داخل ایران)")
    pr.add_argument("source")
    pr.add_argument("--vantage", default="inside")
    cp = sp.add_parser("source-capture", help="ثبت درخواست ضبطشده مرورگر (Copy as cURL) برای ستاد یا هر سامانه مناقصه")
    cp.add_argument("source")
    cp.add_argument("--curl-file", required=True)
    cp.add_argument("--list-path", default=None, help="مسیر فهرست در JSON، مثل result.items")
    cp.add_argument("--field", action="append", default=[], help="نگاشت فیلد: title=needTitle")
    cp.add_argument("--page-param", default=None)
    cp.add_argument("--page-in", choices=["query", "body"], default="query")
    cp.add_argument("--page-start", type=int, default=1)
    cp.add_argument("--max-pages", type=int, default=3)
    cp.add_argument("--url-template", default=None, help="مثل https://setadiran.ir/.../{id}")
    cp.add_argument("--tier", default="A")
    cp.add_argument("--all-tenders", action="store_true", help="همه فراخوانها، نه فقط حملونقل")
    cp.add_argument("--no-cookies", action="store_true")
    # ---------------- v2.6
    k = sp.add_parser("import-kashf", help="مهاجرت از MVP قبلی: کانال‌ها، پست‌های واقعی (بدون پست ساختگی)، فرهنگ‌نامه، منابع، دانشنامه کالا")
    k.add_argument("--repo", help="پوشه مخزن kashf (کد)")
    k.add_argument("--doc", help="پوشه مخزن kashf_doc (اسناد و Excelها)")
    k.add_argument("--data-dir", default="data")
    k.add_argument("--no-posts", action="store_true")
    k.add_argument("--no-pipeline", action="store_true", help="پست‌ها فقط ذخیره شوند، وارد موتور امتیاز نشوند")
    k.add_argument("--process", action="store_true", help="پس از ورود، پردازش و امتیازدهی")
    ln = sp.add_parser("lanes", help="کریدورهای تقاضا (حجم هفتگی + تشخیص تغییر CUSUM)")
    ln.add_argument("--weeks", type=int, default=12)
    ln.add_argument("--domestic", action="store_true")
    sp.add_parser("channel-yield", help="بازدهی واقعی کانال‌ها و اولویت جمع‌آوری").add_argument("--days", type=int, default=30)
    lt = sp.add_parser("lb-try", help="آزمون تجزیه‌گر اعلام بار روی یک متن")
    lt.add_argument("text")
    ua = sp.add_parser("user-add", help="افزودن/تغییر کاربر وب (رمز از ورودی امن یا FREIGHTMVP_PASSWORD)")
    ua.add_argument("--username", required=True)
    ua.add_argument("--role", default="reviewer", choices=["viewer", "reviewer", "admin"])
    sp.add_parser("user-list", help="فهرست کاربران وب")
    # ---------------- v2.6.1 عملیات فروش
    ct = sp.add_parser("contacts", help="پروفایل شماره‌ها: نقش، مسیرهای تکرارشونده، آگهی بعدی مورد انتظار")
    ct.add_argument("--days", type=int, default=180)
    ct.add_argument("--upcoming", type=int, default=0, help="فقط آگهی مورد انتظار در N روز آینده")
    ct.add_argument("--key", help="یک شماره (E.164)")
    cb = sp.add_parser("contact-block", help="مسدود کردن/آزاد کردن شماره (پرچم خطر برای همه آگهی‌های آن)")
    cb.add_argument("key")
    cb.add_argument("--reason", default="")
    cb.add_argument("--unblock", action="store_true")
    wl = sp.add_parser("worklist", help="صف کار مرتب بر اساس فوریت")
    wl.add_argument("--user")
    wl.add_argument("--limit", type=int, default=30)
    asg = sp.add_parser("assign", help="واگذاری فرصت به کارشناس")
    asg.add_argument("opp_id")
    asg.add_argument("assignee")
    sa = sp.add_parser("sub-add", help="اشتراک برگه روزانه لید برای یک کارشناس")
    sa.add_argument("--owner", required=True)
    sa.add_argument("--name", required=True)
    sa.add_argument("--filters", default="{}", help='JSON، مثلاً {"dest_countries":["TR"],"reefer":true}')
    sa.add_argument("--target", default="none", choices=["none", "telegram", "bale"])
    sa.add_argument("--chat-id")
    sp.add_parser("sub-list", help="فهرست اشتراک‌ها")
    dgp = sp.add_parser("digest", help="ساخت برگه لید همه اشتراک‌های سررسیدشده (--force: همه، همین حالا)")
    dgp.add_argument("--force", action="store_true")
    # ---------------- v2.6.2 OCR و بات
    orn = sp.add_parser("ocr-run", help="OCR پستهای تصویری در صف (بایگانی تصویر، خواندن، شاهد فرزند یا صف انسانی)")
    orn.add_argument("--limit", type=int, default=100)
    orn.add_argument("--engine", choices=["none", "tesseract", "vision"])
    sp.add_parser("ocr-queue", help="کارتهای تصویری منتظر رونویسی")
    oev = sp.add_parser("ocr-eval", help="سنجش دقت OCR: با --gold و --images روی رونویسی مرجع، یا بدون آن روی تصحیحهای انسانی")
    oev.add_argument("--gold", help="مثلاً tests/fixtures/ocr_gold_asanbar.json")
    oev.add_argument("--images", help="پوشه تصاویر با نام <msg_id>.jpg یا asanbar_<msg_id>.jpg")
    oev.add_argument("--engine", choices=["tesseract", "vision"])
    sp.add_parser("bot-run", help="اجرای بات بله/تلگرام (long polling + یادآور پیگیری)").add_argument("--once", action="store_true")
    blc = sp.add_parser("bot-link-code", help="کد یکبار مصرف اتصال بات برای یک کاربر")
    blc.add_argument("--username", required=True)
    # ---------------- v2.6.4 مجموعه طلایی
    gsm = sp.add_parser("gold-sample", help="نمونه طبقهای ۵۰۰ پستی + میزکار HTML و Excel برای دو برچسبگذار")
    gsm.add_argument("--n", type=int, default=500)
    gsm.add_argument("--overlap", type=int, default=100)
    gsm.add_argument("--seed", type=int, default=42)
    gsm.add_argument("--since", help="فقط پستهای پس از این تاریخ ISO")
    gsm.add_argument("--out", default="data/gold")
    gev = sp.add_parser("gold-eval", help="سنجش موتور با برچسبها (JSON میزکار یا Excel برگشتی)")
    gev.add_argument("--sample", default="data/gold/gold_sample_500.json")
    gev.add_argument("--a", required=True, help="برچسب برچسبگذار A")
    gev.add_argument("--b", help="برچسب برچسبگذار B")
    gev.add_argument("--holdout", action="store_true", help="سنجش نهایی روی آزمون نهایی (فقط یکبار پیش از تصمیم)")
    gev.add_argument("--report", default="data/gold/gold_report.md")
    ud = sp.add_parser("user-disable", help="غیرفعال کردن کاربر و حذف نشست‌ها")
    ud.add_argument("--username", required=True)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    store = Store.from_cfg(cfg)
    cmd = args.cmd
    if cmd == "init":
        here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sources.csv")
        n = 0
        if os.path.exists(here):
            from .fetch import import_sources
            n = import_sources(store, cfg, here)
        store.audit("cli", "init", {"sources": n})
        _out({"db": cfg["paths"]["db"], "sources": n})
    elif cmd == "import":
        from . import adapters
        if args.kind == "csv":
            _out({"imported": adapters.import_csv(store, cfg, args.path, args.source, args.tier.upper())})
        elif args.kind == "json":
            _out({"imported": adapters.import_json(store, cfg, args.path, args.source, args.tier.upper())})
        elif args.kind == "doc":
            _out({"evidence_id": adapters.import_document(store, cfg, args.path, args.source, args.tier.upper(),
                                                          args.published_at)})
        elif args.kind == "orgs":
            _out({"organizations": adapters.import_orgs(store, args.path)})
        elif args.kind == "sources":
            from .fetch import import_sources
            _out({"sources": import_sources(store, cfg, args.path)})
        else:
            from .telegram import import_desktop_export
            _out(import_desktop_export(store, cfg, args.path, args.channel))
    elif cmd == "collect":
        from .fetch import collect_sources
        _out(collect_sources(store, cfg, limit=args.limit))
    elif cmd in ("process", "rescore"):
        from .pipeline import process
        _out(process(store, cfg, llm=_llm(cfg), sanctions=_sanctions(cfg), actor="cli", rescore_only=cmd == "rescore"))
    elif cmd == "report":
        from .report import build_report
        _out({"report": build_report(store, args.out)})
    elif cmd in ("review", "app"):
        from .webapp import App
        App(store, cfg, host=args.host, port=args.port, sanctions=_sanctions(cfg), llm=_llm(cfg)).start()
    elif cmd == "label":
        from .feedback import apply_label
        from .pipeline import process
        _out(apply_label(store, args.opp_id, args.label.upper(), args.reviewer, args.notes))
        process(store, cfg, rescore_only=True, sanctions=_sanctions(cfg), actor=args.reviewer)
    elif cmd == "audit-verify":
        ok, n, bad = store.audit_verify()
        na, badraw = store.verify_archive()
        _out({"audit_chain_ok": ok, "entries": n, "first_bad_entry": bad, "raw_snapshots": na, "raw_bad": badraw})
        return 0 if ok and not badraw else 2
    elif cmd == "decay":
        from .feedback import decay
        decay(store, cfg["decay_monthly"])
        _out({"decayed": True})
    elif cmd == "codal-inspect":
        from .predictive import codal_inspect
        _out(codal_inspect(args.path))
    elif cmd == "import-codal-monthly":
        from .predictive import import_codal_monthly
        _out(import_codal_monthly(store, args.path))
    elif cmd == "codal-monthly":
        from .predictive import codal_events
        _out({"events": codal_events(store)})
    elif cmd == "label-sample":
        from .labeling import sample, labeling_html
        docs = sample(store, args.n)
        with open(os.path.splitext(args.out)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump(docs, f, ensure_ascii=False, indent=1)
        _out({"docs": len(docs), "page": labeling_html(docs, args.out, blind=not args.show_suggestions)})
    elif cmd in ("label-eval", "label-split"):
        from .labeling import evaluate, split_of
        with open(args.gold, encoding="utf-8") as f:
            gold = json.load(f)
        if cmd == "label-split":
            from collections import Counter
            _out(dict(Counter(split_of(d["doc_id"]) for d in gold)))
        else:
            res = evaluate(gold, args.split, store=store)
            store.set_meta("last_label_eval_" + args.split, {k: v for k, v in res.items() if k != "errors"})
            _out(res)
    elif cmd == "label-agree":
        from .labeling import agreement
        with open(args.gold_a, encoding="utf-8") as f:
            a = json.load(f)
        with open(args.gold_b, encoding="utf-8") as f:
            b = json.load(f)
        _out(agreement(a, b))
    elif cmd == "import-shipments":
        from .leadtime import import_shipments
        _out({"shipments": import_shipments(store, args.path)})
    elif cmd == "leadtime":
        from .leadtime import leadtime_from_store
        _out(leadtime_from_store(store, args.horizon, gaps=cfg.get("data_gaps")))
    elif cmd == "llm-try":
        from .extract import extract, check_fields
        llm = _llm(cfg)
        if not llm:
            print("مدل زبانی در config.yaml فعال نیست (llm.enabled: true)")
            return 1
        ex = extract(args.text)
        f, _ = check_fields(args.text, ex["fields"])
        out, rej = llm.fill(args.text, f, store=store)
        _out({"fields": out, "rejected": rej})
    elif cmd == "source-audit":
        from .fetch import audit_sources
        rows = audit_sources(store, cfg, vantage=args.vantage)
        out = args.out or f"data/source_audit_{args.vantage}.json"
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        _out({"file": out, "sources": len(rows)})
    elif cmd == "source-compare":
        from .fetch import compare_audits
        with open(args.inside, encoding="utf-8") as f:
            a = json.load(f)
        with open(args.outside, encoding="utf-8") as f:
            b = json.load(f)
        _out(compare_audits(a, b))
    elif cmd in ("tg-add", "tg-import-list", "tg-collect"):
        from .telegram import TelegramCollector, TelethonAPI
        col = TelegramCollector(store, cfg, api=TelethonAPI(cfg))
        if cmd == "tg-add":
            _out({"added": col.add(args.refs)})
        elif cmd == "tg-import-list":
            _out({"added": len(col.import_list(args.path))})
        else:
            rep = col.collect(args.channel, args.mode, args.max_pages)
            from .pipeline import process
            from .alerts import run_alerts
            st = process(store, cfg, llm=_llm(cfg), sanctions=_sanctions(cfg), actor="cli")
            _out({"channels": rep, "process": st, "alerts": run_alerts(store, cfg)})
    elif cmd == "tg-login":
        from .telegram import TelethonAPI
        api = TelethonAPI(cfg)
        if not api._tc:
            print("Telethon نصب نیست: pip install telethon")
            return 1
        _out({"authorized": api.login()})
    elif cmd == "tg-export":
        from .excel_export import export_excel
        out = args.out or os.path.join(cfg["paths"]["exports"], f"telegram_{utcnow().strftime('%Y%m%d_%H%M%S')}.xlsx")
        _out(export_excel(store, out))
    elif cmd in ("alerts-run", "alerts-test"):
        from .alerts import run_alerts, senders_from_cfg, AlertError
        if cmd == "alerts-run":
            _out(run_alerts(store, cfg))
        else:
            res = {}
            for s in senders_from_cfg(cfg):
                try:
                    s.send("پیام آزمایشی FreightMVP ✅")
                    if hasattr(s, "flush"):
                        s.flush()
                    res[s.name] = "ok"
                except AlertError as e:
                    res[s.name] = str(e)
            _out(res or {"status": "هیچ کانال هشداری فعال نیست"})
    elif cmd == "run":
        from .alerts import run_alerts
        from .fetch import collect_sources
        from .pipeline import process
        from .telegram import TelegramCollector, TelethonAPI
        print("اجرای پیوسته آغاز شد (Ctrl+C برای توقف)")
        if (cfg.get("bot") or {}).get("enabled"):
            import threading
            from .bot import run_bots
            threading.Thread(target=lambda: run_bots(Store.from_cfg(cfg), cfg), daemon=True).start()
        while True:
            t0 = time.time()
            try:
                collect_sources(store, cfg)
                from .official import collect_official
                collect_official(store, cfg)
                TelegramCollector(store, cfg, api=TelethonAPI(cfg)).collect(mode="update")
                st = process(store, cfg, llm=_llm(cfg), sanctions=_sanctions(cfg), actor="runner")
                al = run_alerts(store, cfg)
                dg = []
                if (cfg.get("digest") or {}).get("enabled", True):
                    from .digest import run_digests
                    dg = [{"sub": r["name"], "leads": r["leads"]} for r in run_digests(store, cfg)]
                print(iso(utcnow()), json.dumps({"opps": st.get("opportunities"), "alerts": al, "digests": dg},
                                                ensure_ascii=False))
            except KeyboardInterrupt:
                break
            except Exception as e:  # یک خطا نباید اجرای پیوسته را متوقف کند
                store.audit("runner", "error", {"error": str(e)[:500]})
                print("خطا:", e, file=sys.stderr)
            try:
                time.sleep(max(5, args.every_min * 60 - (time.time() - t0)))
            except KeyboardInterrupt:
                break
    elif cmd == "learn-weights":
        from .learn import learn_weights
        res = learn_weights(store, cfg, force=args.force, deploy=not args.no_deploy, actor="cli")
        if res.get("activated"):
            from .pipeline import process
            process(store, cfg, rescore_only=True, sanctions=_sanctions(cfg), actor="cli")
        res.get("test_new", {}).pop("bins", None)
        res.get("test_old", {}).pop("bins", None)
        _out(res)
    elif cmd == "train-classifier":
        from .textmodel import train_classifier
        gold = []
        for pth in args.gold:
            with open(pth, encoding="utf-8") as f:
                gold += json.load(f)
        _out(train_classifier(store, cfg, gold, activate=not args.no_activate, force=args.force, actor="cli"))
    elif cmd == "models":
        from .learn import list_models
        _out(list_models(store))
    elif cmd in ("model-activate", "model-deactivate"):
        from .learn import activate_version, deactivate
        from .pipeline import process
        if cmd == "model-activate":
            activate_version(store, args.version, actor="cli")
        else:
            deactivate(store, args.kind, actor="cli")
        process(store, cfg, rescore_only=True, sanctions=_sanctions(cfg), actor="cli")
        _out({"ok": True})
    elif cmd == "metrics":
        from .metrics import all_metrics, metrics_html, prometheus
        if args.prometheus:
            print(prometheus(store, cfg), end="")
            return 0
        m = all_metrics(store, cfg)
        if args.out:
            from .report import CSS
            with open(args.out, "w", encoding="utf-8") as f:
                f.write("<!doctype html><html lang='fa' dir='rtl'><head><meta charset='utf-8'><title>KPI</title>"
                        f"<style>{CSS}</style></head><body><main>{metrics_html(m)}</main></body></html>")
        m["calibration"].pop("bins", None)
        _out(m)
    elif cmd == "coverage":
        from .metrics import coverage
        _out(coverage(store, args.path))
    elif cmd == "tune-halflife":
        from .learn import tune_half_life
        _out(tune_half_life(store, cfg, apply=args.apply))
    elif cmd == "drift":
        from .metrics import drift
        _out(drift(store))
    elif cmd == "official-collect":
        from .official import collect_official
        from .pipeline import process
        rep = collect_official(store, cfg, only=args.source, force=args.force)
        _out({"sources": rep, "process": process(store, cfg, llm=_llm(cfg), sanctions=_sanctions(cfg), actor="cli")})
    elif cmd == "source-probe":
        from .official import probe_source
        res = probe_source(store, cfg, args.source, vantage=args.vantage)
        _out(res)
        return 0 if res.get("ok") else 2
    elif cmd == "source-capture":
        from .official import capture
        with open(args.curl_file, encoding="utf-8") as f:
            curl = f.read()
        fields = {}
        for fm in args.field:
            k, _, v = fm.partition("=")
            fields[k.strip()] = v.strip()
        paging = {"param": args.page_param, "in": args.page_in, "start": args.page_start,
                  "max_pages": args.max_pages} if args.page_param else {"max_pages": 1}
        _out(capture(cfg, args.source, curl, list_path=args.list_path, fields=fields or None, paging=paging,
                     tier=args.tier.upper(), url_template=args.url_template, transport_only=not args.all_tenders,
                     keep_cookies=not args.no_cookies))
        print("گام بعد: python -m freightmvp source-probe " + args.source)
    elif cmd == "import-kashf":
        from .kashf_import import import_repo
        rep = import_repo(store, cfg, repo=args.repo, doc=args.doc, data_dir=args.data_dir, posts=not args.no_posts,
                          to_pipeline=not args.no_pipeline)
        if args.process:
            from .pipeline import process
            rep["process"] = process(store, cfg, llm=_llm(cfg), sanctions=_sanctions(cfg), actor="cli")
        _out(rep)
    elif cmd == "lanes":
        from .lanes import lanes
        _out(lanes(store, cfg, weeks=args.weeks, include_domestic=args.domestic))
    elif cmd == "channel-yield":
        from .lanes import channel_yield
        _out(channel_yield(store, days=args.days))
    elif cmd == "lb-try":
        from .loadboard import parse
        r = parse(args.text)
        _out({"kind": r["kind"], "reasons": r["reasons"], "closed": r["closed"], "poster": r["poster"].get("type"),
              "segments": [{"origin": sg["origin"]["name"], "origin_country": sg["origin"].get("country"),
                            "destination": sg["dest"]["name"], "destination_country": sg["dest"].get("country"),
                            "international": sg["intl"], "why": sg["intl_reason"],
                            "attrs": {a: (b.get("name") or b.get("type") or b.get("amount") or b.get("n") or True)
                                      if isinstance(b, dict) else b for a, b in sg["attrs"].items()}}
                           for sg in r["segments"]]})
    elif cmd == "contacts":
        from .crm import profiles
        rows = profiles(store, days=args.days, key=args.key)
        if args.upcoming:
            lim = (utcnow() + timedelta(days=args.upcoming)).date().isoformat()
            rows = sorted([r for r in rows if r["next_expected"] and r["next_expected"] <= lim],
                          key=lambda r: r["next_expected"])
        _out([{k: v for k, v in r.items() if k != "evidence_ids"} for r in rows])
    elif cmd == "contact-block":
        from .crm import set_contact
        set_contact(store, args.key, "cli", blocked=0 if args.unblock else 1, block_reason=args.reason or None)
        from .pipeline import process
        process(store, cfg, rescore_only=True, sanctions=_sanctions(cfg), actor="cli")
        _out({"key": args.key, "blocked": not args.unblock})
    elif cmd == "worklist":
        from .crm import worklist, response_stats
        rows = worklist(store, cfg, user=args.user, limit=args.limit)
        _out({"stats": response_stats(store), "queue": [{k: r[k] for k in ("opp_id", "priority", "hours_left", "score",
                                                                            "route", "assignee", "followup_at", "overdue")}
                                                        for r in rows]})
    elif cmd == "assign":
        from .crm import assign
        assign(store, args.opp_id, args.assignee, "cli")
        _out({"assigned": args.opp_id, "to": args.assignee})
    elif cmd == "sub-add":
        from .digest import add_sub
        _out({"id": add_sub(store, args.owner, args.name, json.loads(args.filters), args.target, args.chat_id)})
    elif cmd == "sub-list":
        from .digest import subs
        _out(subs(store))
    elif cmd == "digest":
        from .digest import run_digests
        _out(run_digests(store, cfg, force=args.force))
    elif cmd in ("ocr-run", "ocr-queue", "ocr-eval"):
        from . import ocr as O
        if getattr(args, "engine", None):
            cfg.setdefault("ocr", {})["engine"] = args.engine
        if cmd == "ocr-run":
            r = O.run_ocr(store, cfg, limit=args.limit, actor="cli")
            if r["accepted"]:
                from .pipeline import process
                r["process"] = process(store, cfg, sanctions=_sanctions(cfg), actor="cli")
            _out(r)
        elif cmd == "ocr-queue":
            _out([{k: r[k] for k in ("evidence_id", "publisher_id", "published_at", "ocr", "conf", "status", "photo_sha")}
                  for r in O.queue(store)])
        elif args.gold:
            from PIL import Image
            eng = O.engine_from_cfg(cfg)
            if eng is None:
                print("موتور OCR تنظیم نشده است (--engine tesseract یا ocr.vision_base_url)")
                return 2
            g = json.load(open(args.gold, encoding="utf-8"))
            pairs, rows = [], []
            for it in g["items"]:
                pth = next((os.path.join(args.images, n) for n in (f"{it['msg_id']}.jpg", f"asanbar_{it['msg_id']}.jpg")
                            if os.path.exists(os.path.join(args.images, n))), None)
                if not pth:
                    continue
                img = Image.open(pth)
                res = O.read_image(img, eng, O.detect_template(img, it.get("channel")))
                conf, checks = O.validate(res["fields"], it.get("caption"))
                pairs.append((res["fields"], it["fields"]))
                rows.append({"msg_id": it["msg_id"], "conf": conf, "read": res["fields"], "gold": it["fields"]})
            _out({"engine": eng.name, **O.evaluate(pairs), "items": rows})
        else:
            _out(O.eval_store(store))
    elif cmd == "bot-run":
        from .bot import run_bots
        _out(run_bots(store, cfg, once=args.once))
    elif cmd == "bot-link-code":
        from .bot import make_code
        _out({"username": args.username, "send_to_bot": "/link " + make_code(store, args.username)})
    elif cmd == "gold-sample":
        from . import goldset as GS
        os.makedirs(args.out, exist_ok=True)
        docs = GS.sample(store, n=args.n, seed=args.seed, overlap=args.overlap, since=args.since)
        m = GS.manifest(docs, args.seed)
        with open(os.path.join(args.out, "gold_sample_500.json"), "w", encoding="utf-8") as f:
            json.dump({"manifest": m, "docs": docs}, f, ensure_ascii=False, indent=1)
        files = []
        for lab in ("A", "B"):
            files.append(GS.workbench_html(docs, lab, os.path.join(args.out, f"label_{lab}.html"))["path"])
            files.append(GS.workbook_xlsx(docs, lab, os.path.join(args.out, f"label_{lab}.xlsx"))["path"])
        _out({"manifest": m, "files": files})
    elif cmd == "gold-eval":
        from . import goldset as GS
        with open(args.sample, encoding="utf-8") as f:
            docs = json.load(f)["docs"]
        la = GS.read_labels(args.a)
        lb = GS.read_labels(args.b) if args.b else {}
        agree = GS.agreement(docs, la, lb) if lb else None
        gold, disputes = GS.merge_labels(docs, la, lb)
        rt = GS.evaluate(gold, "tune")
        rh = GS.evaluate(gold, "holdout") if args.holdout else None
        os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(GS.report_md(rt, rh, agree))
        store.audit("cli", "gold_eval", {"n": len(gold), "holdout": bool(args.holdout), "disputes": len(disputes)})
        _out({"labeled": len(gold), "disputes": len(disputes), "agreement": agree,
              "tune": {k: v for k, v in rt.items() if k not in ("errors",)}, "holdout": rh and {k: v for k, v in rh.items()},
              "report": args.report})
    elif cmd in ("user-add", "user-list", "user-disable"):
        from .auth import Auth
        a = Auth(store, cfg)
        if cmd == "user-add":
            pw = os.environ.get("FREIGHTMVP_PASSWORD")
            if not pw:
                import getpass
                pw = getpass.getpass("رمز (حداقل ۱۰ نویسه): ")
                if pw != getpass.getpass("تکرار رمز: "):
                    print("دو رمز یکسان نیستند")
                    return 2
            _out({"user": a.add_user(args.username, pw, args.role)})
        elif cmd == "user-list":
            _out(a.users())
        else:
            a.set_active(args.username, False)
            _out({"disabled": args.username})
    return 0
