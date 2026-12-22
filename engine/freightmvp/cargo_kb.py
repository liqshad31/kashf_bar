"""دانشنامه کالا و کاربری حمل (v2.6) — از «load_demand_sample_test_002.xlsx» مخزن kashf_doc.

۴۵ کالای پرتکرار حمل جاده‌ای ایران با: ماهیت فیزیکی، خطرناک بودن، شماره UN، کلاس ADR، کد Kemler،
کد مخزن و تونل، کاربری اصلی/زیرنوع، تجهیزات، مدارک و مجوزها، محدودیت مسیر و پرسش‌های تکمیلی (Q01..Q36).

کاربرد عملیاتی:
  ۱) پرچم «کالای خطرناک» و الزامات (SDS، پلاک نارنجی، مجوز) روی فرصت؛
  ۲) سازگاری نوع خودروی درخواستی با کاربری‌های مجاز کالا (مثلاً متانول با «کفی» ناسازگار است)؛
  ۳) فهرست پرسش‌های مسدودکننده برای تماس تأیید (پروتکل تماس بخش ۱۰).
مقادیر این دانشنامه «پیشنهاد اولیه، نیازمند تأیید کارشناس» است و در امتیاز P دخالت داده نمی‌شود؛
فقط اطلاعات عملیاتی و هشدار می‌سازد. ایران عضو ADR نیست؛ داده ADR برای مسیر بین‌المللی معتبر است.
"""
import csv
import os
import re

from .normalize import normalize, norm_text, kw

_HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "."
DEFAULT_DIRS = ("data", os.path.join(_HERE, "..", "data"))

# نوع خودرو (loadboard) → کاربری در دانشنامه
VEH_USE = {"tanker": "تانکری", "bulk_tanker": "سیلو", "tent": "چادری", "flatbed": "کفی", "lowbed": "کفی",
           "dump": "کمپرسی", "sideloader": "چادری", "dropside": "کفی"}


def _find(name, dirs=None):
    env = os.environ.get("FREIGHTMVP_DATA")
    for d in ([env] if env else []) + list(dirs or DEFAULT_DIRS):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


class CargoKB:
    def __init__(self, rows=None, questions=None):
        self.items, self.questions = [], {}
        self._names = []
        for r in rows or []:
            name = (r.get("نام استاندارد کالا") or "").strip()
            if not name:
                continue
            syn = [s.strip() for s in re.split(r"[،,;]", r.get("نامهای مترادف") or "") if s.strip()]
            item = {"name": name, "synonyms": syn,
                    "physical": r.get("ماهیت فیزیکی", ""),
                    "hazardous_text": r.get("کالای خطرناک", ""),
                    "hazardous": (r.get("خطرناک (خلاصه)") or r.get("کالای خطرناک") or "").strip()[:5],
                    "un": r.get("شماره UN", ""), "adr_class": r.get("کلاس ADR و گروه بستهبندی", ""),
                    "kemler": r.get("شماره شناسایی خطر (Kemler)", ""), "tank_code": r.get("کد مخزن ADR", ""),
                    "tunnel": r.get("کد محدودیت تونل", ""), "main_use": r.get("کاربری اصلی", ""),
                    "subtype": r.get("زیرنوع کاربری", ""), "suggested": r.get("کاربری پیشنهادی طبق گزارش", ""),
                    "alternatives": r.get("کاربریهای جایگزین", ""), "tech": r.get("مشخصات فنی لازم", ""),
                    "equipment": r.get("تجهیزات", ""), "documents": r.get("اسناد و مجوزها", ""),
                    "route_limits": r.get("محدودیتها و مقررات مسیر", ""),
                    "allowed_uses": [u.strip() for u in re.split(r"[،,]", r.get("کاربریهای اصلی مجاز") or "") if u.strip()],
                    "question_ids": re.findall(r"Q\d{2}", r.get("پرسشهای تکمیلی") or ""),
                    "doc_level": r.get("سطح مستندسازی", ""), "status": r.get("وضعیت", "")}
            self.items.append(item)
            for nm in [name] + syn:
                base = norm_text(nm)
                if len(base) >= 3:
                    self._names.append((base, len(self.items) - 1))
        for q in questions or []:
            qid = (q.get("شناسه") or "").strip()
            if qid:
                self.questions[qid] = {"id": qid, "scope": q.get("کالا یا گروه", ""), "question": q.get("پرسش", ""),
                                       "ask": q.get("متن نمونه برای ارسال", ""), "effect": q.get("پاسخهای ممکن و اثر بر تشخیص", ""),
                                       "priority": q.get("اولویت", ""), "audience": q.get("مخاطب", ""),
                                       "field": q.get("فیلد مرتبط در آگهی", "")}
        pats = sorted({b for b, _ in self._names}, key=len, reverse=True)
        self._re = re.compile(r"(?<!\w)(?:" + "|".join(kw(p) for p in pats) + r")(?!\w)", re.I) if pats else None
        self._idx = {b.lower(): i for b, i in self._names}

    @classmethod
    def load(cls, dirs=None):
        rows, qs = [], []
        p = _find("commodity_kb.csv", dirs)
        if p:
            with open(p, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
        p = _find("cargo_questions.csv", dirs)
        if p:
            with open(p, encoding="utf-8-sig", newline="") as f:
                qs = list(csv.DictReader(f))
        return cls(rows, qs)

    def match(self, norm: str):
        if not self._re:
            return None
        m = self._re.search(norm)
        if not m:
            return None
        i = self._idx.get(m.group(0).lower())
        if i is None:
            i = next((j for b, j in self._names if b.lower() == m.group(0).lower()), None)
        return None if i is None else (self.items[i], m.start(), m.end())

    def enrich(self, raw: str, fields: dict) -> dict:
        """فیلد cargo_profile (با بازه متن) + هشدار ناسازگاری خودرو + پرسش‌های تکمیلی."""
        n = normalize(raw or "")
        hit = self.match(n.text)
        if not hit:
            return fields
        it, s, e = hit
        rs = n.raw_span(s, e)
        if not rs:
            return fields
        haz = it["hazardous"]
        prof = {"name": it["name"], "hazardous": "yes" if haz.startswith("بله") else ("conditional" if haz.startswith("مشروط")
                                                                                        else "no"),
                "un": it["un"], "adr_class": it["adr_class"], "kemler": it["kemler"], "tank_code": it["tank_code"],
                "tunnel": it["tunnel"], "main_use": it["main_use"], "subtype": it["subtype"],
                "allowed_uses": it["allowed_uses"], "equipment": it["equipment"], "documents": it["documents"],
                "route_limits": it["route_limits"], "kb_status": it["status"] or "نیازمند تأیید کارشناس"}
        veh = ((fields.get("vehicle") or {}).get("value") or {})
        want = VEH_USE.get(veh.get("type"))
        if veh.get("reefer"):
            want = "یخچالی"
        if want and it["allowed_uses"] and want not in it["allowed_uses"]:
            prof["vehicle_conflict"] = "کاربری درخواستی «" + want + "» در کاربری‌های مجاز این کالا (" + \
                                       "، ".join(it["allowed_uses"]) + ") نیست"
        qs = [self.questions[q] for q in it["question_ids"] if q in self.questions]
        prof["questions"] = [{"id": q["id"], "ask": q["ask"] or q["question"], "priority": q["priority"]} for q in qs]
        prof["blocking"] = [q["id"] for q in qs if "مسدود" in (q["priority"] or "")]
        F = dict(fields)
        F["cargo_profile"] = {"value": prof, "span": list(rs), "src": "cargo_kb", "conf": 0.8}
        return F


_KB = None


def kb():
    global _KB
    if _KB is None:
        _KB = CargoKB.load()
    return _KB
