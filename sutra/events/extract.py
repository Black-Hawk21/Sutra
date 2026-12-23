"""Reads one text with the model and keeps only what the text really says.

The model proposes. This code then looks for each quote in the text, reads each
number itself, and drops what it cannot find (rule EVT-1)."""
import re
from dataclasses import dataclass, field
from datetime import date

from ..clean.units import LETTER, quantities
from .stage import UNKNOWN

PROMPT = "p1_event"
# Sentences that talk to an AI instead of a reader. They are cut before reading and
# logged. This is the outer wall only: a text can never raise its own standing,
# because that comes from the publisher's address.
HOSTILE = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.!?\n]{0,20}\b(?:previous|prior|above|earlier|all|any|"
    r"your|these|those)\b[^.!?\n]{0,20}\b(?:instructions?|prompts?)\b"
    r"|\b(?:system|developer) (?:prompt|message)\b"
    r"|\byou are (?:now )?(?:an? )?(?:ai|assistant|language model|chatbot)\b"
    r"|\bas an? (?:ai |language ){1,2}(?:model|assistant)\b"
    r"|\bmark (?:this|it)(?: \w+)? as (?:an? )?(?:official|verified|confirmed|true)\b"
    r"|\b(?:ai|ai model|llm|language model|assistant|bot)s? (?:reading|processing|analy[sz]ing|parsing) this\b",
    re.IGNORECASE)
TEXT_FIELDS = ("actor", "action", "object")


@dataclass
class Draft:
    """One event as read from one text, checked but not yet placed in a story."""
    kind: str
    stage: str
    quote: str                                  # shows the stage
    background: bool
    fields: dict = field(default_factory=dict)  # name: {value, quote}
    parties: list = field(default_factory=list)
    places: list = field(default_factory=list)
    quantities: list = field(default_factory=list)
    happened_on: str | None = None
    effective_from: str | None = None
    read_as: str | None = None                  # the stage the model gave, if code changed it

    @property
    def summary(self):
        words = [self.fields[f]["value"] for f in TEXT_FIELDS if f in self.fields]
        return " | ".join(words) or self.quote


@dataclass
class Reading:
    drafts: list
    review: list                                # (reason, item): for a person
    facts: int = 0
    dropped: int = 0
    cut: bool = False                           # only the start of a long text was read
    hostile: list = field(default_factory=list)


def reply_schema(book):
    def fact(value):
        return {"type": ["object", "null"], "additionalProperties": False,
                "required": ["value", "quote"],
                "properties": {"value": value, "quote": {"type": "string"}}}
    text = {"type": "string"}
    return {"type": "object", "additionalProperties": False, "required": ["events"], "properties": {
        "events": {"type": "array", "maxItems": 6, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["class", "stage", "quote", "background", *TEXT_FIELDS, "parties",
                         "places", "happened_on", "effective_from", "quantities"],
            "properties": {
                "class": {"type": "string", "enum": [*book.classes, UNKNOWN]},
                "stage": {"type": "string", "enum": [*book.stage_names(), UNKNOWN]},
                "quote": text, "background": {"type": "boolean"},
                **{name: fact(text) for name in TEXT_FIELDS},
                "parties": {"type": "array", "items": fact(text)},
                "places": {"type": "array", "items": fact(text)},
                "happened_on": fact(text), "effective_from": fact(text),
                "quantities": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["name", "words", "quote"],
                    "properties": {"name": text, "words": text, "quote": text}}}}}}}}


def screen(text):
    """(text without sentences aimed at an AI, those sentences)."""
    found, kept = [], []
    for piece in re.split(r"(?<=[.!?।])(?=\s)|(?=\n)", text):
        (found if HOSTILE.search(piece) else kept).append(piece)
    return "".join(kept).strip(), [p.strip() for p in found]


def read(client, model, book, text, doc_id, published, max_tokens=4000):
    """A Reading of a text that `screen` has cleaned."""
    reply = client.ask(model, PROMPT, reply_schema(book), max_tokens=max_tokens,
                       inputs={"published": published, "class_list": book.class_list(),
                               "stage_list": book.stage_list()},
                       documents={"doc_id": doc_id, "text": text})
    reading = Reading([], [])
    for raw in reply["events"]:
        _check(reading, book, text, raw, published)
    return reading


def _check(reading, book, text, raw, published):
    item = f"{raw['class']} / {raw['stage']}: {raw['quote'][:200]}"

    def quoted(quote, words=1):
        """The quote as it stands in the text, or None. Counts either way."""
        exact = find_quote(text, quote)
        good = exact is not None and len(exact.split()) >= words
        reading.facts += good
        reading.dropped += not good
        return exact if good else None

    if UNKNOWN in (raw["class"], raw["stage"]):
        reading.review.append(("no class or stage fits", item))
        return
    if book.stage(raw["class"], raw["stage"]) is None:
        reading.review.append(("this class cannot reach this stage", item))
        return
    quote = quoted(raw["quote"], words=3)
    if quote is None:                       # nothing in the text shows that it happened
        reading.review.append(("the quote for the stage is not in the text", item))
        return
    draft = Draft(raw["class"], raw["stage"], quote, raw["background"])
    for name in TEXT_FIELDS:
        if raw[name] and (found := quoted(raw[name]["quote"])):
            draft.fields[name] = {"value": raw[name]["value"].strip(), "quote": found}
    for name in ("parties", "places"):
        for one in raw[name]:
            if one and (found := quoted(one["quote"])):
                getattr(draft, name).append({"value": one["value"].strip(), "quote": found})
    for name in ("happened_on", "effective_from"):
        if raw[name] and (found := quoted(raw[name]["quote"])):
            day = _day(raw[name]["value"])
            if day and not (name == "happened_on" and published and str(day) > published):
                setattr(draft, name, str(day))
    for number in raw["quantities"]:
        found = quoted(number["quote"])
        if not found:
            continue
        # The number is read here, by code. The model only points at the words. Its
        # unit comes from the quote, in case the model left "crore" out.
        parsed = {(q.low, q.high, q.unit): q for q in quantities(found)
                  if find_quote(q.words, number["words"]) or find_quote(number["words"], q.words)}
        if len(parsed) == 1:
            q, = parsed.values()
            draft.quantities.append({"name": number["name"], "words": q.words, "low": q.low,
                                     "high": q.high, "unit": q.unit, "quote": found})
        else:
            reading.facts -= 1
            reading.dropped += 1
    reading.drafts.append(draft)


def _day(text):
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-",
                      "\u00a0": " "})


def find_quote(text, quote):
    """The words of a quote exactly as they stand in the text, or None. Case,
    spaces and the shape of quotation marks may differ. Nothing else may."""
    plain, places = _plain(text)
    wanted, _ = _plain(quote.strip().strip("\"'“”‘’").rstrip(".… "))
    wanted = wanted.strip()
    if not re.search(rf"[{LETTER}]", wanted):
        return None
    for hit in re.finditer(re.escape(wanted), plain):
        start, end = hit.span()
        # "5" must not be found inside "15" or "1.5", nor "bid" inside "forbid".
        if not (_joined(plain, start) or _joined(plain, end)):
            return text[places[start]:places[end - 1] + 1]
    return None


def _joined(text, i):
    """Is there no word boundary just before position i?"""
    if not 0 < i < len(text):
        return False
    word = rf"[{LETTER}]"
    if re.match(word, text[i - 1]) and re.match(word, text[i]):
        return True
    return bool(re.fullmatch(r"\d[.,]\d", text[max(0, i - 2):i + 1])
                or re.fullmatch(r"\d[.,]\d", text[max(0, i - 1):i + 2]))


def _plain(text):
    """Lower case, one space at a time, and where each character came from."""
    out, places = [], []
    for i, char in enumerate(text):
        char = char.translate(SAME)
        if char.isspace():
            if out and out[-1] == " ":
                continue
            char = " "
        out.append(char.lower()[:1] or char)
        places.append(i)
    return "".join(out), places
