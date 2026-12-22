"""بخش ۵-۱: نرمال‌سازی متن فارسی/چندزبانه با حفظ نگاشت هر نویسه به متن خام.

نگاشت idx این امکان را می‌دهد که هر فیلد استخراج‌شده روی متن نرمال، به بازه دقیق متن خام
(start, end) برگردد — پیش‌نیاز «قانون ضدتوهم» و زنجیره منبع.
"""
import re
import unicodedata

ZWNJ = "\u200c"
_DIG = {}
for _i, (_a, _b) in enumerate(zip("۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩")):
    _DIG[_a] = str(_i)
    _DIG[_b] = str(_i)
_CHAR = {"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "٫": ".", "٬": ",", "＋": "+", "–": "-", "—": "-",
         "‐": "-", "‑": "-", "’": "'", "‘": "'", "`": "'", "ـ": "", "İ": "i"}
_REMOVE = set("\u200b\u200d\ufeff\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u0640")
_REMOVE |= {chr(c) for c in range(0x064B, 0x0660)} | {"\u0670"}


class Normalized:
    __slots__ = ("raw", "text", "idx")

    def __init__(self, raw, text, idx):
        self.raw, self.text, self.idx = raw, text, idx

    def raw_span(self, s, e):
        if e <= s or s < 0 or e > len(self.idx):
            return None
        return (self.idx[s], self.idx[e - 1] + 1)


def normalize(raw: str) -> Normalized:
    out, idx = [], []
    for i, ch in enumerate(raw or ""):
        if ch in _REMOVE:
            continue
        ch = _DIG.get(ch) or _CHAR.get(ch, ch)
        if ch == "":
            continue
        cat = unicodedata.category(ch)
        if ch in "\r\n\u2028\u2029":
            ch = "\n"
        elif ch == "\t" or cat == "Zs":
            ch = " "
        elif cat == "Cc":
            continue
        if ch in " \n":
            while out and out[-1] == ZWNJ:
                out.pop(); idx.pop()
            if not out:
                continue
            if out[-1] in " \n":
                if ch == "\n":
                    out[-1] = "\n"
                continue
        elif ch == ZWNJ:
            if not out or out[-1] in (" ", "\n", ZWNJ):
                continue
        else:
            lo = ch.lower()
            if len(lo) == 1:
                ch = lo
        out.append(ch)
        idx.append(i)
    while out and out[-1] in (" ", "\n", ZWNJ):
        out.pop(); idx.pop()
    return Normalized(raw or "", "".join(out), idx)


def norm_text(s: str) -> str:
    return normalize(s).text


def kw(word: str) -> str:
    """کلیدواژه → الگوی regex مقاوم در برابر فاصله/نیم‌فاصله؛ «*» در انتها = ریشه (پسوند تا ۴ حرف)."""
    parts = []
    for tok in re.split(r"[\s\u200c]+", norm_text(word)):
        if not tok:
            continue
        star = tok.endswith("*")
        tok = tok.rstrip("*")
        parts.append(re.escape(tok) + (r"\w{0,4}" if star else ""))
    return r"[\s\u200c]*".join(parts)


def kw_union(words) -> re.Pattern:
    pats = sorted({kw(w) for w in words if w.strip()}, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(pats) + r")(?!\w)")


NUM = r"\d+(?:[.,]\d+)*"


def parse_number(s: str, lang: str = "fa"):
    s = (s or "").replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        s = s.replace(",", "")
    elif lang == "tr" and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d+", s):
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


# واحدها (بخش ۵-۱): همه به تن / مترمکعب / TEU
UNIT_WORDS = {
    "ton": ["تن", "ton", "tons", "tonne", "tonnes", "t", "mt", "тонн*", "тонна", "тонны", "т", "طن",
            "أطنان", "اطنان", "tonluk"],
    "kg": ["کیلو", "کیلوگرم", "kg", "kgs", "кг", "kilogram", "kilo", "كغ", "كيلو"],
    "cbm": ["متر مکعب", "مترمکعب", "cbm", "m3", "м3", "куб*", "кубометр*", "متر مكعب", "metreküp"],
    "teu": ["teu"],
}


def unit_kind(u: str):
    u = norm_text(u)
    for kind, words in UNIT_WORDS.items():
        for w in words:
            if w.endswith("*"):
                if u.startswith(norm_text(w[:-1])):
                    return kind
            elif re.sub(r"[\s\u200c]", "", u) == re.sub(r"[\s\u200c]", "", norm_text(w)):
                return kind
    return None


def to_tons(amount: float, kind: str):
    if amount is None:
        return None
    if kind == "ton":
        return float(amount)
    if kind == "kg":
        return float(amount) / 1000.0
    return None
