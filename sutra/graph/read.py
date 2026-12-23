"""Reads links from a text with the model, and keeps only what the text shows.

The model names two things and points at words. This code finds the quote, checks that
it names both, reads the number, and gives the link its sign (principle P1)."""
import re
from dataclasses import dataclass, field

from .. import clock
from ..clean.units import quantities
from ..events.extract import find_quote
from ..text.claims import ITSELF, sentence_of
from .nodes import kind_of
from .store import add_link, add_proof, end_link, links

LINKS, IDEAS = "p14_links", "p15_ideas"
SHARES = ("sales", "costs", "owned", "output", "members", "rate")
LONGEST = 60
# "Will supply" is not yet a link, whatever the model says.
PLANNED = re.compile(r"\b(?:will|would|(?-i:may)|might|could|plans? to|expects? to|expected to|likely to|proposes?|proposed|"
                     r"bids?|in talks|considering|aims? to|intends? to|if)\b|सकता|योजना", re.IGNORECASE)
MORE = {"more": 1, "fewer": -1}
RULES_OF_STATE = ("REQUIRES", "TAXES", "RESTRICTS", "FUNDS")
# A rule that was made is a fact, even when it starts later.
DECIDED = re.compile(r"\b(?:notified|notifies|passed|enacted|gazetted|came into force|comes into force)\b", re.IGNORECASE)
# "X supplies Y, which takes 40% of everything the firm sells": Y's part of X's sales.
PART_OF_SALES = re.compile(r"\b(?:takes|buys) (\d+(?:\.\d+)?\s?(?:%|per ?cent)) of (?:everything|all|what|the firm's|"
                           r"the supplier's)\b[^.%]{0,30}?\b(?:sells|sales|makes|output)\b", re.IGNORECASE)


@dataclass
class Found:
    """One link as read from one text, checked."""
    src: str
    rel: str
    dst: str
    sign: int
    strength: float | None
    unit: str | None
    holds: str
    quote: str
    numbers: list = field(default_factory=list)        # other figures: (words, value, unit)


@dataclass
class LinkReading:
    links: list = field(default_factory=list)
    dropped: list = field(default_factory=list)        # (reason, quote)
    looks_like: list = field(default_factory=list)


def _thing(vocabulary):
    return {"type": "object", "additionalProperties": False, "required": ["name", "kind"], "properties": {
        "name": {"type": "string"}, "kind": {"type": "string", "enum": list(vocabulary.body["kinds"])}}}


def link_schema(vocabulary):
    maybe, text = {"type": ["string", "null"]}, {"type": "string"}
    return {"type": "object", "additionalProperties": False, "required": ["links"], "properties": {"links": {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["src", "rel", "dst", "number", "holds", "more", "quote"],
            "properties": {
                "src": _thing(vocabulary), "rel": {"type": "string", "enum": list(vocabulary.relations)},
                "dst": _thing(vocabulary),
                "number": {"type": ["object", "null"], "additionalProperties": False,
                           "required": ["words", "out_of", "means"],
                           "properties": {"words": text, "out_of": maybe,
                                          "means": {"type": "string", "enum": list(vocabulary.body["numbers"])}}},
                "holds": {"type": "string", "enum": ["now", "ended", "denied", "planned"]},
                "more": maybe, "quote": text}}}}}


def read_links(client, model, vocabulary, nodes, text, doc_id, published, when, max_tokens=5000):
    """text: already cleaned by `screen`. when: from when new names are known."""
    most = vocabulary.reading["links_per_text"]
    reply = client.ask(
        model, LINKS, link_schema(vocabulary), max_tokens=max_tokens,
        inputs={"published": published, "relation_list": vocabulary.relation_list(), "most": most,
                "kind_list": vocabulary.kind_list(), "number_list": _indent(vocabulary.number_list())},
        documents={"doc_id": doc_id, "text": text})
    reading, seen = LinkReading(), set()
    for raw in reply["links"][:most]:
        found = _check(raw, vocabulary, nodes, text, when, reading.dropped)
        if found and (key := (found.src, found.rel, found.dst, found.strength, found.holds)) not in seen:
            seen.add(key)
            reading.links.append(found)
    reading.looks_like, nodes.looks_like = nodes.looks_like, []
    return reading


def _indent(lines):
    return "\n".join("    " + line for line in lines.split("\n"))


def _check(raw, vocabulary, nodes, text, when, dropped):
    def drop(reason):
        dropped.append((reason, f"{raw['src']['name']} {raw['rel']} {raw['dst']['name']}: {raw['quote'][:160]}"))

    planned_by_model = raw["holds"] == "planned"
    if planned_by_model and not (raw["rel"] in RULES_OF_STATE and DECIDED.search(raw["quote"])
                                 and not PLANNED.search(raw["quote"])):
        return None                                    # not wrong, only not yet a link
    holds = "now" if planned_by_model else raw["holds"]
    quote = find_quote(text, raw["quote"])
    if quote is None:
        return drop("the quote is not in the text")
    planned, ends = PLANNED.search(quote), []
    for side in ("src", "dst"):
        name, kind = raw[side]["name"], raw[side]["kind"]
        named = lambda q, name=name, kind=kind: nodes.named_in(q, name, kind, text) or (
            ITSELF.fullmatch(name.strip()) and ITSELF.search(q))
        # The model may shorten its quote. The sentence around it still counts.
        if not named(quote):
            quote = sentence_of(text, quote)
        if not named(quote):
            return drop("the quote does not name both things")
        node = nodes.find(name, kind, text, when)
        if node is None:
            return drop(f"{name[:60]!r} is too vague")
        ends.append(node)
    if len(quote.split()) > LONGEST:
        return drop("the quote is too long to show one link")
    src, dst = ends
    if src == dst:
        return drop("both ends are the same thing")
    if not vocabulary.allows(raw["rel"], kind_of(src), kind_of(dst)):
        return drop(f"{raw['rel']} cannot link a {kind_of(src)} to a {kind_of(dst)}")
    if holds == "now" and planned:
        return None
    sign = vocabulary.sign(raw["rel"], kind_of(dst)) or MORE.get(raw["more"])
    if sign is None:
        return drop("the text does not say whether there will be more or fewer")
    strength, unit = strength_of(raw["number"], quote, vocabulary.relations[raw["rel"]]["numbers"])
    used = {raw["number"]["words"]} if raw["number"] and strength is not None else set()
    if strength is None and raw["rel"] == "SUPPLIES":
        sentence = sentence_of(text, quote)
        said = PART_OF_SALES.search(sentence)
        if said and len([q for q in quantities(sentence) if q.unit == "percent"]) == 1:
            strength, unit = strength_of({"words": said[1], "out_of": None, "means": "sales"}, sentence, ["sales"])
            quote, used = sentence, {said[1]}
    others = [(q.words, (q.low + q.high) / 2, q.unit) for q in quantities(quote)
              if q.unit != "number" and not any(find_quote(w, q.words) for w in used)]
    return Found(src, raw["rel"], dst, sign, strength, unit, holds, quote, others)


def strength_of(number, quote, allowed):
    """(value, what it is), or (None, None) when the words do not settle it. "132 of 538"
    is divided here, by code (MAT-1)."""
    if not number or number["means"] not in allowed:
        return None, None
    one = _one(number["words"], quote)
    if one is None:
        return None, None
    means, value = number["means"], (one.low + one.high) / 2
    if means in SHARES or means == "growth":
        if one.unit == "percent":
            value /= 100
        elif number["out_of"] and one.unit == "number":
            total = _one(number["out_of"], quote)
            if total is None or total.unit != "number" or not 0 < value <= total.low:
                return None, None
            value /= total.low
        else:
            return None, None
        return (value, means) if means == "growth" or 0 <= value <= 1 or means == "rate" else (None, None)
    if means == "units":
        return (value, means) if one.unit == "number" and value > 0 else (None, None)
    return (value, one.unit) if one.unit not in ("percent", "number") else (None, None)       # money


def range_of(words, quote):
    """(low, high, unit) for "14% to 22%" or one number, or None."""
    fits = [q for q in quantities(quote) if words and (find_quote(q.words, words) or find_quote(words, q.words))]
    if not fits or len(fits) > 2 or len({q.unit for q in fits}) != 1:
        return None
    return min(q.low for q in fits), max(q.high for q in fits), fits[0].unit


def _one(words, quote):
    """The one number of the quote that these words point at."""
    fits = {(q.low, q.high, q.unit): q for q in quantities(quote)
            if find_quote(q.words, words) or find_quote(words, q.words)}
    return next(iter(fits.values())) if len(fits) == 1 else None


def store_links(db, vocabulary, doc, reading, day):
    """Writes the links of one text. Returns how many are new to the map."""
    new = 0
    for f in reading.links:
        now = links(db, vocabulary, doc["available_at"], about=f.src, rel=f.rel)
        old = next((x for x in now if (x.src, x.dst) == (f.src, f.dst)), None)
        if f.holds in ("ended", "denied"):
            edges = _true_on(db, old.edges, day) if old else []
            if not edges:
                continue                               # nothing to contradict
            for edge_id in edges:
                add_proof(db, edge_id, doc, f.quote, supports=False)
            if f.holds == "ended":
                again = next((x for x in links(db, vocabulary, doc["available_at"], about=f.src, rel=f.rel)
                              if (x.src, x.dst) == (f.src, f.dst)), None)
                if again and again.status == "doubted" and not _said_later(db, edges, day):   # it is over
                    again.edges = edges
                    end_link(db, again, day, "a text says that it has ended", doc["available_at"])
            continue
        edge_id = add_link(db, f.src, f.rel, f.dst, f.sign, day, strength=f.strength, unit=f.unit)
        add_proof(db, edge_id, doc, f.quote)
        for words, value, unit in f.numbers:
            if not db.query("SELECT 1 AS x FROM edge_number WHERE edge_id = :e AND doc_id = :d AND words = :w",
                            e=edge_id, d=doc["doc_id"], w=words):
                db.insert("edge_number", edge_id=edge_id, doc_id=doc["doc_id"], words=words, value=value, unit=unit,
                          known_from=doc["available_at"])
        new += old is None
    return new


def _true_on(db, edges, day):
    """Of these rows, the ones that had started by that day. An old text says nothing
    about a link that started after it."""
    return [r["edge_id"] for r in db.query("SELECT edge_id FROM edge WHERE edge_id = ANY(CAST(:ids AS TEXT[])) AND "
                                           "valid_from <= :v ORDER BY edge_id", ids=edges, v=day)]


def _said_later(db, edges, day):
    """Does a text that was published after that day still speak of the link?"""
    return bool(db.query(
        "SELECT 1 AS x FROM edge_evidence v JOIN raw_document d ON d.doc_id = v.doc_id WHERE v.stance = 'supports' AND "
        "v.edge_id = ANY(CAST(:ids AS TEXT[])) AND CAST(COALESCE(d.published_at, d.available_at) AS DATE) > :v LIMIT 1",
        ids=edges, v=day))


# ---------- ideas: links from general knowledge, without any proof (Section 9.2) ----------
def idea_schema(vocabulary):
    text = {"type": "string"}
    return {"type": "object", "additionalProperties": False, "required": ["links"], "properties": {"links": {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["src", "rel", "dst", "why", "sure"],
            "properties": {"src": _thing(vocabulary), "rel": {"type": "string", "enum": list(vocabulary.relations)},
                           "dst": _thing(vocabulary), "why": text,
                           "sure": {"type": "string", "enum": ["common knowledge", "guess"]}}}}}}


def imagine(db, client, model, vocabulary, nodes, company_id, company, sector, when, maker, most=30, max_tokens=5000):
    """Asks what may matter for one company. The answers start with no proof and may not
    be used in a scored chain. Returns (kept, dropped)."""
    reply = client.ask(model, IDEAS, idea_schema(vocabulary), max_tokens=max_tokens, inputs={
        "company": company, "sector": f" in {sector}" if sector else "", "most": most,
        "relation_list": vocabulary.relation_list(), "kind_list": vocabulary.kind_list()})
    kept = dropped = 0
    for raw in reply["links"][:most]:
        ends = [nodes.find(raw[side]["name"], raw[side]["kind"], f"{company} {sector}", when) for side in ("src", "dst")]
        if None in ends or ends[0] == ends[1] or company_id not in ends or not vocabulary.allows(
                raw["rel"], *map(kind_of, ends)) or not (sign := vocabulary.sign(raw["rel"], kind_of(ends[1]))):
            dropped += 1
            continue
        add_link(db, ends[0], raw["rel"], ends[1], sign, clock.ist_day(when), origin="imagined",
                 made=(when, maker, f"{raw['why'].strip()[:300]} ({raw['sure']})"))
        kept += 1
    nodes.looks_like = []
    return kept, dropped
