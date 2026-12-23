"""The masking audit (rule TXT-6). A sample of texts is read twice: as it is, and
with names, dates and share prices hidden. A model that remembers what became of a
company may read an old text more darkly. Then the two readings differ."""
import re

from ..clean.units import LETTER
from .periods import MONTHS

NAME = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + rf")(?![{LETTER}])\.?"
DATE = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?[ -]{NAME},?(?: ?(?:19|20)\d\d)?"
    rf"|\b{NAME} \d{{1,2}}(?:st|nd|rd|th)?\b(?:,? (?:19|20)\d\d)?"
    rf"|\b{NAME},? (?:19|20)\d\d\b"
    r"|\bFY ?'?\d{2,4}(?:[-–]\d\d)?\b|\b(?:19|20)\d\d(?:[-–/]\d\d(?:\d\d)?)?\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    re.IGNORECASE)
SHARE = re.compile(r"\b(?:shares?|stock|scrip)\b", re.IGNORECASE)
TRADED = re.compile(r"\b(?:closed|ended|settled|traded?|trading|hit|opened|rose|fell|gained|lost|slipped|jumped|surged|"
                    r"tumbled|up|down|apiece|price)\b", re.IGNORECASE)
AMOUNT = re.compile(r"(?:₹|Rs\.? ?|INR ?)?\d[\d,]*(?:\.\d+)? ?(?:%|per cent|percent)?", re.IGNORECASE)


def mask(text, names, companies, makers):
    """(text with the followed names, dates and prices hidden, {company: its cover name})."""
    cover = {c: f"Company {chr(65 + i)}" for i, c in enumerate(sorted(companies))}
    out, last = [], 0
    for start, end, name in names.spans(text):
        company = makers.get(name.entity_id, name.entity_id)
        if company in cover:
            product = name.entity_id != company
            out += [text[last:start], f"a product of {cover[company]}" if product else cover[company]]
            last = end
    text = "".join(out) + text[last:]
    text = DATE.sub("[date]", text)
    parts = re.split(r"(?<=[.!?।])(?=\s)|(?=\n)", text)
    return "".join(AMOUNT.sub("[price]", p) if SHARE.search(p) and TRADED.search(p) else p
                   for p in parts), cover


def compare(plain, hidden):
    """How two readings of one text differ: (claims in both, mean lean with names
    minus mean lean without, over the aspects that both found)."""
    left, same = list(hidden), 0
    for claim in plain:
        twin = next((c for c in left if (c.company_id, c.aspect, c.modality, c.unit) == (
            claim.company_id, claim.aspect, claim.modality, claim.unit)
            and abs(c.value - claim.value) <= (1 if c.unit == "level" else 1e-9 + 1e-6 * abs(c.value))), None)
        if twin:
            left.remove(twin)
            same += 1
    shifts = []
    for key in {(c.company_id, c.aspect) for c in plain} & {(c.company_id, c.aspect) for c in hidden}:
        mean = [sum(x) / len(x) for x in ([c.lean for c in group if (c.company_id, c.aspect) == key]
                                          for group in (plain, hidden))]
        shifts.append(mean[0] - mean[1])
    return same, sum(shifts) / len(shifts) if shifts else 0.0
