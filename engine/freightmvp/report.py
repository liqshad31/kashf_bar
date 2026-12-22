"""بخش ۱۱ و ۱۵: داشبورد HTML راست‌چین + اجزای مشترک نمایش (جدول فرصت‌ها، برجسته‌سازی بازه فیلدها)."""
import html
import os

from .score import ROUTE_FA
from .util import jload, jalali_date_str, tehran_time_str, utcnow, fa_num

CSS = """body{font-family:Vazirmatn,Tahoma,sans-serif;margin:0;background:#f4f6f9;color:#1d2433}
header{background:#1f4e78;color:#fff;padding:12px 20px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header a{color:#fff;text-decoration:none;opacity:.9}header a:hover{opacity:1;text-decoration:underline}
main{padding:18px 22px}table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
th,td{border-bottom:1px solid #e5e8ee;padding:7px 8px;text-align:right;vertical-align:top}th{background:#eef2f7;position:sticky;top:0}
.card{background:#fff;border-radius:10px;padding:14px 16px;margin:10px 0;box-shadow:0 1px 3px #0001}
.kpis{display:flex;gap:12px;flex-wrap:wrap}.kpi{background:#fff;border-radius:10px;padding:10px 16px;min-width:120px;box-shadow:0 1px 3px #0001}
.kpi b{font-size:22px;display:block}.tag{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;background:#e8eef7}
.direct{background:#d9f2e3}.human{background:#fff1cc}.legal{background:#fde2e1}.audit{background:#e6e0f8}.forecast{background:#e0f0ff}
.archive,.blocked{background:#eee}mark{background:#fff3a3;border-radius:3px;padding:0 2px}pre{white-space:pre-wrap;font-family:inherit;margin:0}
button{background:#1f4e78;color:#fff;border:0;border-radius:6px;padding:6px 12px;margin:2px;cursor:pointer}
button.warn{background:#b23b3b}button.ok{background:#2e7d4f}input,textarea,select{font-family:inherit;padding:5px;border:1px solid #ccd;border-radius:5px}
.muted{color:#6b7280;font-size:12px}.off{color:#2e7d4f;font-weight:bold}"""
MODE_FA = {"road": "جاده‌ای", "rail": "ریلی", "sea": "دریایی", "air": "هوایی", "multimodal": "ترکیبی", None: "؟"}


def e(x):
    return html.escape("" if x is None else str(x))


def fv(f, k, s=None):
    v = (f.get(k) or {}).get("value")
    return (v or {}).get(s) if s and isinstance(v, dict) else v


def highlight(text, fields):
    spans = []
    for name, f in (fields or {}).items():
        for sp in (f.get("spans") or [f.get("span")]):
            if sp and len(sp) == 2:
                spans.append((sp[0], sp[1], name))
    spans.sort()
    out, pos = [], 0
    for s, t, name in spans:
        if s < pos or s >= len(text):
            continue
        out.append(e(text[pos:s]))
        out.append(f'<mark title="{e(name)}">{e(text[s:t])}</mark>')
        pos = t
    out.append(e(text[pos:]))
    return "".join(out)


def opp_row(o, link=True):
    if o["kind"] == "forecast":
        f = jload(o["fields_json"], {}) or {}
        return (f"<tr><td><span class='tag forecast'>پیش‌بینی</span></td><td>{e(f.get('company'))}</td>"
                f"<td>{fa_num(f.get('p30', 0), 2)}</td><td>{fa_num(f.get('p90', 0), 2)}</td>"
                f"<td colspan=4>{e(o['explanation'])}</td></tr>")
    f = jload(o["fields_json"], {}) or {}
    q = fv(f, "quantity") or {}
    oid = f"<a href='/opp/{e(o['opp_id'])}'>{e(o['opp_id'])}</a>" if link else e(o["opp_id"])
    return (f"<tr><td>{oid}<br><span class='tag {e(o['route'])}'>{e(ROUTE_FA.get(o['route'], o['route']))}</span></td>"
            f"<td><b>{fa_num(o['score'] or 0)}</b><br><span class='muted'>P={fa_num(o['p_valid'] or 0, 2)} "
            f"F={fa_num(o['freshness'] or 0, 2)} V={fa_num(o['value'] or 0, 2)}</span></td>"
            f"<td>{e(fv(f, 'origin', 'text') or '؟')} ← {e(fv(f, 'destination', 'text') or '؟')}"
            f"{'<br><span class=muted>مرتبط با ایران</span>' if o['iran_related'] else ''}</td>"
            f"<td>{e(fv(f, 'commodity', 'name') or '')}<br>{e(q.get('amount', ''))} {e(q.get('unit', ''))}</td>"
            f"<td>{e(MODE_FA.get(fv(f, 'mode'), fv(f, 'mode')))}</td><td>{e(fv(f, 'issuer_name') or 'نامشخص')}</td>"
            f"<td>{fa_num(o['n_independent'] or 0)}</td><td class='muted'>{e(o['explanation'])}</td></tr>")


TABLE_HEAD = ("<table><tr><th>فرصت / ارجاع</th><th>امتیاز</th><th>مسیر</th><th>کالا و مقدار</th><th>روش</th>"
              "<th>صاحب بار</th><th>شواهد مستقل</th><th>دلیل امتیاز</th></tr>")


def kpis(store):
    c = {r["route"]: r["n"] for r in store.q("SELECT route, COUNT(*) n FROM opportunities WHERE status NOT IN "
                                            "('expired','fake') GROUP BY route")}
    ev = store.one("SELECT COUNT(*) n FROM evidence")["n"]
    tg = store.one("SELECT COUNT(*) n FROM telegram_posts")["n"]
    items = [("شاهد", ev), ("پست تلگرام", tg), ("نمایش مستقیم", c.get("direct", 0)), ("بررسی انسانی", c.get("human", 0)),
             ("بررسی حقوقی", c.get("legal", 0)), ("نمونه کنترل", c.get("audit", 0)), ("پیش‌بینی", c.get("forecast", 0))]
    return "<div class='kpis'>" + "".join(f"<div class='kpi'><b>{fa_num(v)}</b>{e(k)}</div>" for k, v in items) + "</div>"


def build_report(store, out_path, limit=200):
    now = utcnow()
    parts = [f"<!doctype html><html lang='fa' dir='rtl'><head><meta charset='utf-8'><title>گزارش کشف بار</title>"
             f"<style>{CSS}</style></head><body><header><b>FreightMVP — گزارش فرصت‌های حمل</b>"
             f"<span class='muted' style='color:#cfe'>{jalali_date_str(now)} {tehran_time_str(now)} (تهران)</span></header><main>",
             kpis(store)]
    for rt in ("direct", "human", "legal", "audit"):
        rows = store.q("SELECT * FROM opportunities WHERE route=? AND status NOT IN ('expired','fake') "
                       "ORDER BY score DESC LIMIT ?", (rt, limit))
        parts.append(f"<div class='card'><h3>{e(ROUTE_FA[rt])} ({fa_num(len(rows))})</h3>{TABLE_HEAD}"
                     + "".join(opp_row(o, link=False) for o in rows) + "</table></div>")
    fc = store.q("SELECT * FROM opportunities WHERE kind='forecast' ORDER BY score DESC LIMIT ?", (limit,))
    parts.append("<div class='card'><h3>تقاضای احتمالی (پیش‌بینی — درخواست قطعی نیست)</h3><table><tr><th></th><th>شرکت</th>"
                 "<th>احتمال ۳۰ روز</th><th>احتمال ۹۰ روز</th><th colspan=4>توضیح</th></tr>"
                 + "".join(opp_row(o) for o in fc) + "</table></div></main></body></html>")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return out_path
