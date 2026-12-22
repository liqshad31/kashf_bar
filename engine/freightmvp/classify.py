"""بخش ۶: دسته‌بندی تقاضای صاحب بار / آگهی واسطه / عرضه یا نامرتبط.

نسخه فاز ۱ قاعده‌محور و شفاف است (هر تصمیم «دلیل» دارد)؛ برای فاز ۲، همین ویژگی‌ها به‌همراه
احتمال مدل متنی (ParsBERT) به LightGBM داده می‌شوند — رابط features() برای همین آماده است.
"""
import math
import re

from .normalize import kw_union

DEMAND_SHIPPER = "DEMAND_SHIPPER"
DEMAND_BROKER = "DEMAND_BROKER"
SUPPLY_OR_OTHER = "SUPPLY_OR_OTHER"

DEMAND = [
    # fa
    "نیازمند حمل", "نیاز به حمل", "نیازمند کامیون", "نیازمند تریلی", "نیازمند کانتینر", "استعلام نرخ",
    "استعلام قیمت حمل", "استعلام قیمت", "دعوت به مناقصه", "مناقصه حمل", "درخواست حمل", "متقاضی حمل",
    "صاحب بار", "بار داریم", "بار موجود", "نرخ بدید", "قیمت بدید", "به دنبال حمل", "حمل می خواهیم",
    "به چند دستگاه", "نیاز داریم", "خواهان حمل", "بار آماده",
    # en
    "need transport", "need truck", "need trucks", "looking for truck", "looking for carrier", "cargo available",
    "rate request", "request for quotation", "rfq", "tender", "need shipping", "we have cargo", "need a quote",
    "seeking transport", "shipment required",
    # ru
    "нужен транспорт", "нужна машина", "нужны машины", "ищем машину", "ищем транспорт", "есть груз",
    "требуется транспорт", "требуется машина", "запрос ставки", "тендер на перевозку", "нужна перевозка",
    # tr
    "yük var", "araç aranıyor", "araç arıyoruz", "taşıma talebi", "nakliye ihtiyacı", "fiyat teklifi",
    "nakliye talebi",
    # ar
    "مطلوب شحن", "يوجد حمولة", "نحتاج شاحنة", "طلب نقل", "مطلوب نقل", "مطلوب شاحنات",
]
SUPPLY = [
    "پذیرش بار", "کامیون خالی", "ناوگان آماده", "می پذیریم", "ارائه خدمات حمل", "حمل با بهترین قیمت",
    "جهت حمل کالای شما", "با ما تماس بگیرید", "خدمات ترخیص", "تخفیف ویژه", "کشنده آماده", "ماشین خالی",
    "تریلی خالی", "آماده حرکت",
    "truck available", "trucks available", "empty truck", "we offer", "accept cargo", "free truck",
    "our services", "best rates",
    "свободная машина", "свободный транспорт", "свободные машины", "предлагаем", "возьмем груз", "ищу груз",
    "ищем груз", "услуги перевозки",
    "boş araç", "yük arıyorum", "yük arıyoruz", "hizmet veriyoruz", "boş tır",
    "شاحنة فارغة", "نقبل البضائع", "نوفر خدمات", "نقدم خدمات",
]
BROKER = ["واسطه", "کمیسیون", "حق العمل", "commission", "broker", "посредник", "диспетчер", "komisyon",
          "aracı", "سمسار", "وسيط"]
WEAK_DEMAND = ["بار داریم", "есть груз", "yük var", "we have cargo", "يوجد حمولة", "cargo available"]

RE_DEMAND = kw_union(DEMAND)
RE_SUPPLY = kw_union(SUPPLY)
RE_BROKER = kw_union(BROKER)
RE_WEAK = kw_union(WEAK_DEMAND)
# «کامیون آماده بارگیری» = عرضه؛ «بار آماده بارگیری» = تقاضا
RE_VEHICLE_READY = re.compile(r"(?:کامیون|تریلی|ناوگان|ماشین|کشنده|خودرو)[^\n]{0,20}آماده[\s\u200c]*(?:بارگیری|حرکت)")
RE_CARGO_READY = re.compile(r"بار[^\n]{0,15}آماده[\s\u200c]*بارگیری")
RE_TENDER_TITLE = re.compile(r"(?:مناقصه|استعلام|فراخوان|tender|rfq)")
RE_TRANSPORT_TITLE = re.compile(r"(?:حمل|ترابری|حمل[\s\u200c]*و[\s\u200c]*نقل|transport|freight|перевозк)")


def features(norm: str, fields: dict, behavior: dict = None) -> dict:
    b = behavior or {}
    demand_hits = len(RE_DEMAND.findall(norm))
    vehicle_ready = bool(RE_VEHICLE_READY.search(norm))
    return {
        "demand_hits": demand_hits,
        # «نیازمند تریلی… آماده بارگیری فردا» = آمادگی بار، نه عرضه کامیون
        "supply_hits": len(RE_SUPPLY.findall(norm)) + (2 if vehicle_ready and demand_hits == 0 else 0),
        "cargo_ready": 1 if RE_CARGO_READY.search(norm) else 0,
        "broker_words": len(RE_BROKER.findall(norm)),
        "weak_demand": 1 if RE_WEAK.search(norm) else 0,
        "has_route": int("origin" in fields and "destination" in fields),
        "has_commodity": int("commodity" in fields),
        "has_quantity": int("quantity" in fields),
        "has_issuer": int("issuer_name" in fields),
        "phone_posts_7d": b.get("phone_posts_7d", 0),
        "phone_channels": b.get("phone_channels", 0),
        "phone_routes": b.get("phone_routes", 0),
        "publisher_age_days": b.get("publisher_age_days"),
    }


def _classify_rules(norm: str, fields: dict, tier: str = None, behavior: dict = None, title: str = None) -> dict:
    f = features(norm, fields, behavior)
    reasons = []
    head = (title or norm[:200])
    if tier == "A" and RE_TENDER_TITLE.search(head) and RE_TRANSPORT_TITLE.search(head):
        return {"label": DEMAND_SHIPPER, "p": 0.98, "conf": 0.98, "features": f,
                "reasons": ["قاعده رده A: عنوان مناقصه/استعلام شامل «حمل/ترابری»"]}
    demand = f["demand_hits"] + f["cargo_ready"] + 0.5 * (f["has_route"] and (f["has_commodity"] or f["has_quantity"]))
    supply = f["supply_hits"]
    if supply > demand:
        reasons.append(f"نشانه‌های عرضه ظرفیت ({supply}) بیش از تقاضا ({demand:g})")
        p = 1 / (1 + math.exp(-(supply - demand)))
        return {"label": SUPPLY_OR_OTHER, "p": round(p, 3), "conf": round(p, 3), "features": f, "reasons": reasons}
    if demand <= 0:
        return {"label": SUPPLY_OR_OTHER, "p": 0.7, "conf": 0.5, "features": f,
                "reasons": ["نشانه تقاضای حمل یافت نشد"]}
    broker_score = 0.0
    if f["broker_words"]:
        broker_score += 1.0; reasons.append("واژه واسطه/کمیسیون")
    if f["weak_demand"] and not f["has_issuer"]:
        broker_score += 1.0; reasons.append("«بار داریم» بدون نام صاحب بار")
    if f["phone_posts_7d"] >= 10 and f["phone_routes"] >= 4:
        broker_score += 1.0
        reasons.append(f"شماره با {f['phone_posts_7d']} آگهی و {f['phone_routes']} مسیر متنوع در ۷ روز")
    if f["phone_channels"] >= 5:
        broker_score += 0.5; reasons.append(f"شماره در {f['phone_channels']} کانال")
    conf = min(0.95, 0.55 + 0.1 * demand + 0.1 * f["has_route"] + 0.05 * f["has_issuer"])
    if broker_score >= 1.0:
        return {"label": DEMAND_BROKER, "p": round(min(0.95, 0.5 + broker_score / 4), 3), "conf": round(conf, 3),
                "features": f, "reasons": reasons}
    reasons.append(f"نشانه تقاضا ({demand:g})" + (" با نام صاحب بار" if f["has_issuer"] else ""))
    return {"label": DEMAND_SHIPPER, "p": round(conf, 3), "conf": round(conf, 3), "features": f, "reasons": reasons}


def classify(norm: str, fields: dict, tier: str = None, behavior: dict = None, title: str = None,
             text_model=None) -> dict:
    """قواعد شفاف؛ اگر مدل متنی فعال باشد فقط در موارد کماطمینان قواعد (conf < gate) و با احتمال مدل ≥ min_p
    تصمیم را عوض میکند. قاعده رده A هرگز با مدل عوض نمیشود."""
    r = _classify_rules(norm, fields, tier, behavior, title)
    if text_model is None or (r["reasons"] and r["reasons"][0].startswith("قاعده رده A")):
        return r
    if r["conf"] >= text_model.gate:
        return r
    pr = text_model.proba(norm)
    lab = max(pr, key=pr.get)
    if pr[lab] < text_model.min_p or lab == r["label"]:
        return dict(r, model_proba={k: round(v, 3) for k, v in pr.items()})
    return dict(r, label=lab, p=round(pr[lab], 3), model=text_model.version,
                model_proba={k: round(v, 3) for k, v in pr.items()},
                reasons=r["reasons"] + [f"مدل متنی {text_model.version}: {lab} با احتمال {pr[lab]:.2f} "
                                        f"(اطمینان قواعد {r['conf']:.2f} کمتر از {text_model.gate})"])
