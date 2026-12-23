"""Which months a text means by "the June quarter", "Q1 FY27" or "last year". The
model points at the words. This code turns them into one spelling:

FY2027-Q1, FY2027-H1, FY2027-9M, FY2027 (April 2026 to March 2027), 2026-11, or
CY2026. India's financial year is named after the year it ends in."""
import re
from datetime import date, timedelta

from ..clean.units import LETTER

MONTHS = {name: i for i, names in enumerate((
    ("january", "jan", "जनवरी"), ("february", "feb", "फरवरी", "फ़रवरी"), ("march", "mar", "मार्च"),
    ("april", "apr", "अप्रैल"), ("may", "मई"), ("june", "jun", "जून"), ("july", "jul", "जुलाई"),
    ("august", "aug", "अगस्त"), ("september", "sept", "sep", "सितंबर", "सितम्बर"),
    ("october", "oct", "अक्टूबर", "अक्तूबर"), ("november", "nov", "नवंबर", "नवम्बर"),
    ("december", "dec", "दिसंबर", "दिसम्बर")), 1) for name in names}
MONTH = "(?P<month>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + rf")(?![{LETTER}])\.?"
ORDER = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": 4, "पहली": 1, "दूसरी": 2,
         "तीसरी": 3, "चौथी": 4}
QUARTER = r"(?:quarter|qtr|तिमाही)"
NOW = {"this": 0, "current": 0, "ongoing": 0, "present": 0, "the": 0, "इस": 0, "मौजूदा": 0,
       "last": -1, "previous": -1, "past": -1, "preceding": -1, "just ended": -1,
       "just-ended": -1, "latest": -1, "reported": -1, "पिछले": -1, "पिछली": -1,
       "next": 1, "coming": 1, "upcoming": 1, "following": 1, "अगले": 1, "अगली": 1}
YEAR = r"(?:financial year|fiscal year|fiscal|fy|year|वित्त वर्ष|साल)"


def quarter_of(day):
    """(financial year, quarter) of a day."""
    return day.year + (day.month >= 4), (day.month - 4) % 12 // 3 + 1


def starts(period):
    """The first day of a period in our spelling."""
    if period.startswith("CY"):
        return date(int(period[2:]), 1, 1)
    if not period.startswith("FY"):
        return date(int(period[:4]), int(period[5:7]), 1)
    year, part = int(period[2:6]), period[7:]
    month = {"Q1": 4, "Q2": 7, "Q3": 10, "Q4": 1, "H2": 10}.get(part, 4)
    return date(year - (month >= 4), month, 1)


def ends(period):
    """The first day after a period."""
    months = {"Q": 3, "H": 6, "9": 9}.get(period[7:8], 12) if period.startswith("FY") else (
        12 if period.startswith("CY") else 1)
    day = starts(period)
    month = day.month - 1 + months
    return date(day.year + month // 12, month % 12 + 1, 1)


def shift(period, years):
    """The same period some years later."""
    head = 2 if period[0] in "FC" else 0
    return f"{period[:head]}{int(period[head:head + 4]) + years}{period[head + 4:]}"


def following(period):
    """The next period of the same length, or None for half years and nine months."""
    if period[7:8] in ("H", "9") and period.startswith("FY"):
        return None
    return _named(ends(period), period)


def _named(day, like):
    if like.startswith("CY"):
        return f"CY{day.year}"
    if not like.startswith("FY"):
        return f"{day.year}-{day.month:02d}"
    year, quarter = quarter_of(day)
    return f"FY{year}-Q{quarter}" if "-Q" in like else f"FY{year}"


def current_quarter(day):
    return "FY{}-Q{}".format(*quarter_of(day))


def read_period(words, published, ahead=False):
    """The period some words mean, or None when that is not clear. published: the
    day of the text. ahead: the claim is a forecast, so a bare "March quarter" is the
    one whose results are still to come. Otherwise it is the last one that has begun."""
    text = " ".join(re.sub(r"[,’']", " ", words.lower()).split())
    text = re.sub(r"\bf\.y\.?", "fy", text)
    fy = _fiscal_year(text)

    if re.search(r"\b(?:nine|9)[ -]?months?\b|\b9m", text):
        done = [f"FY{y}-9M" for y in _years(published) if ends(f"FY{y}-9M") <= published]
        return f"FY{fy}-9M" if fy else done[-1]
    half = re.search(r"\bh([12])\b|\b(first|second)[ -]half\b", text)
    if half:
        n = int(half[1] or ORDER[half[2]])
        return f"FY{fy}-H{n}" if fy else _nearest(
            [f"FY{y}-H{n}" for y in _years(published)], published, ahead)
    if re.search(r"\bhalf[ -]?year(?:ly)?\b|\bsix[ -]months?\b", text):
        halves = [f"FY{y}-H{n}" for y in ([fy] if fy else _years(published)) for n in (1, 2)]
        done = [h for h in halves if ends(h) <= published]
        return _nearest(halves, published, True) if ahead and not fy else done[-1] if done else None
    quarter = re.search(rf"\bq([1-4])\b|\bq([1-4])(?=fy)|\b([1-4])q|(?:\b|^)({'|'.join(ORDER)}) {QUARTER}", text)
    # "last quarter" is the one before this one, not the fourth.
    if quarter and not (quarter[4] == "last" and not fy):
        n = int(quarter[1] or quarter[2] or quarter[3] or ORDER[quarter[4]])
        if fy:
            return f"FY{fy}-Q{n}"
        if re.search(r"\b20\d\d\b", text):          # "Q1 2026": which calendar? Not clear
            return None
        return _nearest([f"FY{y}-Q{n}" for y in _years(published)], published, ahead)
    month = re.search(rf"\b{MONTH}", text)
    if month and (re.search(QUARTER, text) or re.search(r"three months", text)
                  or re.search(rf"[a-z]+\s?(?:-|–|to)\s?{MONTH}", text)):
        return _quarter_ending(text, published, ahead)
    if month and re.search(r"\byear (?:ended|ending)\b|\b12 months\b", text):
        year = re.search(r"\b(20\d\d)\b", text)
        return f"FY{year[1]}" if year and MONTHS[month["month"]] == 3 else None
    if fy:
        return f"FY{fy}"
    if month:
        year = re.search(r"\b(20\d\d)\b", text)
        m = MONTHS[month["month"]]
        return f"{year[1]}-{m:02d}" if year else _nearest(
            [f"{y}-{m:02d}" for y in _years(published)], published, ahead)
    words = "|".join(sorted(NOW, key=len, reverse=True))
    text = re.sub(rf"\bthe (?=(?:{words})\b)", "", text)          # "the previous year"
    when = re.search(rf"\b({words})\s+(?:(?:full|whole|entire) )?({QUARTER}|month|महीने|{YEAR})"
                     rf"(?![{LETTER}])", text)
    if when:
        return _relative(NOW[when[1]], when[1], when[2], published, ahead)
    year = re.fullmatch(r"(?:in |during |calendar year |cy)?(20\d\d)", text)
    return f"CY{year[1]}" if year else None


def _fiscal_year(text):
    """2027 for "FY27", "FY2026-27" and "2026-27"."""
    pair = re.search(r"\b(?:fy ?)?(20)?(\d\d) ?[-–/] ?(?:20)?(\d\d)\b(?![-–/]\d)", text)
    if pair and (int(pair[2]) + 1) % 100 == int(pair[3]) and (pair[1] or "fy" in text):
        return 2000 + int(pair[3])
    one = re.search(r"fy ?(20)?(\d\d)\b|(?:fiscal|financial year|fiscal year|वित्त वर्ष) (20\d\d)\b", text)
    return (int(one[3]) if one[3] else 2000 + int(one[2])) if one else None


def _quarter_ending(text, published, ahead):
    """"The September quarter", "July-September", "the quarter ended 30 June 2026"."""
    months = [MONTHS[m["month"]] for m in re.finditer(rf"\b{MONTH}", text)]
    last = months[-1]
    if last % 3 or (len(months) > 1 and (last - months[0]) % 12 != 2):
        return None
    n = {6: 1, 9: 2, 12: 3, 3: 4}[last]
    year = re.search(r"\b(20\d\d)\b", text)
    if year:
        return f"FY{int(year[1]) + (last > 3)}-Q{n}"
    return _nearest([f"FY{y}-Q{n}" for y in _years(published)], published, ahead)


def _years(published):
    return range(published.year - 1, published.year + 3)


def _nearest(periods, published, ahead):
    if ahead:
        # The first one that is not over. One that has just ended still counts: in
        # October, "we expect 14% for the September quarter" is about the results to come.
        wait = timedelta(days=60 if periods[0].startswith("FY") else 15)
        return next(p for p in periods if ends(p) + wait > published)
    return [p for p in periods if starts(p) <= published][-1]


def _relative(step, word, what, published, ahead):
    if re.fullmatch(QUARTER, what):
        now = current_quarter(published)
        # "In the quarter, profit rose" is about the quarter that was reported.
        step = -1 if word == "the" and not ahead else step
    elif what in ("month", "महीने"):
        now = f"{published.year}-{published.month:02d}"
        step = -1 if word == "the" and not ahead else step
    elif what in ("year", "साल") and word != "the":
        now = f"FY{quarter_of(published)[0]}"
    else:
        now = f"FY{quarter_of(published)[0]}"
        step = 0 if word == "the" else step
    if step == 0:
        return now
    if step > 0:
        return following(now)
    return _named(starts(now) - timedelta(days=1), now)
