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
from .periods import current_quarter, ends, read_period, shift

PROMPT = "p8_claims"
OTHER = "other"
MODALITIES = ("fact", "guidance", "forecast", "opinion", "rumour", "joke")
BASES = ("fundamental", "technical", "flow", "none")
BESIDE = "expected_before"          # what was expected, printed beside the news
INHERITED = "period_from_context"   # the period was named by another sentence
NO_PERIOD = "period_not_clear"
BY_CODE = "found_by_code"           # the model left it out
SENTENCE_END = re.compile(r"(?<!\bRs)(?<!\bMr)(?<!\bDr)(?<!\bMs)(?<!\bNo)(?<!\bLtd)(?<!\bvs)[.!?।](?=\s|$)|\n")
TORN = "two_figures"                # the text gives two figures for one thing
ANY = "any"                         # the period of a statement that stays true
MONEY = ("INR", "USD", "EUR", "JPY", "GBP")
UP = re.compile(r"\b(?:rose|ris(?:e|es|ing|en)|gr[eo]w\w*|up|increas\w*|jump\w*|surg\w*|gain\w*|climb\w*|"
                r"higher|expand\w*|improv\w*|soar\w*|advanc\w*)\b|बढ़|बढ|उछ|इजाफ|वृद्धि", re.IGNORECASE)
DOWN = re.compile(r"\b(?:fell|fall\w*|down|declin\w*|drop\w*|slip\w*|shr[iau]nk\w*|contracted|lower|"
                  r"decreas\w*|reduc\w*|slump\w*|plung\w*|tumbl\w*|narrow\w*|dip\w*|eased|slid)\b|गिर|घट|कमी",
                  re.IGNORECASE)
LOSS = re.compile(r"\b(?P<loss>loss(?:es)?)\b|घाट|\bprofits?\b|मुनाफ", re.IGNORECASE)
LOSS_AFTER = re.compile(r"\s*(?:(?:net|operating|quarterly|annual|pre-tax) )*(?:loss\b|का घाट)", re.IGNORECASE)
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
# "Analysts had expected 12%", "against the 12% that was forecast": from before the news.
WAS_EXPECTED = re.compile(
    r"\b(?:had|were|was|been) (?:\w+ )?(?:expect|forecast|estimat|predict|anticipat|project|pencil)\w*"
    r"|\b(?:against|versus|vs\.?|above|below|beat\w*|miss\w*|ahead of|better than|worse than|short of|topp\w+)\b"
    r"[^.;]{0,40}\b(?:estimates?|expectations?|expected|consensus|forecasts?|street)\b", re.IGNORECASE)
MONEY_WORDS = re.compile(r"\b(?:revenues?|turnover|top ?line)\b|राजस्व|\b(?:in|by) value\b", re.IGNORECASE)
UNIT_WORDS = re.compile(r"\b(?:units|vehicles?|cars|volumes?|deliver\w+|di?espatch\w*|tonnes?|registrations?)\b|इकाइ|गाड़ि",
                        re.IGNORECASE)
SALES_WORDS = re.compile(r"\b(?:sales|sold|sells?|selling)\b|बिक्री|बेच", re.IGNORECASE)
# What a plain word means when the model finds no measure for it.
MEANT = {"net profit": ("profit", r"\b(?:profits?|PAT)\b|मुनाफ"), "operating margin": ("margin", r"\bmargins?\b|मार्जिन")}
# Money that was paid back or borrowed is not the size of the debt.
PAID = re.compile(r"\b(?:re-?paid|re-?pay\w*|pre-?pa\w+|paid|retired?|rais\w+|borrow\w*|cleared|add\w*|new loans?)\b|चुका",
                  re.IGNORECASE)
# The figure after "against" or "from" is the one before.
OLD_FIGURE = re.compile(r"\b(?:from|against|versus|vs\.?|compared (?:with|to)|than)\s+(?:an? |the )?"
                        r"(?:(?:net |operating )?(?:loss|profit) of )?$", re.IGNORECASE)
YEAR_AGO = re.compile(r"\b(?:a |one )?year[ -](?:ago|earlier|before|back)\b|\b(?:corresponding|same) (?:period|quarter|month)\b"
                      r"|\blast year\b|\bprevious year\b|पिछले साल", re.IGNORECASE)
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
    reading, seen, before = ClaimReading(), set(), Before()
    raws = [(find_quote(text, raw["quote"]), raw) for raw in reply["claims"][:lists.reading["claims_per_text"]]]
    raws.sort(key=lambda x: _place(text, *x))                      # as they stand in the text
    for quote, raw in raws:
        claim = _check(raw, quote, before, lists, names, own, text, source, reading.dropped)
        if claim and claim.id("") not in seen:
            seen.add(claim.id(""))
            reading.claims.append(claim)
    reading.claims = _together(reading.claims, lists)
    reading.claims += _left_out(reading.claims, text, names)
    return reading


@dataclass
class Before:
    """What the claims before this one were about. A text says "in the September
    quarter" or "vehicles" once, and the sentences after it mean the same."""
    period: dict = field(default_factory=dict)          # by company
    measure: dict = field(default_factory=dict)         # by company and aspect


def _together(claims, lists):
    """What can only be seen from all claims of a text."""
    # A number before the first mention of a period: "Profit up 12%" in a headline.
    only = {}
    for c in claims:
        if c.modality == "fact" and c.period not in (None, ANY):
            only.setdefault(c.company_id, set()).add(c.period)
    claims = [replace(c, period=next(iter(only[c.company_id])), marks=(*c.marks, INHERITED))
              if c.period is None and c.unit != LEVEL and NO_PERIOD not in c.marks and len(only.get(c.company_id, ())) == 1
              and (c.modality == "fact" or BESIDE in c.marks) else c for c in claims]
    # Two different figures for one thing. Nobody can say which is meant, so neither is used.
    figures = {}
    for c in claims:
        if c.unit != LEVEL and c.modality == "fact" and c.period is not None:
            figures.setdefault((c.company_id, c.topic, c.period, c.speaker_key), []).append(c.value)
    torn = {key for key, values in figures.items()
            if max(values) - min(values) > lists.spread(key[1], "exact", max(values, key=abs))}
    claims = [replace(c, marks=(*c.marks, TORN)) if c.modality == "fact"
              and (c.company_id, c.topic, c.period, c.speaker_key) in torn else c for c in claims]
    # A forecast of a figure that the same text reports can only be the old expectation.
    results = {(c.company_id, c.topic, c.period) for c in claims
               if c.modality == "fact" and c.unit != LEVEL and c.period not in (None, ANY)}
    return [
        replace(c, marks=(BESIDE, *c.marks)) if c.modality in ("guidance", "forecast") and BESIDE not in c.marks
        and (c.company_id, c.topic, c.period) in results else c for c in claims]


def _left_out(claims, text, names):
    """What analysts had expected, when the model did not mention it. The surprise is
    measured against this number, so code looks for it as well: a sentence that says so,
    with one figure that no claim holds, beside a reported figure of the same kind."""
    found = []
    for start, end in _sentences(text):
        sentence = text[start:end].strip()
        if not (CROWD_SAID.search(sentence) and WAS_EXPECTED.search(sentence)) or len(sentence.split()) > 60:
            continue
        figures = [q for q in quantities(sentence) if q.unit != "number"]
        for c in claims:                      # figures of this sentence that are read already
            read = next((q for q in figures if abs((q.low + q.high) / 2) == abs(c.value)), None)
            if read and c.unit != LEVEL and start <= text.find(c.quote) < end:
                figures.remove(read)
        up, down = bool(UP.search(sentence)), bool(DOWN.search(sentence))
        if len(figures) != 1 or (up and down):
            continue
        q, = figures
        kinds = (GROWTH,) if q.unit == PERCENT and (up or down) else (GROWTH, PERCENT) if q.unit == PERCENT else (q.unit,)
        facts = [c for c in claims if c.modality == "fact" and c.unit in kinds and c.period is not None
                 and 0 <= text.find(c.quote) < end]
        others = {h.entity_id for h in names.find(sentence) if h.entity_id.startswith("company:")}
        if not facts:
            continue
        told = max(facts, key=lambda c: text.find(c.quote))           # the last one before it
        if others - {told.company_id}:
            continue
        value = (q.low + q.high) / 2
        negative = down if told.unit == GROWTH else told.aspect == "profit" and _is_loss(
            sentence, q.start, q.start + len(q.words))
        found.append(replace(
            told, value=-abs(value) if negative else value, half_range=abs(q.high - q.low) / 2, lean=0.0,
            modality="forecast", speaker=CROWD_SAID.search(sentence)[0], speaker_key="consensus",
            speaker_kind="consensus", quote=sentence, marks=(BESIDE, BY_CODE)))
    return found


def _sentences(text):
    """(start, end) of each sentence."""
    ends = [m.end() for m in SENTENCE_END.finditer(text)]
    return list(zip([0, *ends], [*ends, len(text)]))


def _check(raw, quote, before, lists, names, own, text, source, dropped):
    def drop(reason):
        dropped.append((reason, raw["quote"][:200]))

    if quote is None or len(quote.split()) < 2:
        return drop("the quote is not in the text")
    if len(quote.split()) > 60:
        return drop("the quote is too long to show one claim")
    aspect, unit, value, half, measure, problem = raw["aspect"], LEVEL, float(raw["level"]), 0.0, None, None
    year_ago, aside = None, False                         # aside: a figure of another time, for comparison
    sentence = sentence_of(text, quote)
    if raw["number"]:
        spoken = _spoken_measure(raw, quote, before, source)
        found, problem = _number({**raw["number"], "measure": spoken}, quote, sentence, lists)
        if problem == "contradiction":
            return drop("the model's direction does not fit the words of the quote")
        if problem == "old figure":
            aside, words = True, "" if YEAR_AGO.search(raw["period"] or "") else raw["period"] or ""
            named = read_period(words, source.published) if source.published and find_quote(text, words) else None
            now = before.period.get(raw["company"])
            if raw["modality"] == "fact" and (now or named) and YEAR_AGO.search(sentence):
                problem, year_ago = None, now or named    # "against Rs 580 crore a year earlier"
            elif named and now and named != now:
                problem = None                            # "against 11% in the June quarter"
            else:
                found = None
        if found:
            measure, unit, value, half = found
            aspect = lists.measures[measure]["aspect"]
    kind, key, said_by = _speaker(raw["speaker"], raw["company"], names, own[raw["company"]], text, source)
    if not said_by and kind != "company" and raw["modality"] in ("forecast", "opinion") and CROWD_SAID.search(quote):
        kind, key, said_by = "consensus", "consensus", CROWD_SAID.search(quote)[0]    # the model left the speaker out
    marks = (BESIDE,) if raw["expected_before"] or raw["modality"] == "forecast" and WAS_EXPECTED.search(quote) else ()
    words = None if YEAR_AGO.search(raw["period"] or "") else raw["period"]     # compares, and names no time
    period = _period(words, aspect, unit, raw["modality"], lists, text, source, marks)
    about_now = raw["modality"] == "fact" and not AHEAD.search(quote) or bool(marks)
    if year_ago and period != ANY:
        period = shift(year_ago, -1)
    elif period is None:
        if words and find_quote(text, words):
            marks += (NO_PERIOD,)                    # it names a time that we cannot place
        elif about_now:
            period = before.period.get(raw["company"])
            marks += (INHERITED,) if period else ()
    elif period != ANY and words and about_now and not aside:
        before.period[raw["company"]] = period
    if measure:
        before.measure[raw["company"], aspect] = measure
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
                 raw["basis"], said_by, key, kind, sentence if len(quote.split()) < 5 else quote, marks)


def _place(text, quote, raw):
    """Where a claim stands. Two numbers of one quote stand apart."""
    if quote is None:
        return -1
    words = find_quote(quote, raw["number"]["words"]) if raw["number"] else None
    return text.find(quote) + (quote.find(words) if words else 0)


def sentence_of(text, quote):
    """The sentence around a quote. "to 12.2%" shows little by itself."""
    start = text.find(quote)
    end = start + len(quote)
    ends = [m.end() for m in SENTENCE_END.finditer(text)]
    first = max((e for e in ends if e <= start), default=0)
    last = min((e for e in ends if e >= end), default=len(text))
    found = text[first:last].strip()
    return found if len(found.split()) <= 60 else quote


def _spoken_measure(raw, quote, before, source):
    """Which measure a number is about, by the words of the quote. A quote such as "up
    6% from a year earlier" has none. Then it is what the text was speaking of."""
    given, last = raw["number"]["measure"], before.measure.get((raw["company"], raw["aspect"]))
    if raw["aspect"] == "sales" and (raw["number"]["kind"] == "change" or given == OTHER):
        money, units = bool(MONEY_WORDS.search(quote)), bool(UNIT_WORDS.search(quote))
        if money != units:
            return "revenue" if money else "units sold"
        if raw["number"]["kind"] == "size":
            return given
        if not (money or SALES_WORDS.search(quote)):
            return given if given != OTHER else last or "revenue"
        # "Sales in November": the monthly figures of Indian companies count vehicles or tonnes.
        month = read_period(raw["period"] or "", source.published) if source.published else None
        if not money and re.fullmatch(r"\d{4}-\d\d", month or before.period.get(raw["company"], "")):
            return "units sold"
        return given if given != OTHER else last or "revenue"
    if given != OTHER:
        return given
    named = next((m for m, words in MEANT.items() if raw["aspect"] == words[0] and re.search(words[1], quote, re.I)), None)
    return named or OTHER


def _number(raw, quote, sentence, lists):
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
    # The sentence tells a loss from a profit when the quote is only "of Rs 40 crore".
    at = max(0, sentence.find(quote)) + q.start
    loss = lists.measures[raw["measure"]]["aspect"] == "profit" and _is_loss(sentence, at, at + len(q.words))
    if raw["kind"] == "size" and (re.search(r"\bby\s*$", quote[:q.start], re.I)
                                  or raw["measure"] == "debt" and PAID.search(quote[:q.start])):
        return None, "this is how much it moved, not how big it is"
    old = raw["kind"] == "size" and OLD_FIGURE.search(quote[:q.start])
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
        if old:
            return (raw["measure"], unit, value, half), "old figure"
    return (raw["measure"], unit, value, half), None


def _is_loss(sentence, start, end):
    """"A Rs 40 crore loss", or the nearest word before the number is "loss" and not
    "profit"."""
    if LOSS_AFTER.match(sentence, end):
        return True
    words = list(LOSS.finditer(sentence, 0, start))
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

