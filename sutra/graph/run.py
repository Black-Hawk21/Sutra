"""Fills the map from new texts: links from news and filings, cards from reports."""
import hashlib
import json
import re
from dataclasses import dataclass

from .. import clock
from ..clean.entities import makers_of
from ..clean.run import documents
from ..events.extract import find_quote
from ..events.run import TIER_ORDER, prepare
from ..llm import InvalidReply, ModelError
from ..llm.client import BudgetExceeded
from ..llm.prompts import template
from .cards import PROMPT as CARD
from .cards import read_card, store_card, subject_company, subjects
from .nodes import Nodes, load_nodes, plain
from .read import IDEAS, LINKS, imagine, read_links, store_links
from .store import add_proof

OWN = re.compile(r"\b(?:its|their|his|her|our|my|your|whose) own\b")       # says nothing about owning


@dataclass
class Result:
    read: int = 0                  # texts read for links
    cards: int = 0                 # reports read for a card
    copies: int = 0
    skipped: int = 0               # nothing about links in them
    failed: int = 0
    links: int = 0                 # found in texts, already known or not
    new: int = 0
    dropped: int = 0
    lines: int = 0                 # of cards
    waiting: int = 0
    stopped: str = ""


def run_graph(db, intake, book, vocabulary, version, client, model, as_of, limit=None, now=clock.now):
    """Reads texts available by as_of that were not read for links before. model may be
    None: then only the common names are loaded and the waiting texts are counted."""
    clock.aware(as_of)
    load_nodes(db, vocabulary)
    result, nodes, makers = Result(), Nodes(db, vocabulary, as_of), makers_of(db, as_of)
    seen = {r["doc_id"] for r in db.query("SELECT doc_id FROM graph_reading")}
    reports, texts = [], []
    for doc in documents(db, version, as_of):
        if doc["doc_id"] in seen or not intake["feeds"].get(doc["feed"], {}).get("send_to_ai", False):
            continue
        # A summary proves nothing, so no link may rest on it.
        company = subject_company(doc["text"], nodes.names, makers) if doc["source_tier"] == "official" else None
        if doc["evidence_allowed"] and company and len(
                subjects(doc["text"], vocabulary)) >= vocabulary.reading["subjects_for_a_card"]:
            reports.append((doc, company))
        elif doc["evidence_allowed"] and worth_reading(doc["text"], nodes, vocabulary):
            texts.append(doc)
        elif model is not None:
            _note(db, doc, "links", "no_links", now)
            result.skipped += 1
    if model is None:
        result.waiting = len(reports) + len(texts)
        return result
    first = lambda d: (TIER_ORDER[d["source_tier"]], d["available_at"], d["doc_id"])
    left = lambda name: vocabulary.reading[name] if limit is None else min(limit, vocabulary.reading[name])
    maker = f"{model.model}, {{}}".format
    room = left("cards_per_run")
    for doc, company in sorted(reports, key=lambda x: first(x[0])):
        if result.stopped or result.cards + result.failed >= room:
            result.waiting += 1
            continue
        name = db.query("SELECT canonical FROM entity WHERE entity_id = :c", c=company)[0]["canonical"]
        reader = maker(f"{CARD} v{template(CARD)[2]}")
        try:
            reading = read_card(client, model, vocabulary, nodes, company, name, doc["text"], doc["doc_id"],
                                doc["available_at"])
        except InvalidReply as problem:
            _note(db, doc, "card", "failed", now, reader, detail=str(problem)[:300])
            result.failed += 1
            continue
        except (ModelError, BudgetExceeded) as problem:
            result.stopped, result.waiting = str(problem), result.waiting + 1
            continue
        with db.transaction():
            store_card(db, doc, company, reading, reader, _day(doc))
            _finish(db, doc, "card", reading, len(reading.lines), reader, now)
        result.cards += 1
        result.lines += len(reading.lines)
        result.dropped += len(reading.dropped)
    room = left("links_per_run")
    for doc in sorted(texts, key=first):
        if _add_copy(db, version, doc, now):
            result.copies += 1
            continue
        if result.stopped or result.read >= room:
            result.waiting += 1
            result.stopped = result.stopped or f"the limit of {room} texts a run was reached"
            continue
        text, _, _ = prepare(doc, book)
        reader = maker(f"{LINKS} v{template(LINKS)[2]}")
        try:
            reading = read_links(client, model, vocabulary, nodes, text, doc["doc_id"], _day(doc).isoformat(),
                                 doc["available_at"])
        except InvalidReply as problem:
            _note(db, doc, "links", "failed", now, reader, detail=str(problem)[:300])
            result.failed += 1
            continue
        except (ModelError, BudgetExceeded) as problem:
            result.stopped, result.waiting = str(problem), result.waiting + 1
            continue
        with db.transaction():
            result.new += store_links(db, vocabulary, doc, reading, _day(doc))
            _finish(db, doc, "links", reading, len(reading.links), reader, now)
        result.read += 1
        result.links += len(reading.links)
        result.dropped += len(reading.dropped)
    return result


def _day(doc):
    """From when a text can speak for the world: the day it was published."""
    return clock.ist_day(doc["published_at"] or doc["available_at"])


def worth_reading(text, nodes, vocabulary):
    """Costs no request. The rule is written above link_words in graph.yaml."""
    low = f" {OWN.sub('', text.lower())} "
    hints = sum(w in low for w in vocabulary.body["link_words"])
    if not hints:
        return False
    if nodes.names.find(text):
        return True
    spelled = f" {plain(text)} "
    things = {n for (kind, word), n in nodes.words.items() if kind != "place" and f" {word} " in spelled}
    return len(things) >= 2 or (len(things) == 1 and hints >= 2)


def _add_copy(db, version, doc, now):
    """A copy of a text that was read backs the same links, in the words it repeats. It
    is no new origin. Returns whether it was a copy."""
    if not db.query("SELECT 1 AS x FROM graph_reading g JOIN clean_document c ON c.doc_id = g.doc_id WHERE "
                    "c.clean_version = :v AND c.story_id = :s AND g.status = 'read' AND g.kind = 'links' LIMIT 1",
                    v=version, s=doc["story_id"]):
        return False
    rows = db.query(
        "SELECT DISTINCT v.edge_id, v.quote, v.stance FROM edge_evidence v JOIN clean_document c ON c.doc_id = v.doc_id "
        "AND c.clean_version = :v WHERE c.story_id = :s ORDER BY v.edge_id, v.quote", v=version, s=doc["story_id"])
    with db.transaction():
        for row in rows:
            quote = find_quote(doc["text"], row["quote"]) if row["quote"] else None
            if quote:
                add_proof(db, row["edge_id"], doc, quote, row["stance"] == "supports")
        _note(db, doc, "links", "copy", now)
    return True


def _finish(db, doc, kind, reading, found, reader, now):
    detail = "; ".join(f"{reason}: {what[:100]}" for reason, what in reading.dropped)
    _note(db, doc, kind, "read", now, reader, found, len(reading.dropped), detail[:2000])
    for new, old in reading.looks_like:
        item = f"{new} looks like {old}. If they are one thing: python -m sutra graph --merge {new} {old}"
        code = hashlib.sha256(item.encode()).hexdigest()
        if not db.query("SELECT 1 AS x FROM event_review WHERE review_id = :r", r=code):
            db.insert("event_review", review_id=code, doc_id=doc["doc_id"], reason="two names on the map look alike",
                      item=item, found_at=now())


def _note(db, doc, kind, status, now, reader=None, found=0, dropped=0, detail=""):
    db.insert("graph_reading", doc_id=doc["doc_id"], kind=kind, status=status, read_at=now(), reader=reader,
              found=found, dropped=dropped, detail=detail)


def imagine_cards(db, vocabulary, client, model, as_of, most, sectors=None, now=clock.now):
    """Ideas for companies that have none yet. Yields (company, kept, dropped)."""
    load_nodes(db, vocabulary)
    nodes = Nodes(db, vocabulary, as_of)
    maker = f"{model.model}, {IDEAS} v{template(IDEAS)[2]}"
    asked = [json.loads(r["request"])["instructions"] for r in db.query(
        "SELECT request FROM llm_call WHERE prompt_name = :p AND error IS NULL", p=IDEAS)]
    companies = db.query("SELECT DISTINCT e.entity_id, e.canonical FROM entity e JOIN security s ON s.issuer_id = e.entity_id "
                         "WHERE s.exchange = 'NSE' ORDER BY e.entity_id")
    left = [c for c in companies if not any(f"{c['canonical']}, an Indian company" in question for question in asked)]
    for c in left[:most]:
        with db.transaction():
            kept, dropped = imagine(db, client, model, vocabulary, nodes, c["entity_id"], c["canonical"],
                                    (sectors or {}).get(c["entity_id"], ""), now(), maker)
        yield c["canonical"], kept, dropped
