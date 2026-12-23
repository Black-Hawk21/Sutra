"""Numbers with Indian and Western units (rule CLN-2). All conversion is here,
in tested code. The original words stay beside the value."""
import re
import unicodedata
from dataclasses import dataclass

SCALES = {
    "hundred": 1e2, "thousand": 1e3, "k": 1e3, "हजार": 1e3, "हज़ार": 1e3,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "लाख": 1e5,
    "crore": 1e7, "crores": 1e7, "cr": 1e7, "crs": 1e7, "करोड़": 1e7, "करोड": 1e7,
    "million": 1e6, "millions": 1e6, "mn": 1e6, "mln": 1e6,
    "billion": 1e9, "billions": 1e9, "bn": 1e9, "trillion": 1e12, "tn": 1e12,
}
CURRENCIES = {
    "INR": ["rs.", "rs", "inr", "₹", "re.", "re", "rupees", "rupee", "रुपये", "रुपए", "रु.", "रु"],
    "USD": ["us$", "usd", "$", "dollars", "dollar"], "EUR": ["eur", "€", "euros", "euro"],
    "JPY": ["jpy", "¥", "yen"], "GBP": ["gbp", "£"],
}
_CURRENCY = {word: code for code, words in CURRENCIES.items() for word in words}


def _any(words):
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


# Letters of Indian scripts include marks that \w does not cover. The full stops
# । and ॥ (0964, 0965) lie in the middle of the range and are not letters.
LETTER = r"\w\u0900-\u0963\u0966-\u0DFF"
_NUMBER = r"\d+(?:,\d+)*(?:\.\d+)?"
_SCALE = rf"(?:[\s-]*(?:{_any(SCALES)})(?![{LETTER}]))"
_BEFORE = [w for w in _CURRENCY if w not in ("dollars", "dollar", "rupees", "rupee", "euros",
                                             "euro", "yen")]
_AFTER = [w for w in _CURRENCY if w not in ("re", "re.")]
QUANTITY = re.compile(
    rf"(?<![{LETTER}.,])(?<![{LETTER}]-)(?P<before>{_any(_BEFORE)})?\s*(?P<sign>[-−])?"
    rf"(?P<low>{_NUMBER})(?P<scale_low>{_SCALE}*)"
    rf"(?:\s*(?:-|–|to)\s*(?:{_any(_BEFORE)})?\s*(?P<high>{_NUMBER})(?P<scale_high>{_SCALE}*))?"
    rf"(?:\s*(?P<percent>%|per\s?cent(?![{LETTER}])|percent(?![{LETTER}]))"
    rf"|\s*(?P<bps>bps|basis points?)(?![{LETTER}])"
    rf"|\s*(?P<after>{_any(_AFTER)})(?![{LETTER}]))?", re.IGNORECASE)


FROM = re.compile(r"\bfrom\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Quantity:
    words: str                 # exactly as written
    start: int
    low: float
    high: float                # the same as low unless a range was given
    unit: str                  # INR, USD, ..., percent or number


def ascii_digits(text):
    """Digits of every script become 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii()
                   and unicodedata.category(c) == "Nd" else c for c in text)


def quantities(text):
    """Every number in the text. "Rs 1.2 lakh crore" is 1.2 x 1e5 x 1e7."""
    found = []
    for m in QUANTITY.finditer(ascii_digits(text)):      # same length as the original
        if m["high"] and FROM.search(text[:m.start()]) and "to" in m[0].lower():
            found += _two(text, m)                       # "from Rs 1,400 crore to Rs 900 crore"
            continue
        low, high = _value(m["low"]), _value(m["high"]) if m["high"] else None
        scale_low, scale_high = _scale(m["scale_low"]), _scale(m["scale_high"])
        if high is None:
            low = high = low * scale_low
        else:
            # "10-12 crore": the unit after the second number covers both.
            low, high = low * (scale_low if m["scale_low"] else scale_high), high * scale_high
        currency = _CURRENCY.get((m["before"] or m["after"] or "").lower())
        unit = currency or ("percent" if m["percent"] or m["bps"] else "number")
        if m["bps"]:
            low, high = low / 100, high / 100
        if m["sign"] and m["high"] is None:
            low = high = -low
        if low > high:                       # "2026-27" is a year, not a range
            low = high = _value(m["low"]) * scale_low
        found.append(Quantity(text[m.start():m.end()].strip(), m.start() + len(m[0]) - len(m[0].lstrip()),
                              low, high, unit))
    return found


def _two(text, m):
    """A move from one figure to another is two figures and not a range."""
    split = m.end("scale_low") if m["scale_low"] else m.end("low")
    second = split + re.match(r"\s*(?:-|–|to)\s*", text[split:], re.IGNORECASE).end()
    unit = quantities(text[second:m.end()])[0].unit
    unit = _CURRENCY.get((m["before"] or "").lower(), unit)
    first = _value(m["low"]) * (_scale(m["scale_low"]) if m["scale_low"] else _scale(m["scale_high"]))
    last = _value(m["high"]) * _scale(m["scale_high"])
    begin = m.start() + len(m[0]) - len(m[0].lstrip())
    return [Quantity(text[begin:split].strip(), begin, first, first, unit),
            Quantity(text[second:m.end()].strip(), second, last, last, unit)]


def _value(digits):
    return float(digits.replace(",", ""))


def _scale(words):
    scale = 1.0
    for word in re.findall(rf"[{LETTER}]+", (words or "").lower()):
        scale *= SCALES[word]
    return scale
