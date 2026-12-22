"""بخش ۱۵-۵ و ۲۰: برنامه وب محلی — صف بررسی، کارت فرصت با شواهد برجسته، برچسب یک‌کلیکی، امتیازدهی دوباره،
مدیریت کانال‌های تلگرام (افزودن، به‌روزرسانی، استخراج کامل، توقف، خروجی Excel)، تنظیمات هشدار.

امنیت: فقط روی 127.0.0.1؛ هر درخواست ثبت باید توکن تصادفی همان اجرا را داشته باشد؛ کنترل Host/Origin
(در برابر DNS rebinding و CSRF)؛ رمزها در رابط پوشانده می‌شوند.
"""
import hmac
import re
import os
import secrets
import threading
import time
import urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

from .alerts import run_alerts, senders_from_cfg, mask, AlertError
from .config import save_settings
from .excel_export import export_excel
from .feedback import LABELS, apply_label
from .pipeline import process
from .report import CSS, e, fv, highlight, opp_row, TABLE_HEAD, kpis
from .metrics import all_metrics, metrics_html, prometheus
from .score import ROUTE_FA
from .telegram import TelegramCollector, TelethonAPI
from .util import jload, jalali_date_str, tehran_time_str, utcnow, iso, fa_num


class App:
    def __init__(self, store, cfg, host="127.0.0.1", port=8765, sanctions=None, llm=None):
        w = cfg.get("web") or {}
        self.auth = None
        if w.get("auth"):
            from .auth import Auth
            self.auth = Auth(store, cfg)
            if not self.auth.has_admin():
                raise ValueError("ورود کاربری روشن است ولی کاربر admin ندارد: python -m freightmvp user-add --role admin")
        elif host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("بدون ورود کاربری (web.auth) برنامه فقط روی 127.0.0.1 اجرا می‌شود")
        self.allowed_hosts = set(w.get("allowed_hosts") or ["127.0.0.1", "localhost"]) | {"127.0.0.1", "localhost", "[::1]"}
        self._tl = threading.local()
        self.store, self.cfg, self.host, self.port = store, cfg, host, port
        self.sanctions, self.llm = sanctions, llm
        self.token = secrets.token_urlsafe(24)
        self.stop_event = threading.Event()
        self.job = {"running": False, "log": []}
        self._lock = threading.Lock()
        self.server = None

    # ------------------------------------------------------------ نمایش
    def page(self, title, body):
        nav = ("<a href='/'>فرصت‌ها</a><a href='/?route=human'>صف بررسی</a><a href='/?route=legal'>بررسی حقوقی</a>"
               "<a href='/?route=audit'>نمونه کنترل</a><a href='/forecast'>پیش‌بینی</a><a href='/channels'>کانال‌های تلگرام</a>"
               "<a href='/alerts'>هشدارها</a><a href='/kpi'>شاخص‌ها</a><a href='/pairs'>جفت‌های مشکوک به تکرار</a>"
               "<a href='/lanes'>کریدورها</a><a href='/yield'>بازدهی کانال‌ها</a>"
               "<a href='/my'><b>صف کار من</b></a><a href='/contacts'>تماس‌ها</a><a href='/subs'>اشتراک لید</a>")
        sess = getattr(self._tl, "sess", None)
        if sess:
            nav += (("<a href='/users'>کاربران</a>" if sess["role"] == "admin" else "") +
                    f"<span class='tag'>{e(sess['username'])} ({e(sess['role'])})</span>" +
                    self.form("/logout", "<button>خروج</button>"))
        return (f"<!doctype html><html lang='fa' dir='rtl'><head><meta charset='utf-8'><title>{e(title)}</title>"
                f"<style>{CSS}</style></head><body><header><b>FreightMVP</b>{nav}</header><main>{body}</main></body></html>")

    def form(self, action, inner, cls=""):
        return (f"<form method='post' action='{e(action)}' style='display:inline'>"
                f"<input type='hidden' name='token' value='{self.csrf()}'>{inner}</form>")

    def user(self):
        sess = getattr(self._tl, "sess", None)
        return sess["username"] if sess else "local"

    def my_page(self, show="mine", scope="demand"):
        from .crm import worklist, response_stats
        me = self.user()
        scope = "domestic" if scope == "domestic" else "demand"
        rows = worklist(self.store, self.cfg, user=None, kind=scope)
        if show == "mine":
            rows = [r for r in rows if r["assignee"] in (me, None)]
        rs = response_stats(self.store)
        head = (f"<div class='card'><b>زمان پاسخ ۷ روز:</b> میانه {fa_num(rs['median_response_h'] or 0)} ساعت · "
                f"اقدام‌شده {fa_num(rs['actioned'])} از {fa_num(rs['opportunities'])} · بی‌اقدام {fa_num(rs['untouched'])} · "
                f"<span style='color:#b00'>پیگیری سررسیدشده {fa_num(rs['overdue_followups'])}</span> · "
                f"<a href='/my?show=all'>همه</a> | <a href='/my'>من + بی‌صاحب</a></div>")
        t = ("<table><tr><th>اولویت</th><th>ساعت باقی</th><th>مسیر</th><th>خودرو/تن</th><th>امتیاز</th><th>مسئول</th>"
             "<th>پیگیری</th><th></th></tr>")
        for o in rows:
            f = jload(o["fields_json"], {}) or {}
            rt = fv(f, "route_text") or {}
            route = (fv(f, "origin", "name") or rt.get("origin") or "؟") + " ← " + (fv(f, "destination", "name") or rt.get("destination") or "؟")
            v = fv(f, "vehicle") or {}
            tons = (fv(f, "quantity") or {}).get("tons") or (("~" + str((fv(f, "quantity_est") or {}).get("tons"))) if fv(f, "quantity_est") else "")
            hid = f"<input type='hidden' name='opp_id' value='{e(o['opp_id'])}'>"
            act = (self.form("/assign", hid + "<button>برداشتن</button>") if not o["assignee"] else
                   self.form("/done", hid + "<button class='ok'>انجام شد</button>"))
            bg = " style='background:#fee'" if o["overdue"] else ""
            t += (f"<tr{bg}><td>{fa_num(o['priority'])}</td>"
                  f"<td>{fa_num(o['hours_left'])}</td><td><a href='/opp/{e(o['opp_id'])}'>{e(route)}</a>"
                  f"{' <span class=tag>بین‌المللی</span>' if o['international'] == 1 else ''}</td>"
                  f"<td>{e(v.get('label', ''))}{' یخچالی' if v.get('reefer') else ''} {e(tons)}</td><td>{fa_num(o['score'] or 0)}</td>"
                  f"<td>{e(o['assignee'] or '—')}</td><td>{e((o['followup_at'] or '')[:16])} {e(o['followup_note'] or '')}</td>"
                  f"<td>{act}</td></tr>")
        return self.page("صف کار من", self.bot_link_card() + head + f"<div class='card'><h3>صف کار (مرتب بر اساس امتیاز و ساعت باقی‌مانده؛ پیگیری سررسیدشده در بالا)</h3>{t}</table></div>")

    def contacts_page(self, upcoming=False):
        from .crm import profiles
        rows = profiles(self.store, days=180)
        if upcoming:
            lim = (utcnow() + __import__("datetime").timedelta(days=7)).date().isoformat()
            rows = sorted([r for r in rows if r["next_expected"] and r["next_expected"] <= lim], key=lambda r: r["next_expected"])
        fa = {"forwarder": "شرکت حمل", "dispatcher": "واسطه/دیسپچر", "repeat_shipper": "صاحب بار تکراری",
              "occasional": "گاه‌به‌گاه", "unknown": "نامشخص"}
        t = ("<table><tr><th>تماس</th><th>نقش</th><th>آگهی</th><th>مسیر</th><th>بین‌المللی</th><th>مسیرهای اصلی</th>"
             "<th>آگهی بعدی مورد انتظار</th><th>آخرین</th><th>مسئول</th></tr>")
        for r in rows[:500]:
            bg = " style='background:#fee'" if r["blocked"] else ""
            t += (f"<tr{bg}><td><a href='/contact?k={urllib.parse.quote(r['key'])}'>"
                  f"{e(r['name'] or r['key'])}</a><br><small>{e(r['key'])}</small></td><td>{e(fa.get(r['role'], r['role']))}</td>"
                  f"<td>{fa_num(r['posts'])}</td><td>{fa_num(r['routes_n'])}</td><td>{fa_num(r['intl'])}</td>"
                  f"<td>{e('، '.join(a + ' (' + str(b) + ')' for a, b in r['top_routes'][:3]))}</td>"
                  f"<td>{e(r['next_expected'] or '')}</td><td>{fa_num(r['days_since_last'])} روز پیش</td><td>{e(r['owner'] or '')}</td></tr>")
        return self.page("تماس‌ها", "<div class='card'><a href='/contacts'>همه</a> | <a href='/contacts?upcoming=1'>"
                                   "آگهی مورد انتظار در ۷ روز آینده</a><p class='muted'>پیش‌بینی آگهی بعدی از مسیرهای "
                                   "تکرارشونده (≥۳ روز متمایز، فاصله میانه ≤۳۰ روز) است و فرصت نمی‌سازد.</p>" + t + "</table></div>")

    def contact_page(self, key):
        from .crm import profiles, outcomes
        ps = profiles(self.store, days=730, key=key)
        if not ps:
            return None
        r = ps[0]
        oc = outcomes(self.store, r["evidence_ids"])
        rec = "".join(f"<tr><td>{e(x['route'])}</td><td>{fa_num(x['n_days'])}</td><td>{fa_num(x['median_gap_days'])}</td>"
                      f"<td>{fa_num(x['regularity'])}</td><td>{e(x['last'])}</td><td><b>{e(x['next_expected'])}</b></td></tr>"
                      for x in r["recurring"])
        evs = self.store.q("SELECT text, published_at, publisher_id FROM evidence WHERE evidence_id IN (%s) "
                           "ORDER BY published_at DESC LIMIT 15" % ",".join("?" * len(r["evidence_ids"][-200:])),
                           r["evidence_ids"][-200:]) if r["evidence_ids"] else []
        hid = f"<input type='hidden' name='key' value='{e(key)}'>"
        frm = self.form("/contact/save", hid +
                        f"نام <input name='display_name' value='{e(r['name'] or '')}'> نقش <select name='role'>"
                        + "".join(f"<option {'selected' if r['role'] == k else ''}>{k}</option>"
                                  for k in ("repeat_shipper", "forwarder", "dispatcher", "occasional", "unknown"))
                        + f"</select> مسئول <input name='owner' value='{e(r['owner'] or '')}' size=10> "
                        f"<label><input type='checkbox' name='blocked' value='1' {'checked' if r['blocked'] else ''}> مسدود</label> "
                        f"دلیل <input name='block_reason' value='{e(r['block_reason'] or '')}'><br>"
                        f"<textarea name='notes' rows=3 cols=80>{e(r['notes'] or '')}</textarea><br><button>ذخیره</button>")
        body = (f"<div class='card'><h3>{e(r['name'] or key)} <small>{e(key)}</small></h3>"
                f"<p>{fa_num(r['posts'])} آگهی در {fa_num(r['channels'])} کانال · {fa_num(r['routes_n'])} مسیر · "
                f"بین‌المللی {fa_num(r['intl'])} · یخچالی {int(100 * r['reefer_share'])}٪ · اولین {e(r['first_seen'][:10])} · "
                f"آخرین {e(r['last_seen'][:10])}</p><p>کریدورها: {e('، '.join(a + ' (' + str(b) + ')' for a, b in r['corridors']))}<br>"
                f"خودرو: {e('، '.join(a for a, _ in r['vehicles']))} · کالا: {e('، '.join(a for a, _ in r['commodities']) or '—')}<br>"
                f"سابقه برچسب: {e(json_short(oc) or 'ندارد')}"
                f"{'<br><b style=color:#b00>مسدود: ' + e(r['block_reason'] or '') + '</b>' if r['blocked'] else ''}</p>{frm}</div>"
                f"<div class='card'><h3>مسیرهای تکرارشونده (پیش‌بینی)</h3><table><tr><th>مسیر</th><th>روز متمایز</th>"
                f"<th>فاصله میانه</th><th>نظم</th><th>آخرین</th><th>بعدی مورد انتظار</th></tr>{rec or '<tr><td colspan=6>ندارد</td></tr>'}"
                f"</table></div><div class='card'><h3>آخرین آگهی‌ها</h3>"
                + "".join(f"<p><small>{jalali_date_str(x['published_at'])} · {e(x['publisher_id'])}</small><br>"
                          f"{e((x['text'] or '')[:300])}</p>" for x in evs) + "</div>")
        return self.page(key, body)

    def subs_page(self):
        from .digest import subs
        me = self.user()
        rows = subs(self.store, None if (getattr(self._tl, "sess", None) or {}).get("role") == "admin" else me)
        t = "".join(f"<tr><td>{e(r['name'])}</td><td>{e(r['owner'])}</td><td><code>{e(json_short(r['filters']))}</code></td>"
                    f"<td>{e(r['target'])} {e(r['chat_id'] or '')}</td><td>{e((r['last_sent_at'] or '')[:16])}</td><td>"
                    + self.form("/subs/run", f"<input type='hidden' name='id' value='{r['id']}'><button>ساخت برگه الان</button>")
                    + self.form("/subs/toggle", f"<input type='hidden' name='id' value='{r['id']}'><button>"
                                                f"{'توقف' if r['active'] else 'فعال‌سازی'}</button>") + "</td></tr>" for r in rows)
        add = self.form("/subs/add",
                        "نام <input name='name' placeholder='ترکیه یخچالی'> کشور مقصد <input name='dest' size=8 placeholder='TR,IQ'> "
                        "مرز <input name='borders' size=12 placeholder='بازرگان,سرو'> خودرو <input name='vehicles' size=12 "
                        "placeholder='trailer,tent'> <label><input type='checkbox' name='reefer' value='1'> فقط یخچالی</label> "
                        "حداقل امتیاز <input name='min_score' size=4 value='0.05'> <label><input type='checkbox' name='intl' "
                        "value='1' checked> فقط بین‌المللی</label><br>ارسال <select name='target'><option>none</option>"
                        "<option>telegram</option><option>bale</option></select> شناسه گفت‌وگو <input name='chat_id' size=14> "
                        "<button>افزودن اشتراک</button>")
        return self.page("اشتراک لید", f"<div class='card'><p>هر صبح ساعت {fa_num((self.cfg.get('digest') or {}).get('hour_tehran', 8))} "
                                       f"(تهران) برگه Excel کارت لید ساخته و خلاصه آن به گفت‌وگوی شما فرستاده می‌شود؛ "
                                       f"فرصت تکراری دوباره نمی‌آید.</p><table><tr><th>نام</th><th>مالک</th><th>فیلتر</th>"
                                       f"<th>ارسال</th><th>آخرین</th><th></th></tr>{t}</table><br>{add}</div>")

    def domestic_page(self, q):
        """v2.6.3: بار داخلی (صف جدا) با فیلتر مبدأ، مقصد، خودرو و حداقل تن."""
        g = lambda k: (q.get(k) or [""])[0].strip()
        if not (self.cfg.get("scope") or {}).get("domestic"):
            return self.page("بار داخلی", "<div class='card'>پوشش بار داخلی خاموش است: در config.yaml "
                                          "<code>scope: {domestic: true}</code> بگذارید و پردازش را اجرا کنید.</div>")
        rows = self.store.q("SELECT * FROM opportunities WHERE kind='domestic' AND status IN ('open','broker','confirmed') "
                            "ORDER BY score DESC LIMIT 3000")
        fo, fd, fvh, mt = g("o"), g("d"), g("v"), float(g("t") or 0)
        out = []
        for o in rows:
            f = jload(o["fields_json"], {}) or {}
            rt = fv(f, "route_text") or {}
            on = fv(f, "origin", "name") or rt.get("origin") or ""
            dn = fv(f, "destination", "name") or rt.get("destination") or ""
            v = fv(f, "vehicle") or {}
            tons = (fv(f, "quantity") or {}).get("tons") or (fv(f, "quantity_est") or {}).get("tons") or 0
            if (fo and fo not in on) or (fd and fd not in dn) or (fvh and fvh not in (v.get("label") or "")) or tons < mt:
                continue
            out.append((o, on, dn, v, tons, f))
        tot = self.store.one("SELECT COUNT(*) n FROM opportunities WHERE kind='domestic' AND status IN ('open','broker','confirmed')")["n"]
        form = (f"<form method='get' action='/domestic'>مبدأ <input name='o' value='{e(fo)}' size=10> مقصد "
                f"<input name='d' value='{e(fd)}' size=10> خودرو <input name='v' value='{e(fvh)}' size=8 placeholder='تریلی'> "
                f"حداقل تن <input name='t' value='{e(g('t'))}' size=4> <button>فیلتر</button></form>")
        t = ("<table><tr><th>امتیاز</th><th>مسیر</th><th>خودرو</th><th>تن</th><th>کالا</th><th>منبع</th><th>زمان</th></tr>")
        for o, on, dn, v, tons, f in out[:300]:
            ev = (jload(o["evidence_ids_json"], []) or [""])[0]
            src = self.store.one("SELECT url, publisher_id FROM evidence WHERE evidence_id=?", (ev,)) or {}
            t += (f"<tr><td>{fa_num(o['score'] or 0)}</td><td><a href='/opp/{e(o['opp_id'])}'>{e(on or '؟')} ← {e(dn or '؟')}</a></td>"
                  f"<td>{e(v.get('label', ''))}{' یخچالی' if v.get('reefer') else ''}</td><td>{fa_num(tons) if tons else ''}</td>"
                  f"<td>{e(fv(f, 'commodity', 'name') or fv(f, 'cargo_text') or '')}</td>"
                  f"<td><a href='{e(src.get('url') or '')}' rel='noreferrer' target='_blank'>{e(src.get('publisher_id') or '')}</a></td>"
                  f"<td>{jalali_date_str(o['created_at'])} {tehran_time_str(o['created_at'])}</td></tr>")
        return self.page("بار داخلی", f"<div class='card'><h3>بار داخلی — {fa_num(len(out))} از {fa_num(tot)} فرصت باز</h3>"
                                       f"<p class='muted'>صف جدا از بینالمللی؛ حاشیه سود {fa_num((self.cfg.get('scope') or {}).get('domestic_margin', 0.4))}؛ "
                                       f"بار سامانهای (bijack) با شناسه بار یکتا شمرده میشود؛ بار سرد (تازگی &lt; ۰٫۰۵) بایگانی میشود.</p>"
                                       f"{form}{t}</table></div>")

    def ocr_page(self, msg=""):
        from .ocr import queue, KEYS, KEY_FA, eval_store
        rows = queue(self.store, 60)
        ev = eval_store(self.store)
        head = (f"<div class='card'><p>{e(msg)}</p><p>پستهای تصویری بدون متن (مثلاً کارتهای asanbar). موتور فعلی: "
                f"<b>{e((self.cfg.get('ocr') or {}).get('engine', 'none'))}</b> · در صف: {fa_num(len(rows))}"
                + (f" · دقت موتور در برابر رونویسی انسانی ({fa_num(ev['cards'])} کارت): کارت کامل درست "
                   f"{fa_num(round(100 * (ev['all_fields_correct'] or 0)))}٪" if ev["cards"] else "")
                + "</p><p class='muted'>خوانده شده توسط موتور فقط پیشنهاد است؛ پس از ثبت، فرصت با منبع «رونویسی انسانی» ساخته میشود.</p></div>")
        cards = ""
        for r in rows[:30]:
            img = (f"<img src='/img?sha={e(r['photo_sha'])}' style='max-width:300px;float:left;margin-left:12px'>"
                   if r["photo_sha"] else "<div class='muted' style='float:left;width:300px'>تصویر بایگانی نشده (نشانی منقضی)</div>")
            inputs = "".join(f"<p>{e(KEY_FA[k])}<br><input name='{k}' value='{e(r['ocr'].get(k, ''))}' size=30></p>"
                             for k in KEYS)
            checks = "؛ ".join(("✔ " if c[1] else ("✖ " if c[1] is False else "• ")) + c[2] for c in r["checks"])
            cards += (f"<div class='card' style='overflow:auto'>{img}<small>{e(r['publisher_id'])} · "
                      f"{jalali_date_str(r['published_at'])}</small><pre style='white-space:pre-wrap'>{e((r['text'] or '')[:200])}</pre>"
                      f"<p class='muted'>{e(checks)} {('· اطمینان ' + fa_num(r['conf'])) if r['conf'] is not None else ''}</p>"
                      + self.form("/ocr/submit", f"<input type='hidden' name='evidence_id' value='{e(r['evidence_id'])}'>"
                                                  + inputs + "<button class='ok'>ثبت رونویسی</button>") + "</div>")
        return self.page("رونویسی تصویر", head + (cards or "<div class='card'>صف خالی است.</div>"))

    def bot_link_card(self):
        b = self.cfg.get("bot") or {}
        if not b.get("enabled"):
            return ""
        me = self.user()
        n = self.store.q("SELECT platform FROM bot_links WHERE username=?", (me,))
        return ("<div class='card'><b>بات " + e("، ".join(b.get("platforms", []))) + ":</b> "
                + (("وصل (" + e("، ".join(x["platform"] for x in n)) + ") ") if n else "وصل نیست ")
                + self.form("/bot/code", "<button>گرفتن کد اتصال</button>") + "</div>")

    def opp_actions(self, oid):
        from .crm import ensure
        ensure(self.store)
        a = self.store.one("SELECT * FROM assignments WHERE opp_id=?", (oid,))
        notes = self.store.q("SELECT * FROM opp_notes WHERE opp_id=? ORDER BY id DESC", (oid,))
        hid = f"<input type='hidden' name='opp_id' value='{e(oid)}'>"
        return (f"<div class='card'><h3>پیگیری</h3>مسئول: <b>{e((a or {}).get('assignee') or '—')}</b> "
                + self.form("/assign", hid + "<button>برداشتن برای من</button>") + " "
                + self.form("/followup", hid + "پیگیری در <input type='datetime-local' name='when'> "
                                             "<input name='note' placeholder='مثلاً تماس دوباره ساعت ۱۰'> <button>ثبت</button>")
                + f"<p class='muted'>پیگیری فعلی: {e((a or {}).get('followup_at') or '—')} {e((a or {}).get('followup_note') or '')}</p>"
                + self.form("/note", hid + "<input name='text' size=80 placeholder='یادداشت تماس'> <button>افزودن یادداشت</button>")
                + "".join(f"<p><small>{e(n['author'])} · {jalali_date_str(n['at'])} {tehran_time_str(n['at'])}</small><br>"
                          f"{e(n['text'])}</p>" for n in notes) + "</div>")

    def csrf(self):
        sess = getattr(self._tl, "sess", None)
        return sess["csrf"] if sess else self.token

    def login_page(self, msg=""):
        return (f"<!doctype html><html lang='fa' dir='rtl'><head><meta charset='utf-8'><title>ورود</title>"
                f"<style>{CSS}</style></head><body><main><div class='card' style='max-width:380px;margin:60px auto'>"
                f"<h3>ورود به سامانه کشف بار</h3><p style='color:#b00'>{e(msg)}</p>"
                "<form method='post' action='/login'><p>نام کاربری<br><input name='username' autocomplete='username'></p>"
                "<p>رمز<br><input name='password' type='password' autocomplete='current-password'></p>"
                "<button>ورود</button></form></div></main></body></html>")

    def lanes_page(self):
        from .lanes import lanes
        rows = lanes(self.store, self.cfg, weeks=12)
        h = ("<p>حجم هفتگی هر کریدور (شواهد تقاضای بین‌المللی و بسته‌شده ۱۲ هفته اخیر). «~» = برآورد از نوع و تعداد خودرو. "
             "تغییر رژیم با CUSUM روی تعداد هفتگی؛ هفته‌های داده گمشده در خط پایه نیستند.</p><table><tr><th>کریدور</th>"
             "<th>شاهد</th><th>تن اعلام‌شده</th><th>~تن برآوردی</th><th>ناشر</th><th>یخچالی</th><th>تکرارشونده</th>"
             "<th>بسته‌شده</th><th>تغییر</th><th>هفتگی</th><th>مسیرهای اصلی</th></tr>")
        for x in rows:
            spark = " ".join(("·" if w["gap"] else str(w["n"])) for w in x["weekly"])
            ch = x["change"]
            h += (f"<tr><td>{e(x['corridor'])}</td><td>{x['n']}</td><td>{x['tons']}</td><td>{x['est_tons']}</td>"
                  f"<td>{x['publishers']}</td><td>{int(100 * x['reefer_share'])}٪</td><td>{x['recurring']}</td>"
                  f"<td>{x['closed']}</td><td>{e(('↑ ' if ch['direction'] == 'up' else '↓ ') + ch['week']) if ch else ''}</td>"
                  f"<td style='font-family:monospace'>{e(spark)}</td><td>{e('، '.join(a + ' (' + str(b) + ')' for a, b in x['top_routes']))}</td></tr>")
        return self.page("کریدورها", f"<div class='card'><h3>کریدورهای تقاضا</h3>{h}</table></div>")

    def yield_page(self):
        from .lanes import channel_yield
        rows = channel_yield(self.store, days=30)
        fa = {"high": "بالا", "medium": "متوسط", "low": "پایین", "dormant": "خاموش", "unknown": "هنوز جمع‌آوری نشده"}
        h = ("<p>بازدهی واقعی هر کانال از روی پست‌های ذخیره‌شده؛ اولویت جمع‌آوری را بر این اساس تنظیم کنید.</p>"
             "<table><tr><th>کانال</th><th>پست</th><th>سهم پست بار</th><th>مسیر بین‌المللی</th><th>۳۰ روز اخیر</th>"
             "<th>آخرین پست</th><th>اولویت</th></tr>")
        for y in rows:
            h += (f"<tr><td>{e(y['title'] or y['channel'])}<br><small>@{e(y['channel'])}</small></td><td>{y['posts']}</td>"
                  f"<td>{int(100 * y['load_share'])}٪</td><td>{y['intl_segments']}</td><td>{y['recent_posts']} / {y['recent_intl']}</td>"
                  f"<td>{e(y['last_post'] or '')}</td><td>{e(fa[y['priority']])}</td></tr>")
        return self.page("بازدهی کانال‌ها", f"<div class='card'><h3>بازدهی کانال‌ها</h3>{h}</table></div>")

    def users_page(self, msg=""):
        rows = self.auth.users() if self.auth else []
        h = "".join(f"<tr><td>{e(u['username'])}</td><td>{e(u['role'])}</td><td>{'فعال' if u['active'] else 'غیرفعال'}</td>"
                    f"<td>{e(u['last_login'] or '')}</td><td>{e(u['locked_until'] or '')}</td><td>"
                    + self.form("/users/active", f"<input type='hidden' name='username' value='{e(u['username'])}'>"
                                                 f"<input type='hidden' name='active' value='{0 if u['active'] else 1}'>"
                                                 f"<button>{'غیرفعال کن' if u['active'] else 'فعال کن'}</button>")
                    + "</td></tr>" for u in rows)
        add = self.form("/users/add", "نام <input name='username'> رمز (حداقل ۱۰) <input name='password' type='password'> "
                                      "نقش <select name='role'><option>reviewer</option><option>viewer</option>"
                                      "<option>admin</option></select> <button>افزودن/تغییر</button>")
        return self.page("کاربران", f"<div class='card'><p>{e(msg)}</p><table><tr><th>کاربر</th><th>نقش</th><th>وضعیت</th>"
                                    f"<th>آخرین ورود</th><th>قفل تا</th><th></th></tr>{h}</table><br>{add}</div>")

    def dashboard(self, route="direct"):
        route = route if route in ROUTE_FA else "direct"
        rows = self.store.q("SELECT * FROM opportunities WHERE kind='demand' AND route=? AND status NOT IN ('expired','fake') "
                            "ORDER BY score DESC LIMIT 300", (route,))
        tabs = " ".join(f"<a class='tag {r}' href='/?route={r}'>{e(n)}</a>" for r, n in ROUTE_FA.items())
        acts = (self.form("/process", "<button>پردازش و امتیازدهی</button>") +
                self.form("/rescore", "<button>امتیازدهی دوباره</button>"))
        return self.page("فرصت‌ها", f"{kpis(self.store)}<div class='card'>{tabs}<br><br>{acts}</div>"
                                    f"<div class='card'><h3>{e(ROUTE_FA[route])}</h3>{TABLE_HEAD}"
                                    + "".join(opp_row(o) for o in rows) + "</table></div>")

    def opp(self, oid):
        o = self.store.one("SELECT * FROM opportunities WHERE opp_id=?", (oid,))
        if not o:
            return None
        f = jload(o["fields_json"], {}) or {}
        org = None
        iss = fv(f, "issuer_name")
        if iss:
            org = self.store.org_lookup(national_id=fv(f, "national_id"), name=iss)
        ids = jload(o["evidence_ids_json"], []) or []
        evs = self.store.q("SELECT * FROM evidence WHERE evidence_id IN (%s) ORDER BY published_at" % ",".join("?" * len(ids)),
                           ids) if ids else []
        comp = jload(o["components_json"], {}) or {}
        q = fv(f, "quantity") or {}
        labels = "".join(self.form("/label", f"<input type='hidden' name='opp_id' value='{e(oid)}'>"
                                             f"<input type='hidden' name='label' value='{k}'>"
                                             f"<input type='hidden' name='reviewer' class='rv'>"
                                             f"<button class='{'warn' if k == 'FAKE' else ('ok' if k in ('VALID_CURRENT', 'WON') else '')}' "
                                             f"onclick=\"this.form.reviewer.value=document.getElementById('who').value\">{e(v)}</button>")
                         for k, v in LABELS.items())
        official = ("<span class='off'>" + e("، ".join(org["official_phones"] or ["—"])) + "</span> "
                    + e("، ".join(org["official_emails"] or [])) + f" <span class='muted'>({e(org['name'])})</span>") \
            if org else "<span class='muted'>شرکت در ثبت سازمان‌ها یافت نشد — پیش از تماس، شماره رسمی را از روزنامه رسمی/سایت رسمی پیدا کنید</span>"
        ad_phones = "، ".join((fv(f, "contact") or {}).get("phones", [])) if fv(f, "contact") else ""
        terms = "".join(f"<tr><td>{e(k)}</td><td>{fa_num(v)}</td></tr>" for k, v in (comp.get("terms") or {}).items())
        ev_html = "".join(
            f"<div class='card'><span class='tag'>رده {e(x['tier'])}</span> <b>{e(x['source_id'])}</b> "
            f"<span class='muted'>{e(x['publisher_id'] or '')} · {jalali_date_str(x['published_at'])} "
            f"{tehran_time_str(x['published_at'])} · {e(x['class'])}</span> "
            f"{'<a href=' + chr(39) + e(x['url']) + chr(39) + ' target=_blank rel=noopener>منبع</a>' if (x['url'] or '').startswith('http') else ''}"
            f"<span class='muted'> · نسخه خام: {e(x['snapshot_id'])}</span><pre>{highlight(x['text'] or '', jload(x['fields_json'], {}))}</pre></div>"
            for x in evs)
        body = (f"<div class='card'><h2>{e(oid)} <span class='tag {e(o['route'])}'>{e(ROUTE_FA.get(o['route'], o['route']))}</span></h2>"
                f"<p>{e(o['explanation'])}</p>"
                f"<table><tr><th>مسیر</th><td>{e(fv(f, 'origin', 'text'))} ({e(fv(f, 'origin', 'code'))}) ← "
                f"{e(fv(f, 'destination', 'text'))} ({e(fv(f, 'destination', 'code'))})</td></tr>"
                f"<tr><th>کالا</th><td>{e(fv(f, 'commodity', 'name'))} · HS {e(fv(f, 'hs_code') or '—')}</td></tr>"
                f"<tr><th>مقدار</th><td>{e(q.get('amount'))} {e(q.get('unit'))}"
                f"{(' · برآورد ~' + e((fv(f, 'quantity_est') or {}).get('tons')) + ' تن (' + e((fv(f, 'quantity_est') or {}).get('basis')) + ')') if fv(f, 'quantity_est') else ''}</td></tr>"
                f"{loadboard_rows(f)}"
                f"<tr><th>صاحب بار</th><td>{e(iss or 'نامشخص')} · شناسه ملی {e(fv(f, 'national_id') or '—')}</td></tr>"
                f"<tr><th>مهلت</th><td>{e(fv(f, 'deadline') or fv(f, 'ready_date') or '—')}</td></tr>"
                f"<tr><th>انطباق (تحریم)</th><td>{e(o['sanctions'])}</td></tr>"
                f"<tr><th>پرچم‌های خطر</th><td>{e('، '.join(m for _, m in jload(o['risk_flags_json'], [])) or 'ندارد')}</td></tr>"
                f"<tr><th>تلفن رسمی شرکت</th><td>{official}</td></tr>"
                f"<tr><th>تلفن داخل آگهی</th><td>{e(ad_phones or '—')} <span class='muted'>(برای تأیید از شماره رسمی تماس بگیرید)</span></td></tr>"
                f"</table></div><div class='card'><h3>اجزای امتیاز</h3><table>{terms}"
                f"<tr><td>R_source</td><td>{fa_num(o['r_source'] or 0)}</td></tr><tr><td>V_issuer</td><td>{fa_num(o['v_issuer'] or 0)}</td></tr>"
                f"<tr><td>P_valid</td><td>{fa_num(o['p_valid'] or 0)}</td></tr><tr><td>F</td><td>{fa_num(o['freshness'] or 0)}</td></tr>"
                f"<tr><td>Value</td><td>{fa_num(o['value'] or 0)}</td></tr><tr><td>نسخه‌ها</td><td>{e(o['model_version'])} / "
                f"{e(o['rules_version'])} / {e(o['weights_version'])}</td></tr></table></div>"
                f"<div class='card'><h3>برچسب نتیجه تماس</h3>بررسی‌کننده: <input id='who' placeholder='نام'> {labels}"
                f"<p class='muted'>برچسب فعلی: {e(o['label'] or '—')}</p></div><h3>شواهد ({fa_num(len(evs))})</h3>{ev_html}")
        phs = (fv(f, "contact") or {}).get("phones", []) if fv(f, "contact") else []
        body = ("".join(f"<a class='tag' href='/contact?k={urllib.parse.quote(p)}'>پروفایل تماس {e(p)}</a> " for p in phs)
                + self.opp_actions(oid) + body)
        return self.page(oid, body)

    def channels(self):
        rows = self.store.q("SELECT * FROM telegram_channels ORDER BY username")
        trs = "".join(f"<tr><td>{e(c['username'])}</td><td>{e(c['title'])}</td><td>{e(c['kind'])}</td><td>{e(c['status'])}</td>"
                      f"<td>{fa_num(c['posts_n'] or 0)}</td><td>{fa_num(c['cargo_n'] or 0)}</td>"
                      f"<td>{jalali_date_str(c['last_update_at'])} {tehran_time_str(c['last_update_at'])}</td>"
                      f"<td>{'✔' if c['reached_start'] else ''}</td><td class='muted'>{e(c['last_error'] or '')}</td></tr>"
                      for c in rows)
        log = "<br>".join(e(x) for x in self.job["log"][-15:])
        body = (f"<div class='card'><h3>افزودن کانال/گروه</h3>"
                + self.form("/channels/add", "<textarea name='refs' rows='4' cols='60' placeholder='هر خط یک لینک: https://t.me/xxx یا @xxx یا لینک دعوت'></textarea><br><button>افزودن</button>")
                + "</div><div class='card'>"
                + self.form("/channels/collect", "<input type='hidden' name='mode' value='update'><button>به‌روزرسانی همه</button>")
                + self.form("/channels/collect", "<input type='hidden' name='mode' value='full'><button>استخراج کامل (ادامه از نقطه توقف)</button>")
                + self.form("/channels/stop", "<button class='warn'>توقف</button>")
                + self.form("/export", "<button class='ok'>خروجی Excel</button>")
                + f"<p class='muted'>وضعیت کار: {'در حال اجرا' if self.job['running'] else 'آماده'}</p><div class='muted'>{log}</div></div>"
                f"<div class='card'><table><tr><th>کانال</th><th>عنوان</th><th>نوع</th><th>وضعیت</th><th>پست</th><th>آگهی بار</th>"
                f"<th>آخرین به‌روزرسانی</th><th>تا اولین پست</th><th>خطا</th></tr>{trs}</table></div>")
        return self.page("کانال‌ها", body)

    def alerts(self, msg=""):
        a = self.cfg["alerts"]
        inp = lambda name, val, typ="text": f"<input name='{name}' type='{typ}' value='{e(val)}' size='40'>"
        chk = lambda name, on: f"<input type='checkbox' name='{name}' {'checked' if on else ''}>"
        sec = lambda name, val: f"<input name='{name}' type='password' placeholder='{e(mask(val)) or 'خالی'}' size='40'>"
        body = (f"<div class='card'><b>{e(msg)}</b><h3>هشدار خودکار</h3>" + self.form("/alerts/save",
                f"<p>{chk('enabled', a['enabled'])} فعال &nbsp; حداقل امتیاز {inp('min_score', a['min_score'])} "
                f"&nbsp; فقط مسیرهای ایران {chk('iran_only', a['iran_only'])} &nbsp; سقف هر دور {inp('max_per_cycle', a['max_per_cycle'])}"
                f" &nbsp; ساعت سکوت (تهران) {inp('quiet', '-'.join(map(str, a['quiet_hours'] or [])))}</p>"
                f"<h4>ربات تلگرام</h4>{chk('tg_enabled', a['telegram']['enabled'])} توکن {sec('tg_token', a['telegram']['token'])} "
                f"chat_id {inp('tg_chat', a['telegram']['chat_id'])} پراکسی {inp('tg_proxy', a['telegram'].get('proxy', ''))}"
                f"<h4>ربات بله</h4>{chk('bale_enabled', a['bale']['enabled'])} توکن {sec('bale_token', a['bale']['token'])} "
                f"chat_id {inp('bale_chat', a['bale']['chat_id'])}"
                f"<h4>ایمیل</h4>{chk('mail_enabled', a['email']['enabled'])} سرور {inp('mail_host', a['email']['host'])} "
                f"درگاه {inp('mail_port', a['email']['port'])} کاربر {inp('mail_user', a['email']['user'])} "
                f"رمز {sec('mail_pass', a['email']['password'])} گیرندگان {inp('mail_to', ','.join(a['email']['to']))}"
                f"<h4>وب‌هوک</h4>{chk('wh_enabled', a['webhook']['enabled'])} URL {inp('wh_url', a['webhook']['url'])} "
                f"رمز HMAC {sec('wh_secret', a['webhook']['secret'])}<br><br><button>ذخیره</button>")
                + self.form("/alerts/test", "<button class='ok'>ارسال پیام آزمایشی</button>")
                + "<p class='muted'>رمزهای خالی‌مانده تغییر نمی‌کنند.</p></div>")
        errs = self.store.q("SELECT * FROM alert_errors ORDER BY id DESC LIMIT 10")
        body += "<div class='card'><h4>خطاهای اخیر</h4>" + "<br>".join(f"{e(x['at'])} · {e(x['channel'])}: {e(x['error'])}" for x in errs) + "</div>"
        return self.page("هشدارها", body)

    def forecast(self):
        rows = self.store.q("SELECT * FROM opportunities WHERE kind='forecast' ORDER BY score DESC LIMIT 300")
        return self.page("پیش‌بینی", "<div class='card'><h3>تقاضای احتمالی — «پیش‌بینی»، نه درخواست</h3><table><tr><th></th><th>شرکت</th>"
                         "<th>۳۰ روز</th><th>۹۰ روز</th><th colspan=4>توضیح</th></tr>" + "".join(opp_row(o) for o in rows) + "</table></div>")

    def pairs(self):
        rows = self.store.q("SELECT * FROM review_pairs ORDER BY sim DESC LIMIT 200")
        return self.page("جفت‌ها", "<div class='card'><h3>جفت‌های نامزد ادغام (شباهت ۰٫۶ تا ۰٫۸۵)</h3><table><tr><th>شاهد ۱</th><th>شاهد ۲</th><th>شباهت</th></tr>"
                         + "".join(f"<tr><td>{e(r['a'])}</td><td>{e(r['b'])}</td><td>{fa_num(r['sim'], 2)}</td></tr>" for r in rows) + "</table></div>")

    # ------------------------------------------------------------ عملیات
    def _bg(self, fn, *args):
        with self._lock:
            if self.job["running"]:
                return False
            self.job["running"] = True
            self.stop_event.clear()

        def run():
            try:
                fn(*args)
            except Exception as ex:
                self.job["log"].append(f"خطا: {ex}")
            finally:
                self.job["running"] = False
        threading.Thread(target=run, daemon=True).start()
        return True

    def _collect(self, mode):
        col = TelegramCollector(self.store, self.cfg, api=TelethonAPI(self.cfg), stop_event=self.stop_event)
        for r in col.collect(mode=mode):
            self.job["log"].append(f"{iso(utcnow())} {r.get('channel')}: {r.get('status')} جدید={r.get('new', 0)}")
        st = process(self.store, self.cfg, llm=self.llm, sanctions=self.sanctions, actor="app")
        self.job["log"].append(f"پردازش: {st.get('opportunities')} فرصت")
        run_alerts(self.store, self.cfg)

    def post(self, path, form):
        g = lambda k, d="": (form.get(k) or [d])[0]
        sess = getattr(self._tl, "sess", None)
        from .crm import assign as crm_assign, mark_done, followup as crm_followup, add_note, set_contact
        me = self.user()
        if path == "/assign":
            crm_assign(self.store, g("opp_id"), g("assignee") or me, me)
            return "/opp/" + urllib.parse.quote(g("opp_id"))
        if path == "/done":
            mark_done(self.store, g("opp_id"), me)
            return "/my"
        if path == "/followup":
            crm_followup(self.store, g("opp_id"), from_tehran_local(g("when")), g("note"), me)
            return "/opp/" + urllib.parse.quote(g("opp_id"))
        if path == "/note":
            add_note(self.store, g("opp_id"), g("text"), me)
            return "/opp/" + urllib.parse.quote(g("opp_id"))
        if path == "/contact/save":
            set_contact(self.store, g("key"), me, display_name=g("display_name") or None, role=g("role") or None,
                            owner=g("owner") or None, blocked=int(g("blocked") == "1"), block_reason=g("block_reason") or None,
                            notes=g("notes") or None)
            process(self.store, self.cfg, rescore_only=True, sanctions=self.sanctions, actor=me)
            return "/contact?k=" + urllib.parse.quote(g("key"))
        if path == "/ocr/submit":
            from .ocr import submit_review, KEYS
            submit_review(self.store, self.cfg, g("evidence_id"), {k: g(k) for k in KEYS}, me)
            process(self.store, self.cfg, sanctions=self.sanctions, actor=me)
            return "/ocr"
        if path == "/bot/code":
            from .bot import make_code
            code = make_code(self.store, me)
            return "/my?code=" + code
        if path == "/subs/add":
            from .digest import add_sub
            sp = lambda k: [x.strip() for x in g(k).replace("،", ",").split(",") if x.strip()]
            flt = {"international_only": g("intl") == "1", "min_score": float(g("min_score") or 0)}
            if sp("dest"):
                flt["dest_countries"] = [x.upper() for x in sp("dest")]
            if sp("borders"):
                flt["borders"] = sp("borders")
            if sp("vehicles"):
                flt["vehicles"] = sp("vehicles")
            if g("reefer") == "1":
                flt["reefer"] = True
            if g("domestic") == "1":
                flt.update({"scope": "domestic", "international_only": False})
            if sp("onames"):
                flt["origin_names"] = sp("onames")
            if sp("dnames"):
                flt["dest_names"] = sp("dnames")
            add_sub(self.store, me, g("name") or "اشتراک", flt, g("target", "none"), g("chat_id") or None)
            return "/subs"
        if path in ("/subs/toggle", "/subs/run"):
            from .digest import subs as _subs, build
            sid = int(g("id") or 0)
            s0 = next((x for x in _subs(self.store) if x["id"] == sid), None)
            sess = getattr(self._tl, "sess", None)
            if not s0 or (sess and s0["owner"] != me and sess["role"] != "admin"):
                raise ValueError("اشتراک پیدا نشد")
            if path == "/subs/toggle":
                self.store.x("UPDATE subscriptions SET active=1-active WHERE id=?", (sid,))
                return "/subs"
            r = build(self.store, self.cfg, s0, mark=False, since_hours=72)
            return ("/download?f=" + urllib.parse.quote(os.path.basename(r["file"]))) if r["file"] else "/subs"
        if path == "/users/add" and self.auth:
            self.auth.add_user(g("username"), g("password"), g("role", "reviewer"), actor=sess["username"])
            return "/users"
        if path == "/users/active" and self.auth:
            self.auth.set_active(g("username"), g("active") == "1", actor=sess["username"])
            return "/users"
        if path == "/label":
            sess = getattr(self._tl, "sess", None)
            who = sess["username"] if sess else (g("reviewer") or "reviewer")
            apply_label(self.store, g("opp_id"), g("label"), who, g("notes"))
            process(self.store, self.cfg, rescore_only=True, sanctions=self.sanctions, actor="app")
            run_alerts(self.store, self.cfg)
            return "/opp/" + urllib.parse.quote(g("opp_id"))
        if path in ("/process", "/rescore"):
            process(self.store, self.cfg, rescore_only=path == "/rescore", llm=self.llm, sanctions=self.sanctions, actor="app")
            run_alerts(self.store, self.cfg)
            return "/"
        if path == "/channels/add":
            TelegramCollector(self.store, self.cfg).add([x for x in g("refs").splitlines() if x.strip()])
            return "/channels"
        if path == "/channels/collect":
            self._bg(self._collect, "full" if g("mode") == "full" else "update")
            return "/channels"
        if path == "/channels/stop":
            self.stop_event.set()
            return "/channels"
        if path == "/export":
            name = f"telegram_{utcnow().strftime('%Y%m%d_%H%M%S')}.xlsx"
            export_excel(self.store, os.path.join(self.cfg["paths"]["exports"], name))
            return "/download?f=" + name
        if path == "/alerts/save":
            a = self.cfg["alerts"]
            on = lambda k: k in form
            patch = {"alerts": {"enabled": on("enabled"), "min_score": float(g("min_score", a["min_score"])),
                                "iran_only": on("iran_only"), "max_per_cycle": int(g("max_per_cycle", a["max_per_cycle"])),
                                "quiet_hours": [int(x) for x in g("quiet").split("-") if x.strip().isdigit()][:2],
                                "telegram": {"enabled": on("tg_enabled"), "chat_id": g("tg_chat"), "proxy": g("tg_proxy")},
                                "bale": {"enabled": on("bale_enabled"), "chat_id": g("bale_chat")},
                                "email": {"enabled": on("mail_enabled"), "host": g("mail_host"), "port": int(g("mail_port", "587")),
                                          "user": g("mail_user"), "to": [x.strip() for x in g("mail_to").split(",") if x.strip()]},
                                "webhook": {"enabled": on("wh_enabled"), "url": g("wh_url")}}}
            for fld, (grp, key) in {"tg_token": ("telegram", "token"), "bale_token": ("bale", "token"),
                                    "mail_pass": ("email", "password"), "wh_secret": ("webhook", "secret")}.items():
                if g(fld):
                    patch["alerts"][grp][key] = g(fld)
            self.cfg = save_settings(self.cfg, patch)
            self.store.audit("app", "alerts_settings", {"enabled": patch["alerts"]["enabled"]})
            return "/alerts?msg=saved"
        if path == "/alerts/test":
            res = []
            for s in senders_from_cfg(self.cfg):
                try:
                    s.send("پیام آزمایشی FreightMVP ✅")
                    if hasattr(s, "flush"):
                        s.flush()
                    res.append(f"{s.name}: موفق")
                except AlertError as ex:
                    res.append(f"{s.name}: {ex}")
            return "/alerts?msg=" + urllib.parse.quote(" | ".join(res) or "هیچ کانالی فعال نیست")
        return None

    # ------------------------------------------------------------ سرور
    def handler(self):
        app = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _host_ok(self):
                h = (self.headers.get("Host") or "").split(":")[0]
                return h in app.allowed_hosts

            def _cookie(self, name):
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == name:
                        return v
                return None

            def _ip(self):
                return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

            def _auth(self, need="viewer"):
                """None = مجاز؛ در غیر این صورت پاسخ ارسال‌شده (ورود یا ۴۰۳)."""
                app._tl.sess = None
                if not app.auth:
                    return None
                s = app.auth.session(self._cookie("fmvp_sid"))
                if not s:
                    self.send_response(303)
                    self.send_header("Location", "/login")
                    self.end_headers()
                    return True
                app._tl.sess = s
                if not app.auth.allowed(s["role"], need):
                    self._send(403, app.page("دسترسی", "<div class='card'>این عمل برای نقش شما مجاز نیست.</div>"))
                    return True
                return None

            def _redirect(self, loc, cookie=None):
                self.send_response(303)
                self.send_header("Location", loc)
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()

            def _send(self, code, body="", ctype="text/html; charset=utf-8", extra=None):
                data = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                if "Cache-Control" not in (extra or {}):
                    self.send_header("Cache-Control", "no-store")
                if (app.cfg.get("web") or {}).get("secure_cookie"):
                    self.send_header("Strict-Transport-Security", "max-age=31536000")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, "forbidden host")
                u = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(u.query)
                if u.path == "/login" and app.auth:
                    return self._send(200, app.login_page())
                if u.path == "/metrics" and app.auth:
                    mt = (app.cfg.get("web") or {}).get("metrics_token") or ""
                    if mt and hmac.compare_digest(self.headers.get("Authorization") or "", "Bearer " + mt):
                        return self._send(200, prometheus(app.store, app.cfg), "text/plain; version=0.0.4; charset=utf-8")
                from .auth import GET_ROLE
                if self._auth(GET_ROLE.get(u.path, "viewer")):
                    return
                try:
                    if u.path == "/my":
                        pg = app.my_page((qs.get("show") or ["mine"])[0], (qs.get("scope") or ["demand"])[0])
                        code = (qs.get("code") or [""])[0]
                        if code.isdigit():
                            pg = pg.replace("<main>", "<main><div class='card' style='font-size:1.3em'>کد اتصال بات (۱۰ دقیقه): "
                                            f"<b>/link {e(code)}</b> — همین را در گفتوگوی خصوصی با بات بفرستید.</div>", 1)
                        return self._send(200, pg)
                    if u.path == "/ocr":
                        return self._send(200, app.ocr_page())
                    if u.path == "/domestic":
                        return self._send(200, app.domestic_page(qs))
                    if u.path == "/img":
                        from .ocr import image_bytes
                        sha = (qs.get("sha") or [""])[0]
                        data = image_bytes(app.store, sha) if re.fullmatch(r"[0-9a-f]{64}", sha) else None
                        return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=86400"}) if data \
                            else self._send(404, "not found")
                    if u.path == "/contacts":
                        return self._send(200, app.contacts_page(bool((qs.get("upcoming") or [""])[0])))
                    if u.path == "/contact":
                        pg = app.contact_page((qs.get("k") or [""])[0])
                        return self._send(200, pg) if pg else self._send(404, "not found")
                    if u.path == "/subs":
                        return self._send(200, app.subs_page())
                    if u.path == "/lanes":
                        return self._send(200, app.lanes_page())
                    if u.path == "/yield":
                        return self._send(200, app.yield_page())
                    if u.path == "/users" and app.auth:
                        return self._send(200, app.users_page())
                    if u.path == "/":
                        return self._send(200, app.dashboard((qs.get("route") or ["direct"])[0]))
                    if u.path.startswith("/opp/"):
                        p = app.opp(urllib.parse.unquote(u.path[5:]))
                        return self._send(200, p) if p else self._send(404, "not found")
                    if u.path == "/channels":
                        return self._send(200, app.channels())
                    if u.path == "/alerts":
                        return self._send(200, app.alerts({"saved": "ذخیره شد"}.get((qs.get("msg") or [""])[0],
                                                                                   (qs.get("msg") or [""])[0])))
                    if u.path == "/forecast":
                        return self._send(200, app.forecast())
                    if u.path == "/metrics":      # برای Prometheus/Grafana (بخش ۱۳-۱)
                        return self._send(200, prometheus(app.store, app.cfg), "text/plain; version=0.0.4; charset=utf-8")
                    if u.path == "/kpi":
                        return self._send(200, app.page("شاخص‌ها", metrics_html(all_metrics(app.store, app.cfg))))
                    if u.path == "/pairs":
                        return self._send(200, app.pairs())
                    if u.path == "/download":
                        name = os.path.basename((qs.get("f") or [""])[0])
                        p = os.path.join(app.cfg["paths"]["exports"], name)
                        if name and os.path.isfile(p):
                            with open(p, "rb") as fh:
                                return self._send(200, fh.read(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                                  {"Content-Disposition": f"attachment; filename={name}"})
                        return self._send(404, "not found")
                    return self._send(404, "not found")
                except Exception as ex:
                    return self._send(500, app.page("خطا", f"<div class='card'>{e(ex)}</div>"))

            def do_POST(self):
                if not self._host_ok():
                    return self._send(403, "forbidden host")
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlsplit(origin).hostname not in {h.strip("[]") for h in app.allowed_hosts}:
                    return self._send(403, "forbidden origin")
                n = min(int(self.headers.get("Content-Length") or 0), 1_000_000)
                form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
                path = urllib.parse.urlsplit(self.path).path
                sec = "; Secure" if (app.cfg.get("web") or {}).get("secure_cookie") else ""
                if app.auth and path == "/login":
                    sid, info = app.auth.login((form.get("username") or [""])[0], (form.get("password") or [""])[0],
                                               self._ip())
                    if not sid:
                        return self._send(401, app.login_page(info))
                    return self._redirect("/", f"fmvp_sid={sid}; HttpOnly; SameSite=Strict; Path=/{sec}")
                from .auth import POST_ROLE
                if self._auth(POST_ROLE.get(path, "admin")):
                    return
                tok = (form.get("token") or [""])[0]
                if not hmac.compare_digest(tok, app.csrf()):
                    return self._send(403, "توکن نامعتبر")
                if app.auth and path == "/logout":
                    app.auth.logout(self._cookie("fmvp_sid"))
                    return self._redirect("/login", f"fmvp_sid=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/{sec}")
                try:
                    loc = app.post(path, form)
                except Exception as ex:
                    return self._send(400, app.page("خطا", f"<div class='card'>{e(ex)}</div>"))
                if not loc:
                    return self._send(404, "not found")
                self.send_response(303)
                self.send_header("Location", loc)
                self.end_headers()
        return H

    def _ticker(self):
        """هر ۵ دقیقه: پردازش + هشدار (اگر هشدار روشن باشد)."""
        while not self._tick_stop.wait(max(60, 60 * int(self.cfg["alerts"].get("interval_min", 5)))):
            if self.cfg["alerts"].get("enabled") and not self.job["running"]:
                try:
                    process(self.store, self.cfg, sanctions=self.sanctions, actor="ticker")
                    run_alerts(self.store, self.cfg)
                except Exception as ex:
                    self.job["log"].append(f"ticker: {ex}")
            if (self.cfg.get("digest") or {}).get("enabled", True):
                try:
                    from .digest import run_digests
                    run_digests(self.store, self.cfg)
                except Exception as ex:
                    self.job["log"].append(f"ticker: {ex}")

    def start(self, block=True):
        self.server = ThreadingHTTPServer((self.host, self.port), self.handler())
        self.port = self.server.server_address[1]
        self._tick_stop = threading.Event()
        threading.Thread(target=self._ticker, daemon=True).start()
        if (self.cfg.get("bot") or {}).get("enabled"):
            from .bot import run_bots
            threading.Thread(target=lambda: run_bots(self.store, self.cfg, stop=self._tick_stop), daemon=True).start()
        if block:
            print(f"برنامه آماده است: http://{self.host}:{self.port}/  (برای توقف Ctrl+C)")
            try:
                self.server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                self._tick_stop.set()
                self.server.server_close()
        else:
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def shutdown(self):
        if self.server:
            self._tick_stop.set()
            self.server.shutdown()
            self.server.server_close()


def loadboard_rows(f):
    """ردیف‌های افزوده v2.6 در صفحه فرصت: مسیر متنی، مرز/پلمپ، خودرو، تکرار/فوریت، دانشنامه کالا و پرسش‌های تماس."""
    out = []
    rt = fv(f, "route_text")
    if rt:
        out.append(("مسیر (نام خارج از فرهنگ‌نامه)", (rt.get("origin") or "؟") + " ← " + (rt.get("destination") or "؟")
                    + " (داخلی فرض شد)"))
    b = fv(f, "customs_or_border")
    if b:
        out.append(("مرز خروج", b.get("name")))
    sl = fv(f, "customs_seal")
    if sl:
        out.append(("پلمپ گمرکی", ("فک پلمپ " if sl.get("kind") == "unseal" else "پلمپ ") + (sl.get("name") or "")))
    v = fv(f, "vehicle")
    if v:
        out.append(("خودرو درخواستی", v.get("label", "") + (" یخچال‌دار" if v.get("reefer") else "")
                    + (" · " + str(v["count"]) + " دستگاه" + (" (باقی‌مانده)" if v.get("remaining") else "") if v.get("count") else "")))
    tags = [x for x, k in (("تکرارشونده (هر روز)", "recurring"),) if fv(f, k)]
    if fv(f, "urgency"):
        tags.append("فوریت: " + str(fv(f, "urgency")))
    r = fv(f, "rate_hint")
    if r:
        tags.append("کرایه " + (r.get("currency") or r.get("quality") or ""))
    if tags:
        out.append(("نشانه‌ها", "، ".join(tags)))
    cp = fv(f, "cargo_profile")
    if cp:
        haz = {"yes": "کالای خطرناک", "conditional": "خطرناک مشروط", "no": "غیرخطرناک"}.get(cp.get("hazardous"), "")
        out.append(("دانشنامه کالا", cp.get("name", "") + " · " + haz + (" · UN " + cp["un"] if cp.get("un") not in (None, "", "—") else "")
                    + " · کاربری: " + (cp.get("main_use") or "") + "/" + (cp.get("subtype") or "")))
        if cp.get("vehicle_conflict"):
            out.append(("هشدار سازگاری", cp["vehicle_conflict"]))
        if cp.get("documents"):
            out.append(("مدارک لازم", cp["documents"]))
        qs = cp.get("questions") or []
        if qs:
            out.append(("پرسش‌های تماس", " | ".join(("⛔ " if "مسدود" in (q.get("priority") or "") else "") + q["ask"] for q in qs[:6])))
    return "".join(f"<tr><th>{e(a)}</th><td>{e(b)}</td></tr>" for a, b in out)


def json_short(d):
    import json as _j
    return _j.dumps(d, ensure_ascii=False)[:200] if d else ""


def from_tehran_local(v):
    """«2026-12-17T10:30» از فرم مرورگر (ساعت تهران) → ISO با منطقه تهران."""
    from datetime import datetime
    from .util import TEHRAN
    try:
        return datetime.strptime(v.strip()[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=TEHRAN).isoformat()
    except (ValueError, AttributeError):
        raise ValueError("زمان پیگیری نامعتبر است")
