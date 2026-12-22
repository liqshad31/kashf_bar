"""پیکربندی: مقادیر پیش‌فرض دقیقاً مطابق سند فنی (بخش‌های ۳، ۴، ۷، ۹، ۱۰، ۱۴، ۲۰)."""
import copy
import json
import os

DEFAULTS = {
    "paths": {"db": "data/freight.db", "archive": "data/archive", "exports": "data/exports",
              "settings": "data/settings.json"},
    "user_agent": "FreightMVP/2.3 (+mailto:ops@example.com; respectful crawler)",
    # بخش ۳: رده منابع و پیشین بتا
    "tiers": {"A": {"alpha": 9, "beta": 1}, "B": {"alpha": 7, "beta": 3},
              "C": {"alpha": 5, "beta": 5}, "D": {"alpha": 2, "beta": 8},
              "E": {"alpha": 1, "beta": 1}},
    # بخش ۹-۲: وزن‌های اولیه لگاریتم شانس
    "weights": {"w0": -1.0, "w1": 1.0, "w2": 2.0, "w3": 0.8, "w4": 1.0, "w5": 1.0, "w6": 1.5},
    # بخش ۹-۳: نیمه‌عمر (روز)
    "half_life_days": {"road": 2.5, "rail": 5.0, "sea": 10.0, "air": 1.5,
                       "multimodal": 7.0, "unknown": 3.0, "tender_no_deadline": 30.0},
    # بخش ۱۰-۱: قواعد ارجاع
    "routing": {"direct": 0.8, "human": 0.4, "audit_sample_pct": 5, "min_value_human": 0.15},
    # بخش ۷
    "dedup": {"simhash_max_hamming": 3, "merge": 0.85, "candidate": 0.60, "window_days": 30},
    # بخش ۴-۱
    "scheduler": {"p": 0.05, "dt_min_minutes": 1, "dt_max_hours": 24, "ewma": 0.3},
    # بخش ۲۰-۹: سقف حجم برای Value به تفکیک روش حمل (تن)
    "volume_cap_ton": {"road": 24, "rail": 130, "air": 5, "sea": 1000, "multimodal": 1000,
                       "unknown": 1000},
    "volume_cap_teu": 10,        # بار کانتینری: ۱۰ TEU = حجم کامل
    "decay_monthly": 0.98,
    # بخش ۹-۲ و ۱۰-۴: یادگیری وزنها و دستهبند
    "learning": {"min_samples": 300, "l2": 1.0, "isotonic_min": 200, "min_test": 30, "min_classifier_docs": 100},
    "risk": {"new_phone_days": 30, "warmup_days": 60, "urgency_min_hits": 2},
    "national_id_checksum": False,   # بخش ۱۵-۳: تا آزمون با شناسه واقعی خاموش
    "company": {
        "name": "شرکت حمل‌ونقل بین‌المللی",
        "modes": ["road", "rail", "sea"],
        "lanes": [],                  # مثال: ["IR-TR", "IR-RU", "CN-IR"]
        "lane_margin": {},            # مثال: {"IR-TR": 0.9}
        "default_margin": 0.7,
    },
    "sanctions": {"ofac_csv": "", "un_xml": "", "review_countries": [], "review_commodities": []},
    "telegram": {"mode": "auto", "api_id": "", "api_hash": "", "session": "data/tg_session",
                 "delay_s": 2.0, "jitter_s": 1.0, "max_pages_per_run": 50, "recent_days": 14,
                 "proxy": "", "allow_join_invites": False},
    # v2.6: استقرار تیمی — با auth=true می‌توان روی 0.0.0.0 پشت پراکسی TLS اجرا کرد (فقط با کاربر admin)
    "web": {"auth": False, "allowed_hosts": ["127.0.0.1", "localhost"], "secure_cookie": False,
            "session_hours": 12, "idle_minutes": 120, "metrics_token": ""},
    # v2.6: تجزیه‌گر اعلام بار فارسی (تفکیک پست چندمسیره، پیام «تمام شد»، مرز خروج/پلمپ)
    "loadboard": {"enabled": True, "split": True, "close_window_hours": 72},
    "cargo_kb": {"enabled": True},
    # v2.6.1: برگه روزانه لید برای هر اشتراک (ساعت تهران)
    "digest": {"enabled": True, "hour_tehran": 8},
    # v2.6.3: پوشش بار داخلی در صف جدا (kind='domestic'؛ هشدار، شاخصها و صف بینالمللی دستنخورده میمانند)
    "scope": {"domestic": False, "domestic_margin": 0.4, "domestic_window_days": 7},
    # v2.6.2: OCR پست تصویری. engine: none (فقط بایگانی تصویر + صف رونویسی انسانی) | tesseract | vision
    "ocr": {"enabled": True, "engine": "none", "archive_images": True, "min_conf": 0.7, "per_run": 100,
            "tesseract_cmd": "tesseract", "lang": "fas", "tessdata": "",
            "vision_base_url": "", "vision_model": "", "vision_key_env": "OCR_VISION_KEY"},
    # v2.6.2: بات بله/تلگرام برای برچسب و پیگیری (توکنها همان alerts.telegram / alerts.bale)
    "bot": {"enabled": False, "platforms": ["bale"], "buttons_on_alerts": True, "poll_timeout_s": 25,
            "remind_followups": True, "default_role": "reviewer"},
    "alerts": {
        "enabled": False, "min_score": 0.4, "routes": ["direct", "human"], "iran_only": True,
        "max_age_hours": 72, "max_per_cycle": 15, "quiet_hours": [23, 7], "interval_min": 5,
        "telegram": {"enabled": False, "token": "", "chat_id": "", "proxy": ""},
        "bale": {"enabled": False, "token": "", "chat_id": ""},
        "email": {"enabled": False, "host": "", "port": 587, "user": "", "password": "",
                  "sender": "", "to": [], "starttls": True, "ssl": False},
        "webhook": {"enabled": False, "url": "", "secret": ""},
    },
    "llm": {"enabled": False, "base_url": "http://127.0.0.1:8000/v1", "model": "local-model",
            "api_key": "", "timeout": 60, "min_rule_conf": 0.7},
    # بخش ۱۴-۱: رژیم عملیاتی متغیر حالت مدل است
    "regime": "normal",
    "regimes": {
        "normal": {},
        "hormuz_closed": {"half_life_days": {"sea": 21.0, "rail": 4.0, "road": 2.0}},
        "naval_blockade": {"half_life_days": {"sea": 30.0, "rail": 4.0, "road": 2.0}},
    },
    # منابع رسمی با API (بخش ۳ و ۱۴-۵). نشانیها از مستندات عمومی؛ پیش از اتکا با source-probe از داخل ایران تأیید شوند.
    "official": {
        "defaults": {"min_interval_s": 2.5},
        "codal": {
            "enabled": False, "tier": "A", "interval_min": 30, "min_interval_s": 2.5, "lookback_days": 3,
            "site": "https://www.codal.ir", "search_url": "https://search.codal.ir/api/search/v2/q", "cache_s": 120,
            "download_monthly_excel": True, "max_excel_per_run": 10,
            # LetterType 58 = گزارش فعالیت ماهانه؛ -1 = همه (برای افزایش سرمایه، قراردادها، طرحهای توسعه)
            "searches": [{"name": "monthly", "letter_type": 58, "kind": "monthly", "max_pages": 5},
                         {"name": "all", "letter_type": -1, "kind": "events", "max_pages": 3}],
        },
        "ime": {
            "enabled": False, "tier": "B", "interval_min": 120, "min_interval_s": 3.0, "lookback_days": 3,
            "cache_s": 600, "min_export_tons": 100,
            "variants": [
                {"name": "fa", "language": 8, "list_path": "",
                 "url": "https://www.ime.co.ir/subsystems/ime/services/home/imedata.asmx/GetAmareMoamelatList",
                 "referer": "https://www.ime.co.ir/offer-stat.html"},
                {"name": "en", "language": 1, "list_path": "",
                 "url": "https://en.ime.co.ir/subsystems/ime/services/home/imedata.asmx/GetAmareMoamelatList",
                 "referer": "https://en.ime.co.ir/spot-trading-statistics.html"}],
            "export_markers": ["صادراتی", "صادرات", "تالار صادراتی", "export", "کیش"],
            "field_map": {},
        },
        # ستاد / پایگاه ملی مناقصات / پرتال مناقصه شرکتها: با «source-capture» از درخواست ضبطشده مرورگر ساخته میشوند
    },
    "data_gaps": [],   # [["2026-01-08", "2026-04-03"]] دوره خاموشی اینترنت = «داده گمشده»
}


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path=None, base_dir=None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    path = path or os.environ.get("FREIGHTMVP_CONFIG")
    if not path and os.path.exists("config.yaml"):
        path = "config.yaml"
    if path and os.path.exists(path):
        import yaml
        with open(path, encoding="utf-8") as f:
            cfg = deep_merge(cfg, yaml.safe_load(f) or {})
    if base_dir:
        for k, v in cfg["paths"].items():
            if not os.path.isabs(v):
                cfg["paths"][k] = os.path.join(base_dir, v)
    # تنظیمات ذخیره‌شده از رابط کاربری (هشدارها) روی پیکربندی سوار می‌شود
    sp = cfg["paths"]["settings"]
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            try:
                cfg = deep_merge(cfg, json.load(f))
            except ValueError:
                pass
    cfg = deep_merge(cfg, cfg["regimes"].get(cfg.get("regime", "normal"), {}))
    return cfg


def save_settings(cfg: dict, patch: dict):
    sp = cfg["paths"]["settings"]
    cur = {}
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            try:
                cur = json.load(f)
            except ValueError:
                cur = {}
    cur = deep_merge(cur, patch)
    os.makedirs(os.path.dirname(sp) or ".", exist_ok=True)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(sp, 0o600)
    except OSError:
        pass
    return deep_merge(cfg, patch)
