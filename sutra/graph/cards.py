"""Company cards (Section 9.4): what would change the profit of one company. A card is
read from the company's own reports. Its lines become links on the map, so the card of
any day can be drawn again from the map."""
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field

from .. import clock
from ..clean.text import passages
from ..events.extract import find_quote, screen
from ..text.claims import sentence_of
from .nodes import kind_of
from .read import range_of, strength_of
from .store import add_link, add_proof, links

PROMPT = "p3_card"
PAGE = re.compile(r"\[page (\d+)\]")
# field: (relation, the company's side, kind of the other side, what its share means)
FIELDS = {
    "product": ("MAKES", "src", "product", "sales"), "customer": ("BUYS", "dst", "group", "sales"),
    "input": ("USES_INPUT", "src", "input", "costs"), "place": ("SELLS_IN", "src", "place", "sales"),
    "plant": ("HAS_PLANT_IN", "src", "place", "output"), "rule": (None, "dst", "policy", None),
    "price": None, "margin": None, "risk": None}
RULES = ("REQUIRES", "FUNDS", "TAXES", "RESTRICTS")
ALONE = {"price": 1, "margin": 1, "risk": -1}          # lines that are not links: is more of it good?
MOST_CHANGES = 20


@dataclass
class CardReading:
    lines: list = field(default_factory=list)          # dicts, in the order of the reply
    changes: list = field(default_factory=list)        # (what, effect, line)
    dropped: list = field(default_factory=list)
    looks_like: list = field(default_factory=list)


def subject_company(text, names, makers):
    """The company a report is about: named more than all others together, or None."""
    count = Counter()
    for hit in names.find(text):
        company = makers.get(hit.entity_id, hit.entity_id)
        if company.startswith("company:"):
            count[company] += hit.mentions
    if not count:
        return None
    company, most = count.most_common(1)[0]
    return company if most > sum(count.values()) - most else None


def subjects(text, vocabulary):
    """Which parts of a card a text speaks about."""
    low = text.lower()
    return {name for name, words in vocabulary.body["card_words"].items() if any(w in low for w in words)}


def best_passages(text, vocabulary):
    """The pieces of a long report that belong on a card, in their own order. Each keeps
    the number of its page."""
    pieces, page = [], None
    for i, piece in enumerate(passages(text)):
        marks = PAGE.findall(piece)
        shown = piece if page is None or piece.startswith("[page") else f"[page {page}] {piece}"
        page = marks[-1] if marks else page
        score = len(subjects(piece, vocabulary)) + min(3, 0.5 * piece.count("%"))
        pieces.append((score, -i, shown))
    chosen, room = [], vocabulary.reading["card_words"]
    for score, place, piece in sorted(pieces, reverse=True):
        length = len(piece.split())
        if score > 0 and length <= room:
            chosen.append((-place, piece))
            room -= length
    return "\n[...]\n".join(piece for _, piece in sorted(chosen))


def card_schema():
    text, maybe = {"type": "string"}, {"type": ["string", "null"]}

    def record(properties):
        return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}
    return record({
        "lines": {"type": "array", "items": record({
            "field": {"type": "string", "enum": list(FIELDS)}, "name": text, "share": maybe,
            "share_of": {"type": "string", "enum": ["sales", "costs", "output", "other"]}, "relation": maybe,
            "quote": text})},
        "outside_changes": {"type": "array", "items": record({
            "change": text, "line": {"type": "integer"}, "pushes": {"type": "string", "enum": ["up", "down"]}})}})


def read_card(client, model, vocabulary, nodes, company_id, company, text, doc_id, when, max_tokens=8000):
    """text: the whole report. Only its best passages are sent."""
    text = screen(text)[0]
    reply = client.ask(model, PROMPT, card_schema(), max_tokens=max_tokens, inputs={"company": company},
                       documents={"doc_id": doc_id, "passages": best_passages(text, vocabulary)})
    reading, kept = CardReading(), {}
    for number, raw in enumerate(reply["lines"], 1):
        line = _line(raw, vocabulary, nodes, company_id, text, when, reading.dropped)
        if line and not any((x["field"], x["node"] or x["item"], x["value"]) == (
                line["field"], line["node"] or line["item"], line["value"]) for x in reading.lines):
            reading.lines.append(line)
        if line:
            kept[number] = next(x for x in reading.lines if (x["field"], x["node"] or x["item"]) == (
                line["field"], line["node"] or line["item"]))
    for raw in reply["outside_changes"][:MOST_CHANGES]:
        line, what = kept.get(raw["line"]), " ".join(raw["change"].split())[:120]
        # The model says what moves. Whether that helps is worked out here (principle P1).
        if line and what and not re.search(r"\b(?:share|stock) price\b", what, re.IGNORECASE):
            reading.changes.append((what, line["sign"] * (1 if raw["pushes"] == "up" else -1), line))
    reading.looks_like, nodes.looks_like = nodes.looks_like, []
    return reading


def _line(raw, vocabulary, nodes, company_id, text, when, dropped):
    def drop(reason):
        dropped.append((reason, f"{raw['field']} {raw['name']}: {raw['quote'][:160]}"))

    quote = find_quote(text, raw["quote"])
    if quote is None:
        return drop("the quote is not in the report")
    named = lambda q: nodes.named_in(q, raw["name"], (FIELDS[raw["field"]] or (0, 0, "product"))[2], text)
    if not named(quote):
        quote = sentence_of(text, quote)
        if raw["field"] not in ALONE and not named(quote):
            return drop("the quote does not name it")
    line = {"field": raw["field"], "item": raw["name"].strip()[:120], "node": None, "rel": None, "sign": None, "value": None,
            "high": None, "unit": None, "quote": quote, "page": page_of(text, quote)}
    if raw["field"] in ALONE:
        line["sign"] = ALONE[raw["field"]]
        low, high, unit = range_of(raw["share"], quote) or (None, None, None)
        if (raw["field"] == "price" and unit not in (None, "percent", "number")) or (
                raw["field"] == "margin" and unit == "percent"):
            scale = 100 if unit == "percent" else 1
            line |= {"value": low / scale, "high": high / scale, "unit": unit}
        return line if line["value"] is not None or raw["field"] == "risk" else drop("no price or margin in the quote")
    rel, side, kind, means = FIELDS[raw["field"]]
    if raw["field"] == "rule":
        rel = raw["relation"]
        if rel not in RULES:
            return drop("the report does not say what the rule does")
    # "Exports" is called a customer by some reports and a place by others. The map decides.
    other = nodes.known(raw["name"], ("place",), quote) if raw["field"] == "customer" else None
    if other:
        rel, side, kind = "SELLS_IN", "src", "place"
    node = other or nodes.find(raw["name"], kind, quote, when)
    if node is None or node == company_id:
        return drop("too vague")
    ends = (company_id, node) if side == "src" else (node, company_id)
    if not vocabulary.allows(rel, *map(kind_of, ends)):
        return drop(f"{rel} cannot link these")
    value, unit = strength_of(raw["share"] and {"words": raw["share"], "out_of": None, "means": raw["share_of"]}, quote,
                              [means])
    return line | {"node": node, "rel": rel, "ends": ends, "sign": vocabulary.sign(rel, kind_of(ends[1])),
                   "value": value, "high": value, "unit": unit}


def page_of(text, quote):
    marks = PAGE.findall(text[:text.find(quote)])
    return int(marks[-1]) if marks else None


def store_card(db, doc, company_id, reading, maker, day):
    """Writes the lines of one report. Each line about a thing is a link too."""
    ids = {}
    for line in reading.lines:
        edge_id = None
        if line["node"]:
            src, dst = line["ends"]
            edge_id = add_link(db, src, line["rel"], dst, line["sign"], day, strength=line["value"], unit=line["unit"])
            add_proof(db, edge_id, doc, line["quote"])
        body = "\0".join((doc["doc_id"], company_id, line["field"], line["node"] or line["item"], repr(line["value"])))
        ids[id(line)] = line_id = f"line-{hashlib.sha256(body.encode()).hexdigest()[:20]}"
        db.insert("card_line", line_id=line_id, company_id=company_id, field=line["field"], item=line["item"],
                  value=line["value"], high=line["high"], unit=line["unit"], edge_id=edge_id, doc_id=doc["doc_id"],
                  page=line["page"], quote=line["quote"], known_from=doc["available_at"])
    for what, effect, line in dict(((c[0], id(c[2])), c) for c in reading.changes).values():
        db.insert("card_driver", company_id=company_id, change=what, effect=effect, line_id=ids[id(line)], maker=maker,
                  known_from=doc["available_at"])


# ---------- the card as it was on one day ----------
@dataclass
class Card:
    company_id: str
    name: str
    as_of: object
    report: object = None                 # when the newest report became known
    links: list = field(default_factory=list)          # Link, proven ones first
    others: list = field(default_factory=list)         # card_line rows without a link: price, margin, risk
    pages: dict = field(default_factory=dict)          # edge_id: page
    helps: list = field(default_factory=list)          # (what, "line" or "idea")
    hurts: list = field(default_factory=list)


def card(db, vocabulary, company_id, as_of):
    clock.aware(as_of)
    name = db.query("SELECT canonical FROM entity WHERE entity_id = :c", c=company_id)
    if not name:
        raise ValueError(f"there is no company {company_id}")
    out = Card(company_id, name[0]["canonical"], as_of)
    out.links = links(db, vocabulary, as_of, about=company_id)
    rows = db.query("SELECT * FROM card_line WHERE company_id = :c AND known_from <= :t ORDER BY known_from DESC, field, "
                    "line_id", c=company_id, t=as_of)
    out.report = rows[0]["known_from"] if rows else None
    out.pages = {r["edge_id"]: r["page"] for r in reversed(rows) if r["edge_id"]}
    out.others = [r for r in rows if r["edge_id"] is None and r["known_from"] == out.report]
    names_of = _names(db)
    for link in out.links:
        if link.usable:
            for what, effect in changes_of(link, company_id, names_of):
                (out.helps if effect > 0 else out.hurts).append((what, "line"))
    for r in db.query("SELECT d.change, d.effect FROM card_driver d WHERE d.company_id = :c AND d.known_from <= :t "
                      "ORDER BY d.known_from DESC, d.change", c=company_id, t=as_of):
        (out.helps if r["effect"] > 0 else out.hurts).append((r["change"], "idea"))
    return out


def _names(db):
    return {r["entity_id"]: r["canonical"] for r in db.query("SELECT entity_id, canonical FROM entity")}


# relation: (words when there is more of the other end, words when there is less)
WORDS = {"MAKES": ("more demand for {}", "less demand for {}"), "BUYS": ("{} buy more", "{} buy less"),
         "USES_INPUT": ("dearer {}", "cheaper {}"), "SELLS_IN": ("growth in {}", "a slump in {}"),
         "HAS_PLANT_IN": ("smooth work in {}", "a strike, flood or shutdown in {}"),
         "SUPPLIES": ("more output at {}", "less output at {}"), "COMPETES_WITH": ("a stronger {}", "a weaker {}"),
         "TAXES": ("higher {}", "lower {}"), "RESTRICTS": ("stricter {}", "looser {}"), "REQUIRES": ("stricter {}", "looser {}"),
         "FUNDS": ("a bigger {}", "a smaller {}"), "OWNS_SHARE": ("a better year at {}", "a worse year at {}"),
         "DISTRIBUTES": ("more demand for {}", "less demand for {}")}


def changes_of(link, company_id, names):
    """What an outside change at the other end of a link does to the company: rules, no model."""
    # Its own purchases, owners and suppliers do not move its sales.
    wrong_way = link.dst if link.rel in ("OWNS_SHARE", "SUPPLIES") else link.src if link.rel == "BUYS" else None
    if link.rel not in WORDS or wrong_way == company_id:
        return []
    other = names[link.dst if link.src == company_id else link.src]
    more, less = WORDS[link.rel]
    return [(more.format(other), link.sign), (less.format(other), -link.sign)]
