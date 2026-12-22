"""بخش ۱۸: استخراج با مدل زبانی (OpenAI-compatible، پیشنهاد: سرور داخلی) زیر قانون ضدتوهم سخت‌گیرانه.

- مدل فقط فیلدهایی را پر می‌کند که قواعد پیدا نکرده‌اند؛ در اختلاف، قاعده برنده است.
- هر فیلد باید «نقل‌قول عینی» از متن داشته باشد؛ نقل‌قول نبود ⇒ رد.
- مکان و کالا دوباره از خود نقل‌قول با فرهنگ‌نامه ساخته می‌شوند؛ عدد و کد باید در نقل‌قول باشد.
- پاسخ‌ها با هش درخواست کش می‌شوند؛ نسخه مدل و پرامپت ثبت می‌شود؛ خطا ⇒ ادامه با قواعد.
"""
import json
import re
import urllib.request

from .extract import find_dates, find_phones, RE_EMAIL
from .gazetteer import GAZ
from .normalize import normalize, parse_number, unit_kind, to_tons
from .util import parse_iso, utcnow, iso, sha256_hex

PROMPT_VERSION = "llm-extract-1"
FIELDS = ["origin", "destination", "commodity", "quantity", "mode", "issuer_name", "ready_date", "deadline",
          "packaging", "incoterm"]
SYSTEM = ("You extract freight-request fields from Persian/Arabic/Russian/Turkish/English text. "
          "Return ONLY JSON: {\"fields\": {name: {\"value\": ..., \"quote\": \"exact substring of the text\"}}}. "
          "Use only these field names: " + ", ".join(FIELDS) + ". If a field is not explicitly in the text, omit it. "
          "Never infer numbers (e.g. tonnage from truck counts). quote MUST be copied verbatim from the text.")


class OpenAICompatClient:
    def __init__(self, base_url, model, api_key="", timeout=60, opener=None):
        self.base_url, self.model, self.api_key, self.timeout = base_url.rstrip("/"), model, api_key, timeout
        self.opener = opener or urllib.request.build_opener()

    def complete(self, system, user):
        body = json.dumps({"model": self.model, "temperature": 0, "response_format": {"type": "json_object"},
                           "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(self.base_url + "/chat/completions", data=body, headers=h, method="POST")
        with self.opener.open(req, timeout=self.timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
        return d["choices"][0]["message"]["content"]


def _span_of(raw, quote):
    if not quote:
        return None
    i = raw.find(quote)
    if i >= 0:
        return [i, i + len(quote)]
    n, nq = normalize(raw), normalize(quote).text
    j = n.text.find(nq) if nq else -1
    return list(n.raw_span(j, j + len(nq))) if j >= 0 else None


def validate_llm_field(raw, name, item, published_at=None):
    """مقدار را از روی نقل‌قول بازسازی می‌کند؛ None یعنی رد."""
    if not isinstance(item, dict):
        return None
    sp = _span_of(raw, str(item.get("quote") or ""))
    if not sp:
        return None
    seg = raw[sp[0]:sp[1]]
    nseg = normalize(seg).text
    if name in ("origin", "destination"):
        p = GAZ.lookup_place(seg)
        if not p:
            return None
        val = {"code": p["code"], "country": p["country"], "kind": p["kind"], "text": seg, "name": p["name"],
               "locode_verified": p["locode_verified"]}
    elif name == "commodity":
        c = GAZ.lookup_commodity(seg)
        if not c:
            return None
        val = {"key": c["key"], "name": seg, "hs_prefix": c["hs_prefix"]}
    elif name == "quantity":
        m = re.search(r"(\d+(?:[.,]\d+)*)\s*([^\d\s]+(?:\s[^\d\s]+)?)", nseg)
        if not m:
            return None
        kind = unit_kind(m.group(2)) or unit_kind(m.group(2).split()[0])
        amt = parse_number(m.group(1))
        if not kind or not amt:
            return None
        val = {"amount": amt, "unit": kind, "tons": to_tons(amt, kind)}
    elif name in ("ready_date", "deadline"):
        ds = find_dates(nseg, parse_iso(published_at) or utcnow())
        if not ds:
            return None
        val = ds[0][0].isoformat()
    elif name == "mode":
        v = str(item.get("value") or "").lower()
        if v not in ("road", "rail", "sea", "air", "multimodal"):
            return None
        val = v
    elif name == "incoterm":
        m = re.search(r"(exw|fca|fas|fob|cfr|cif|cpt|cip|dap|dpu|ddp)", nseg)
        if not m:
            return None
        val = m.group(1).upper()
    else:  # issuer_name, packaging: متن خود نقل‌قول
        val = seg.strip()
        if not val:
            return None
    return {"value": val, "span": sp, "src": "llm", "conf": 0.6}


class LLMExtractor:
    def __init__(self, client, model_name="unknown"):
        self.client, self.model_name = client, model_name

    @classmethod
    def from_cfg(cls, cfg):
        c = cfg["llm"]
        return cls(OpenAICompatClient(c["base_url"], c["model"], c.get("api_key", ""), c.get("timeout", 60)), c["model"])

    def raw_call(self, text, store=None):
        key = sha256_hex(f"{self.model_name}|{PROMPT_VERSION}|{text}")
        if store is not None:
            r = store.one("SELECT response FROM llm_cache WHERE req_hash=?", (key,))
            if r:
                return r["response"]
        resp = self.client.complete(SYSTEM, text)
        if store is not None:
            store.x("INSERT OR REPLACE INTO llm_cache VALUES(?,?,?,?,?)", (key, self.model_name, PROMPT_VERSION, resp,
                                                                         iso(utcnow())))
        return resp

    def fill(self, raw, fields, published_at=None, store=None):
        resp = self.raw_call(raw, store)
        try:
            data = json.loads(resp).get("fields", {})
        except (ValueError, AttributeError):
            return fields, ["llm_bad_json"]
        out, rejected = dict(fields), []
        for name, item in (data or {}).items():
            if name not in FIELDS:
                continue
            v = validate_llm_field(raw, name, item, published_at)
            if v is None:
                rejected.append(f"llm:{name}")
                continue
            if name in out:   # قاعده برنده است؛ اختلاف ثبت می‌شود
                if out[name]["value"] != v["value"]:
                    out[name].setdefault("llm_disagree", v["value"])
                continue
            out[name] = v
        return out, rejected
