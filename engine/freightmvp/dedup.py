"""بخش ۷: حذف تکرار و ادغام شواهد + شمارش شواهد مستقل.

۱) تکرار دقیق: SHA-256 متن نرمال  ۲) تکرار تقریبی: SimHash ۶۴ بیتی (همینگ ≤ ۳) با بلوک‌بندی ۴ باند ۱۶ بیتی
۳) تطبیق فیلدی وزن‌دار  ۴) خوشه‌بندی Union-Find؛ هر خوشه = یک فرصت.
"""
import hashlib
import re
from collections import defaultdict

from .util import parse_iso, sha256_hex


class UnionFind:
    def __init__(self, items=()):
        self.p = {i: i for i in items}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)

    def groups(self):
        g = defaultdict(list)
        for x in self.p:
            g[self.find(x)].append(x)
        return list(g.values())


def simhash(text: str, bits: int = 64) -> int:
    toks = re.findall(r"\w+", text or "")
    if not toks:
        return 0
    shingles = [" ".join(toks[i:i + 3]) for i in range(max(1, len(toks) - 2))]
    v = [0] * bits
    for sh in shingles:
        h = int.from_bytes(hashlib.blake2b(sh.encode("utf-8"), digest_size=8).digest(), "big")
        for i in range(bits):
            v[i] += 1 if (h >> i) & 1 else -1
    return sum(1 << i for i in range(bits) if v[i] > 0)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _f(ev, name, key=None):
    v = (ev.get("fields") or {}).get(name, {}).get("value")
    if key and isinstance(v, dict):
        return v.get(key)
    return v


def field_sim(a: dict, b: dict) -> float:
    """sim = 0.25 route + 0.25 commodity + 0.20 quantity + 0.15 date + 0.15 contact"""
    oa, ob = _f(a, "origin", "code"), _f(b, "origin", "code")
    da, db = _f(a, "destination", "code"), _f(b, "destination", "code")
    m = int(bool(oa) and oa == ob) + int(bool(da) and da == db)
    route = 1.0 if m == 2 else (0.5 if m == 1 else 0.0)
    ca, cb = _f(a, "commodity", "key"), _f(b, "commodity", "key")
    commodity = 1.0 if ca and ca == cb else 0.0
    qa, qb = _f(a, "quantity", "tons"), _f(b, "quantity", "tons")
    quantity = 1.0 if qa and qb and abs(qa - qb) / max(qa, qb) <= 0.10 else 0.0
    ta = parse_iso(_f(a, "ready_date") or a.get("published_at"))
    tb = parse_iso(_f(b, "ready_date") or b.get("published_at"))
    date = 1.0 if ta and tb and abs((ta - tb).total_seconds()) <= 3 * 86400 else 0.0
    pa = set((_f(a, "contact") or {}).get("phones", [])) | set((_f(a, "contact") or {}).get("emails", []))
    pb = set((_f(b, "contact") or {}).get("phones", [])) | set((_f(b, "contact") or {}).get("emails", []))
    contact = 1.0 if pa & pb else 0.0
    return round(0.25 * route + 0.25 * commodity + 0.20 * quantity + 0.15 * date + 0.15 * contact, 4)


def cluster(evidences: list, merge: float = 0.85, candidate: float = 0.60, max_hamming: int = 3):
    """evidences: [{evidence_id, norm_text, fields, published_at, simhash?, ...}]
    خروجی: (لیست خوشه‌ها به‌صورت لیست evidence_id، جفت‌های نامزد بررسی [(a, b, sim)])"""
    by_id = {e["evidence_id"]: e for e in evidences}
    uf = UnionFind(by_id)
    ref = {e["evidence_id"]: _f(e, "platform_ref") for e in evidences}

    def apart(a, b):      # v2.6.3: دو بار با شناسه متفاوت یک سامانه هرگز یکی نیستند (قالب یکسان، شهر/بار متفاوت)
        return ref[a] and ref[b] and ref[a] != ref[b]
    byref = defaultdict(list)
    for eid, r in ref.items():
        if r:
            byref[r].append(eid)
    for ids in byref.values():
        for x in ids[1:]:
            uf.union(ids[0], x)
    # ۱) تکرار دقیق
    exact = defaultdict(list)
    for e in evidences:
        exact[sha256_hex(e.get("norm_text") or "")].append(e["evidence_id"])
    for ids in exact.values():
        for x in ids[1:]:
            if not apart(ids[0], x):
                uf.union(ids[0], x)
    # ۲) SimHash با بلوک‌بندی (اصل لانه کبوتری: همینگ ≤۳ ⇒ دست‌کم یک باند از ۴ باند یکسان)
    sh = {e["evidence_id"]: (e.get("simhash") if e.get("simhash") is not None else simhash(e.get("norm_text")))
          for e in evidences}
    bands = defaultdict(list)
    for eid, h in sh.items():
        if h:
            for bnd in range(4):
                bands[(bnd, (h >> (16 * bnd)) & 0xFFFF)].append(eid)
    for ids in bands.values():
        ids = [x for x in ids if not ref[x]]          # بارهای سامانهای فقط با شناسه ادغام میشوند
        if len(ids) > 400:                            # باند بسیار شلوغ (قالب ثابت) → فقط همسایههای زمانی نزدیک
            ids.sort(key=lambda x: by_id[x].get("published_at") or "")
            pairs = ((ids[i], ids[j]) for i in range(len(ids)) for j in range(i + 1, min(len(ids), i + 50)))
        else:
            pairs = ((ids[i], ids[j]) for i in range(len(ids)) for j in range(i + 1, len(ids)))
        for a, b in pairs:
            if hamming(sh[a], sh[b]) <= max_hamming:
                uf.union(a, b)
    # ۳) تطبیق فیلدی؛ بلوک‌بندی روی مسیر و شماره تماس
    blocks = defaultdict(set)
    for e in evidences:
        if ref[e["evidence_id"]]:
            continue
        o, d = _f(e, "origin", "code"), _f(e, "destination", "code")
        if o or d:
            blocks[("r", o, d)].add(e["evidence_id"])
        for p in (_f(e, "contact") or {}).get("phones", []):
            blocks[("p", p)].add(e["evidence_id"])
    cands, seen = [], set()
    for ids in blocks.values():
        ids = sorted(ids)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = ids[i], ids[j]
                if (a, b) in seen or apart(a, b):
                    continue
                seen.add((a, b))
                s = field_sim(by_id[a], by_id[b])
                if s >= merge:
                    uf.union(a, b)
                elif s >= candidate:
                    cands.append((a, b, s))
    groups = [sorted(g) for g in uf.groups()]
    cands = [(a, b, s) for a, b, s in cands if uf.find(a) != uf.find(b)]
    return sorted(groups, key=lambda g: g[0]), cands


def independent_count(evs: list) -> tuple:
    """بخش ۷-۲: شواهد با منشأ یکسان (بازارسال، شماره تماس، کانال/منتشرکننده، متن کپی‌شده) یک «خوشه منشأ» هستند.
    یک آگهی در پیام‌رسان و همان بار در سامانه رسمی دو شاهد مستقل‌اند → فضای نام کلیدها به تفکیک نوع منبع."""
    uf = UnionFind([e["evidence_id"] for e in evs])
    owner = {}
    for e in evs:
        ns = "msg" if e.get("tier") in ("C", "D", None) else "official"
        keys = []
        meta = e.get("meta") or {}
        if meta.get("forwarded_from"):
            keys.append(("fwd", re.sub(r"\W", "", str(meta["forwarded_from"]).lower())))
        for p in (_f(e, "contact") or {}).get("phones", []):
            keys.append(("ph", p))
        if e.get("publisher_id"):
            keys.append(("pub", e["publisher_id"]))
        keys.append(("txt", sha256_hex(e.get("norm_text") or "")))
        for k in keys:
            k = (ns,) + k
            if k in owner:
                uf.union(owner[k], e["evidence_id"])
            else:
                owner[k] = e["evidence_id"]
    groups = uf.groups()
    return len(groups), groups
