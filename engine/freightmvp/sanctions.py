"""غربال تحریم (بخش ۸ و ۱۵-۳): OFAC SDN (CSV) و فهرست تلفیقی سازمان ملل (XML).

فقط نام‌های لاتین تطبیق داده می‌شوند. نتیجه «clear» یعنی «تطبیقی پیدا نشد»، نه «تأیید انطباق».
"""
import csv
import re
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher

LEGAL = re.compile(r"\b(co|corp|corporation|company|ltd|limited|llc|inc|jsc|pjsc|fze|fzco|gmbh|group|trading|"
                   r"the|and|of|sa|ag|plc|llp|ooo)\b")


def _norm(name: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    s = LEGAL.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


class SanctionsList:
    def __init__(self):
        self.entries = []          # (norm, original, list_name, uid)
        self.index = {}

    def add(self, name, list_name, uid=""):
        n = _norm(name)
        if len(n) < 3:
            return
        self.entries.append((n, name, list_name, uid))
        for key in self._keys(n):
            self.index.setdefault(key, []).append(len(self.entries) - 1)

    @staticmethod
    def _keys(n):
        """کلید بلوک‌بندی: پیشوند ۴ حرفی هر توکن (برای یافتن املاهای نزدیک مثل Acmee ↔ Acme)."""
        return {tok[:4] for tok in n.split() if len(tok) >= 3}

    def load_ofac_sdn_csv(self, path, alt_path=None):
        with open(path, encoding="latin-1", newline="") as f:
            for row in csv.reader(f):
                if len(row) > 1 and row[1] and row[1] != "-0-":
                    self.add(row[1], "OFAC-SDN", row[0])
        if alt_path:
            with open(alt_path, encoding="latin-1", newline="") as f:
                for row in csv.reader(f):
                    if len(row) > 3 and row[3] and row[3] != "-0-":
                        self.add(row[3], "OFAC-ALT", row[0])
        return self

    def load_un_xml(self, path):
        root = ET.parse(path).getroot()
        for node in root.iter():
            if node.tag in ("INDIVIDUAL", "ENTITY"):
                uid = (node.findtext("DATAID") or "").strip()
                parts = [(node.findtext(t) or "").strip() for t in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")]
                full = " ".join(p for p in parts if p)
                if full:
                    self.add(full, "UN", uid)
                for al in node.iter():
                    if al.tag == "ALIAS_NAME" and (al.text or "").strip():
                        self.add(al.text.strip(), "UN-ALIAS", uid)
        return self

    def screen(self, names, review_threshold=0.88) -> dict:
        matches, result = [], "clear"
        for nm in names or []:
            if not nm or not re.search(r"[A-Za-z]", nm):
                continue
            q = _norm(nm)
            if len(q) < 3:
                continue
            cand = set()
            for key in self._keys(q):
                cand.update(self.index.get(key, []))
            for i in cand:
                n, orig, lst, uid = self.entries[i]
                if n == q or set(n.split()) == set(q.split()):
                    matches.append({"query": nm, "match": orig, "list": lst, "uid": uid, "score": 1.0})
                    result = "blocked"
                else:
                    s = SequenceMatcher(None, n, q).ratio()
                    if s >= review_threshold:
                        matches.append({"query": nm, "match": orig, "list": lst, "uid": uid, "score": round(s, 3)})
                        if result == "clear":
                            result = "needs_review"
        return {"result": result, "matches": matches[:20]}


def screen_opportunity(sl, fields: dict, cfg: dict) -> dict:
    """غربال طرف‌ها (نام لاتین) + کالا و مقصدِ نیازمند بررسی حقوقی."""
    names = []
    iss = (fields.get("issuer_name") or {}).get("value")
    if iss:
        names.append(iss)
    out = sl.screen(names) if sl else {"result": "clear", "matches": []}
    sc = cfg.get("sanctions", {})
    reasons = []
    for side in ("origin", "destination"):
        c = ((fields.get(side) or {}).get("value") or {}).get("country")
        if c and c in sc.get("review_countries", []):
            reasons.append(f"کشور {c} در فهرست بررسی حقوقی")
    com = ((fields.get("commodity") or {}).get("value") or {}).get("key")
    if com and com in sc.get("review_commodities", []):
        reasons.append(f"کالای {com} نیازمند بررسی کنترل صادرات")
    if reasons and out["result"] == "clear":
        out["result"] = "needs_review"
    out["reasons"] = reasons
    out["note"] = "نتیجه clear فقط یعنی تطبیقی در فهرست‌های بارگذاری‌شده پیدا نشد."
    return out
