"""Reads the claims of one text with the model, and keeps only what the text says.

The model points at words and picks from fixed lists. This code finds the quote,
reads the number and the period, and works out who is speaking (rule TXT-2)."""
import hashlib
import json
import re
from dataclasses import dataclass, field, replace

from ..clean.entities import simple
from ..clean.units import quantities
from ..events.extract import find_quote
from .lists import GROWTH, LEVEL, PERCENT, POINTS
from .periods import current_quarter, ends, read_period

PROMPT = "p8_claims"
OTHER = "other"
MODALITIES = ("fact", "guidance", "forecast", "opinion", "rumour", "joke")
BASES = ("fundamental", "technical", "flow", "none")
BESIDE = "expected_before"          # what was expected, printed beside the news
ANY = "any"                         # the period of a statement that stays true
MONEY = ("INR", "USD", "EUR", "JPY", "GBP")
UP = re.compile(r"\b(?:rose|ris(?:e|es|ing|en)|gr[eo]w\w*|up|increas\w*|jump\w*|surg\w*|gain\w*|climb\w*|"
                r"higher|expand\w*|improv\w*|soar\w*|advanc\w*)\b|बढ़|बढ|उछ|इजाफ|वृद्धि", re.IGNORECASE)
DOWN = re.compile(r"\b(?:fell|fall\w*|down|declin\w*|drop\w*|slip\w*|shr[iau]nk\w*|contracted|lower|"
                  r"decreas\w*|reduc\w*|slump\w*|plung\w*|tumbl\w*|narrow\w*|dip\w*|eased|slid)\b|गिर|घट|कमी",
                  re.IGNORECASE)
LOSS = re.compile(r"\b(?P<loss>loss(?:es)?)\b|घाट|\bprofits?\b|मुनाफ", re.IGNORECASE)
POINTS_AFTER = re.compile(r"\s*(?:percentage[ -]points?|pp|ppts?)\b", re.IGNORECASE)
RUMOUR = re.compile(r"\b(?:reportedly|rumou?rs?|sources (?:said|say|told)|people (?:familiar|aware)|"
                    r"unconfirmed)\b|सूत्र", re.IGNORECASE)
# "Will grow" is not yet a fact, whatever the model says.
AHEAD = re.compile(r"\b(?:will|expects?|expected to|likely to|aims? to|plans? to|targets?|forecasts?|"
                   r"projects|projected|guided|guidance)\b|उम्मीद|अनुमान", re.IGNORECASE)
ITSELF = re.compile(r"(?:the )?(?:company|firm|management|automaker|carmaker|board|कंपनी)", re.IGNORECASE)
UNNAMED = re.compile(r"\b(?:sources?|people|persons?|officials?|insiders?)\b", re.IGNORECASE)
CROWD = re.compile(r"\b(?:analysts|economists|brokerages|the street|consensus|estimates?|poll|survey)\b", re.IGNORECASE)
CROWD_SAID = re.compile(r"\b(?:analysts|economists|brokerages|the street|consensus|street estimates?|"
                        r"market (?:expectations?|estimates?))\b", re.IGNORECASE)
WHOLE = {"", "company", "total", "overall", "consolidated", "group", "whole company", "all"}
FILLER = {"segment", "business", "division", "unit", "sale", "market", "vehicle", "the", "its", "their"}


@dataclass(frozen=True)
class Claim:
    company_id: str
    aspect: str
    topic: str
    unit: str
    value: float
    half_range: float
    lean: float
    period: str | None
    modality: str
    basis: str
    speaker: str                    # as written in the text, or "" for the text itself
    speaker_key: str
    speaker_kind: str
    quote: str
    marks: tuple = ()

    def id(self, doc_id):
        parts = (doc_id, self.company_id, self.topic, str(self.period), self.speaker_key, repr(self.value))
        return "clm-" + hashlib.sha256("\0".join(parts).encode()).hexdigest()[:20]


@dataclass
class ClaimReading:
    claims: list = field(default_factory=list)
    dropped: list = field(default_factory=list)         # (reason, the quote as given)


@dataclass(frozen=True)
class Source:
    """What is known about a text before anyone reads it."""
    outlet: str
    tier: str
    published: object                # a day, or None when it is hidden from the model
    salt: str = ""


def reply_schema(lists, companies):
    text, maybe = {"type": "string"}, {"type": ["string", "null"]}

    def record(properties, null=False):
        return {"type": ["object", "null"] if null else "object", "additionalProperties": False,
                "required": list(properties), "properties": properties}
    return record({"claims": {"type": "array", "items": record({
        "company": {"type": "string", "enum": list(companies)},
        "aspect": {"type": "string", "enum": list(lists.aspects)},
        "part": maybe,
        "number": record({"measure": {"type": "string", "enum": [*lists.measures, OTHER]}, "words": text,
                          "kind": {"type": "string", "enum": ["size", "change"]},
                          "moved": maybe,
                          "compared_with": {"type": "string",
                                            "enum": ["year_ago", "previous_period", "not_stated"]}}, null=True),
        "level": {"type": "integer", "minimum": -2, "maximum": 2},
        "period": maybe,
        "modality": {"type": "string", "enum": list(MODALITIES)},
        "basis": {"type": "string", "enum": list(BASES)},
        "speaker": record({"name": maybe, "organisation": maybe}, null=True),
        "expected_before": {"type": "boolean"},
        "quote": text})}})


def read_claims(client, model, lists, names, companies, text, doc_id, source, max_tokens=6000):
    """companies: {id: the names this text uses}. text: already cleaned by `screen`."""
    listed = "\n".join(f"- {c}: {', '.join(words)}" for c, words in companies.items())
    own = {c: {simple(w) for w in words} for c, words in companies.items()}
    reply = client.ask(
        model, PROMPT, reply_schema(lists, companies), max_tokens=max_tokens,
        inputs={"published": source.published.isoformat() if source.published else "a day not given",
                "companies": listed, "aspect_list": lists.aspect_list(),
                "measure_list": lists.measure_list(), "rubric": lists.rubric(),
                "most": lists.reading["claims_per_text"]},
        documents={"doc_id": doc_id, "text": text})
    reading, seen = ClaimReading(), set()
    for raw in reply["claims"][:lists.reading["claims_per_text"]]:
        claim = _check(raw, lists, names, own, text, source, reading.dropped)
        if claim and claim.id("") not in seen:
            seen.add(claim.id(""))
            reading.claims.append(claim)
    # A forecast of a figure that the same text reports can only be the old expectation.
    results = {(c.company_id, c.topic, c.period) for c in reading.claims
               if c.modality == "fact" and c.unit != LEVEL and c.period not in (None, ANY)}
    reading.claims = [
        replace(c, marks=(BESIDE, *c.marks)) if c.modality in ("guidance", "forecast") and BESIDE not in c.marks
        and (c.company_id, c.topic, c.period) in results else c for c in reading.claims]
    return reading


def _check(raw, lists, names, own, text, source, dropped):
    def drop(reason):
        dropped.append((reason, raw["quote"][:200]))

    quote = find_quote(text, raw["quote"])
    if quote is None or len(quote.split()) < 2:
        return drop("the quote is not in the text")
    if len(quote.split()) > 60:
        return drop("the quote is too long to show one claim")
    aspect, unit, value, half, measure, problem = raw["aspect"], LEVEL, float(raw["level"]), 0.0, None, None
    if raw["number"]:
        found, problem = _number(raw["number"], quote, lists)
        if problem == "contradiction":
            return drop("the model's direction does not fit the words of the quote")
        if found:
            measure, unit, value, half = found
            aspect = lists.measures[measure]["aspect"]
    kind, key, said_by = _speaker(raw["speaker"], raw["company"], names, own[raw["company"]], text, source)
    if not said_by and kind != "company" and raw["modality"] in ("forecast", "opinion") and CROWD_SAID.search(quote):
        kind, key, said_by = "consensus", "consensus", CROWD_SAID.search(quote)[0]    # the model left the speaker out
    marks = (BESIDE,) if raw["expected_before"] else ()
    period = _period(raw["period"], aspect, unit, raw["modality"], lists, text, source, marks)
    modality = raw["modality"]
    # From here the code only ever lowers what a claim may do.
    if modality == "fact" and kind != "company" and RUMOUR.search(quote):
        modality = "rumour"
    if modality == "fact" and (AHEAD.search(quote) or unit != LEVEL and not _over(period, source)):
        modality = "forecast"
    if kind == "unnamed":
        kind, modality = "person", "rumour" if modality != "joke" else modality
    if modality in ("guidance", "forecast"):
        modality = "forecast"
        if kind == "company" or (kind == "official" and not said_by):     # a filing speaks for the company
            modality, kind, key = "guidance", "company", raw["company"]
    topic = f"{measure or aspect}, {unit}"
    if unit in (GROWTH, POINTS) and raw["number"]["compared_with"] == "previous_period":
        topic += " on the period before"
    part = _part(raw["part"], raw["company"], names, text)
    if part:
        topic += f" / {part}"
    if problem:
        marks += ("number_not_used",)
    return Claim(raw["company"], aspect, topic, unit, value, half, float(raw["level"]), period, modality,
                 raw["basis"], said_by, key, kind, quote, marks)


def _number(raw, quote, lists):
    """((measure, unit, value, half range) or None, what is wrong or None)."""
    if raw["measure"] == OTHER:
        return None, "no measure fits"
    fits = {(q.low, q.high, q.unit): q for q in quantities(quote)
            if find_quote(q.words, raw["words"]) or find_quote(raw["words"], q.words)}
    if len(fits) != 1:
        return None, "the number is not clear"
    q, = fits.values()
    sizes, after = lists.measures[raw["measure"]]["as"], quote[q.start + len(q.words):]
    in_points = "bps" in q.words.lower() or "basis point" in q.words.lower() or POINTS_AFTER.match(after)
    value, half, unit = (q.low + q.high) / 2, abs(q.high - q.low) / 2, q.unit
    loss = lists.measures[raw["measure"]]["aspect"] == "profit" and _is_loss(quote, q.start)
    if raw["kind"] == "change":
        if in_points:
            unit = POINTS
        elif unit == PERCENT and sizes != ["percent"]:
            unit = GROWTH
        else:                          # "margin up 2%", or a change in rupees or cars
            return None, "the change has no usable unit"
        if loss:
            return None, "a change of a loss"
        up, down = bool(UP.search(quote)), bool(DOWN.search(quote))
        moved = raw["moved"] or ("up" if up and not down else "down" if down and not up else None)
        if moved not in ("up", "down"):
            return None, "up or down is not clear"
        if (moved == "up" and down and not up) or (moved == "down" and up and not down):
            return None, "contradiction"
        value = -abs(value) if moved == "down" else abs(value)
    else:
        kind = "percent" if unit == PERCENT else "money" if unit in MONEY else "count"
        if kind not in sizes or in_points:
            return None, "this measure has no such size"
        value = -abs(value) if loss else value
    return (raw["measure"], unit, value, half), None


def _is_loss(quote, position):
    """Is the word nearest before the number "loss", and not "profit"?"""
    words = list(LOSS.finditer(quote, 0, position)) or list(LOSS.finditer(quote))[:1]
    return bool(words) and bool(words[-1]["loss"] or words[-1][0] == "घाट")


def _speaker(raw, company, names, own, text, source):
    """(kind, key, words). The person quoted owns the claim, not the newspaper (G16).
    own: the names this text uses for the company the claim is about."""
    given = {k: v.strip() for k, v in (raw or {}).items() if v and v.strip()}
    if not given:
        return source.tier, f"outlet:{source.outlet}", ""
    for one in given.values():
        if ITSELF.fullmatch(one) or simple(one) in own or names.resolve(one, text).entity_id == company:
            return "company", company, ", ".join(given.values())
    said = {k: v for k, v in given.items() if find_quote(text, v)}
    if not said:            # somebody else said it, and the text does not show who
        return "person", f"unclear:{source.outlet}", "not named in the text"
    name, body = said.get("name", ""), said.get("organisation", "")
    words = ", ".join(w for w in (name, body) if w)
    if CROWD.search(words) and not re.search(r"\ban? analyst\b", words, re.IGNORECASE):
        return "consensus", "consensus", words
    if body and not UNNAMED.fullmatch(body):
        return "house", f"house:{simple(body)}", words
    if not name or UNNAMED.search(name):
        return "unnamed", f"unnamed:{source.outlet}", words
    # Rule TXT-8: a person is kept as a salted hash.
    code = hashlib.sha256(f"{source.salt}\0{simple(name)}".encode()).hexdigest()[:20]
    return "person", f"person:{code}", words if source.tier != "social" else "a person"


def _period(words, aspect, unit, modality, lists, text, source, marks):
    if lists.timeless(aspect):
        return ANY
    if source.published is None:
        return None
    ahead = modality in ("guidance", "forecast", "rumour") and BESIDE not in marks
    found = read_period(words, source.published, ahead) if words and find_quote(text, words) else None
    if found is None and unit == LEVEL:       # "demand is strong" is about now
        return current_quarter(source.published)
    return found


def _over(period, source):
    """Is a period finished? A result cannot be a fact before that."""
    return period in (None, ANY) or source.published is None or ends(period) <= source.published


def _part(words, company, names, text):
    """A label that keeps "SUV sales" apart from all sales."""
    if simple(words or "") in WHOLE:
        return None
    entity = names.resolve(words, text).entity_id
    if entity:
        return None if entity == company else entity
    # "SUVs", "the SUV segment" and "SUV sales" are one part.
    parts = [w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in simple(words).split()]
    return " ".join(w for w in parts if w not in FILLER) or None


def to_row(claim, doc, read_at):
    row = {f: getattr(claim, f) for f in Claim.__dataclass_fields__}
    return {**row, "claim_id": claim.id(doc["doc_id"]), "doc_id": doc["doc_id"], "origin_id": doc["origin_id"],
            "outlet": doc["publisher"], "tier": doc["source_tier"], "marks": json.dumps(list(claim.marks)),
            "available_at": doc["available_at"], "read_at": read_at}

