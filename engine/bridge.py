#!/usr/bin/env python3
"""JSON-lines bridge between the KashfBar dashboard and the FreightMVP engine.

Protocol: one JSON object per line on stdin, one JSON object per line on stdout.
  {"id": 1, "op": "ping"}
  {"id": 2, "op": "analyze", "items": [{"id": "...", "text": "...", "publishedAt": 1700000000000, "title": "", "tier": "C"}]}
The process exits when stdin closes. No third-party dependencies are required;
PyYAML and openpyxl are only imported lazily by unused engine modules.
"""
import json
import os
import sys
import traceback
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
os.environ.setdefault("FREIGHTMVP_DATA", os.path.join(HERE, "data"))

from freightmvp import MODEL_VERSION, RULES_VERSION, VERSION  # noqa: E402
from freightmvp.classify import classify  # noqa: E402
from freightmvp.config import load_config  # noqa: E402
from freightmvp.dedup import simhash  # noqa: E402
from freightmvp.extract import check_fields, extract  # noqa: E402
from freightmvp.loadboard import enrich as loadboard_enrich  # noqa: E402
from freightmvp.score import completeness, freshness, p_valid, value  # noqa: E402
from freightmvp.verify import consistency, issuer_checks, risk_flags  # noqa: E402

CFG = load_config()
ENGINE = {"service": "FreightMVP", "version": VERSION, "rules": RULES_VERSION, "model": MODEL_VERSION}
TAG = "engine"

try:
    from freightmvp.cargo_kb import kb as _cargo_kb

    CARGO = _cargo_kb()
except Exception as error:  # cargo knowledge base is optional
    CARGO = None
    sys.stderr.write(f"[bridge] cargo_kb unavailable: {error}\n")


def _fv(fields, name, default=None):
    entry = fields.get(name)
    if not isinstance(entry, dict):
        return default
    val = entry.get("value")
    return default if val is None else val


def _place(raw):
    if not isinstance(raw, dict):
        return None
    return {
        "code": str(raw.get("code") or ""),
        "name": str(raw.get("name") or ""),
        "country": str(raw.get("country") or ""),
        "kind": str(raw.get("kind") or ""),
        "text": str(raw.get("text") or raw.get("name") or ""),
    }


def _iso_from_ms(ms):
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def analyze(item):
    raw = item.get("text") or ""
    if not raw.strip():
        return {"ok": False, "error": "empty text"}
    published = _iso_from_ms(item.get("publishedAt"))
    tier = item.get("tier") or "C"
    title = item.get("title") or None

    ex = extract(raw, published)
    fields, rejected = check_fields(raw, ex["fields"], published)
    base_cls = classify(ex["norm"], fields, tier, None, title)
    lb = loadboard_enrich(raw, fields, base_cls, tier, item.get("postType"))
    fields = lb["fields"]
    cls = lb["cls"] or base_cls

    cargo_profile = None
    if CARGO is not None:
        try:
            fields = CARGO.enrich(raw, fields)
            profile = _fv(fields, "cargo_profile")
            if isinstance(profile, dict):
                cargo_profile = {
                    "name": str(profile.get("name") or ""),
                    "hazardous": str(profile.get("hazardous") or ""),
                    "usage": str(profile.get("usage") or ""),
                    "questions": [
                        str(q.get("ask") if isinstance(q, dict) else q)
                        for q in (profile.get("questions") or [])
                    ][:5],
                }
        except Exception as error:
            sys.stderr.write(f"[bridge] cargo_kb enrich failed: {error}\n")

    cons = consistency(fields, published)
    flags = [(str(code), str(message)) for code, message in risk_flags(ex["norm"], fields, None, CFG)]
    issuer = issuer_checks(fields, lambda **_: None, False, CFG)
    comp = completeness(fields)
    val = value(fields, CFG)
    prob, _, _ = p_valid(0.5, issuer["V"], 1, comp, cons["score"], len(flags), CFG["weights"])
    mode = _fv(fields, "mode") or "unknown"
    closed = bool(lb.get("closed"))
    fresh = freshness(
        mode,
        published,
        None,
        _fv(fields, "deadline"),
        closed,
        isinstance(_fv(fields, "tender_number"), str),
        CFG["half_life_days"],
    )
    intl = lb.get("intl")
    if intl is None:
        intl = ex.get("international")
    reasons = [str(r) for r in (cls.get("reasons") or [])]
    reasons += [f"پرچم خطر: {message}" for _, message in flags]

    origin = _place(_fv(fields, "origin"))
    destination = _place(_fv(fields, "destination"))
    commodity = _fv(fields, "commodity") or {}
    if not isinstance(commodity, dict):
        commodity = {"name": str(commodity)}
    quantity = _fv(fields, "quantity") or {}
    if not isinstance(quantity, dict):
        quantity = {}
    contact = _fv(fields, "contact") or {}
    phones = [str(p) for p in (contact.get("phones") or [])] if isinstance(contact, dict) else []
    issuer_name = _fv(fields, "issuer_name") or {}
    if not isinstance(issuer_name, dict):
        issuer_name = {"name": str(issuer_name)}
    vehicle = _fv(fields, "vehicle") or {}
    if not isinstance(vehicle, dict):
        vehicle = {}
    equipment = _fv(fields, "equipment") or {}
    if not isinstance(equipment, dict):
        equipment = {}
    container = _fv(fields, "container") or {}
    if not isinstance(container, dict):
        container = {}
    truck_count = _fv(fields, "truck_count") or {}
    if not isinstance(truck_count, dict):
        truck_count = {}
    est = _fv(fields, "quantity_est") or {}
    if not isinstance(est, dict):
        est = {}

    tons = quantity.get("tons")
    if tons is None and est.get("tons") is not None:
        tons = est.get("tons")
    containers = None
    if container.get("count"):
        containers = container.get("count")
    elif quantity.get("unit") == "teu" and quantity.get("amount"):
        containers = quantity.get("amount")

    extracted = {
        "origin": origin["code"] if origin else "",
        "originText": (origin["text"] or origin["name"]) if origin else "",
        "originCountry": origin["country"] if origin else "",
        "destination": destination["code"] if destination else "",
        "destinationText": (destination["text"] or destination["name"]) if destination else "",
        "destinationCountry": destination["country"] if destination else "",
        "commodity": str(commodity.get("key") or commodity.get("name") or ""),
        "commodityText": str(commodity.get("name") or ""),
        "quantityT": float(tons) if isinstance(tons, (int, float)) else None,
        "containers": int(containers) if isinstance(containers, (int, float)) else None,
        "mode": str(_fv(fields, "mode") or ""),
        "incoterm": str(_fv(fields, "incoterm") or ""),
        "hsCode": str(_fv(fields, "hs_code") or ""),
        "phones": phones,
        "international": bool(intl) if intl is not None else False,
        "internationalReason": str(lb.get("intl_reason") or ("کشور مبدأ و مقصد متفاوت است" if intl else "")),
        "issuerName": str(issuer_name.get("name") or ""),
    }
    if vehicle.get("label"):
        extracted["vehicleLabel"] = str(vehicle["label"])
    if equipment.get("type"):
        extracted["equipmentType"] = str(equipment["type"])
    if truck_count.get("count"):
        extracted["truckCount"] = truck_count.get("count")

    engine_score = round(float(prob) * float(fresh) * float(val.get("value") or 0), 4)
    return {
        "ok": True,
        "label": str(cls.get("label") or ""),
        "confidence": float(cls.get("conf") or cls.get("p") or 0),
        "probability": float(cls.get("p") or 0),
        "reasons": reasons,
        "lang": str(ex.get("lang") or ""),
        "ruleConfidence": float(ex.get("rule_conf") or 0),
        "kind": str(lb.get("kind") or ""),
        "closed": closed,
        "segments": int(lb.get("segments_n") or 0),
        "international": bool(intl) if intl is not None else None,
        "internationalReason": extracted["internationalReason"],
        "extracted": extracted,
        "cargo": cargo_profile,
        "riskFlags": [{"code": code, "message": message} for code, message in flags],
        "violations": [str(v) for v in (cons.get("violations") or [])],
        "consistency": float(cons.get("score") or 0),
        "completeness": float(comp),
        "value": float(val.get("value") or 0),
        "pValid": round(float(prob), 4),
        "freshness": round(float(fresh), 4),
        "engineScore": engine_score,
        "simhash": str(simhash(ex["norm"])),
        "rejectedFields": [str(r) for r in rejected],
        "fingerprint": {
            "origin": extracted["origin"],
            "destination": extracted["destination"],
            "commodity": extracted["commodity"],
            "tons": extracted["quantityT"],
        },
        "version": f"{VERSION}/{RULES_VERSION}/{MODEL_VERSION}",
    }


def handle(message):
    op = message.get("op") or "ping"
    if op == "ping":
        return {"ok": True, "engine": ENGINE, "cargo": CARGO is not None}
    if op == "analyze":
        results = {}
        errors = {}
        for item in message.get("items") or []:
            key = str(item.get("id", ""))
            try:
                results[key] = analyze(item)
            except Exception as error:
                errors[key] = f"{type(error).__name__}: {error}"
                sys.stderr.write(f"[bridge] analyze failed for {key}: {traceback.format_exc()}\n")
        return {"ok": True, "results": results, "errors": errors, "engine": ENGINE}
    return {"ok": False, "error": f"unknown op: {op}"}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request_id = None
        try:
            message = json.loads(line)
            request_id = message.get("id")
            response = handle(message)
        except Exception as error:
            response = {"ok": False, "error": f"{type(error).__name__}: {error}"}
        response["id"] = request_id
        sys.stdout.write(json.dumps(response, ensure_ascii=False, default=str) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
