"""The event engine (Stage 3). First every waiting text is read by the model, then
the events are placed in time order. Only the first part needs a network."""
import hashlib
import json
from dataclasses import dataclass, field

from .. import clock
from ..clean.entities import OTHER, Names, active_edges
from ..clean.run import documents
from ..connectors.text import tier_of
from ..llm import InvalidReply, ModelError
from ..llm.client import BudgetExceeded
from ..llm.prompts import template
from .extract import PROMPT, find_quote, read, screen
from .novelty import (
    Step,
    Story,
    choose_story,
    find_story,
    load_stories,
    make_record,
    new_step,
    second_house,
    step_id,
)
from .stage import enough

TIER_ORDER = {"official": 0, "measured": 1, "news": 2, "social": 3}
# Words from the list that make a text half relevant. Official texts are short and
# rarely about sport, so one word is enough there.
WORDS_NEEDED = {"official": 1, "measured": 1, "news": 2, "social": 2}


@dataclass
class Result:
    read: int = 0
    copies: int = 0
    skipped: int = 0           # not about anything the system follows
    failed: int = 0
    new_steps: list = field(default_factory=list)
    facts: int = 0
    dropped: int = 0
    review: int = 0
    warnings: int = 0
    waiting: int = 0           # left for the next run
    not_allowed: int = 0       # from feeds that may not go to the model
    stopped: str = ""          # why reading ended early


def run_events(db, intake, config, book, version, client, model, as_of, limit=None, now=clock.now):
    """Reads texts available by as_of that were not read before. client and model
    may be None: then nothing is read, and only the counts are given."""
    clock.aware(as_of)
    result = Result()
    waiting = _waiting(db, intake, version, as_of, result)
    if model is None:
        result.waiting = len(waiting)
        return result
    limit = book.reading["texts_per_run"] if limit is None else limit
    names = Names(db, as_of)
    makers = {e["dst"]: e["src"] for e in active_edges(db, as_of, rels=("MAKES",))}
    reader = f"{model.model}, {PROMPT} v{template(PROMPT)[2]}"
    readings, done = [], 0
    for doc in sorted(waiting, key=lambda d: (TIER_ORDER[d["source_tier"]], d["available_at"],
                                              d["doc_id"])):
        if not _relevant(doc, names, book, config):
            _note(db, doc, "not_relevant", now, "names nothing the system follows")
            result.skipped += 1
            continue
        if _said_before(db, version, doc, book, [r[0] for r in readings if r[1]]):
            readings.append((doc, None))
            continue
        if done >= limit:
            result.waiting += 1
            result.stopped = result.stopped or f"the limit of {limit} texts a run was reached"
            continue
        if result.stopped:
            result.waiting += 1
            continue
        text, cut, hostile = _prepare(doc, book)
        published = clock.ist_day(doc["published_at"] or doc["available_at"]).isoformat()
        try:
            reading = read(client, model, book, text, doc["doc_id"], published)
        except InvalidReply as problem:
            _note(db, doc, "failed", now, str(problem)[:300], reader=reader)
            result.failed += 1
            continue
        except (ModelError, BudgetExceeded) as problem:
            result.stopped, result.waiting = str(problem), result.waiting + 1
            continue
        done += 1
        reading.cut, reading.hostile = cut, hostile
        readings.append((doc, reading))
    ask = choose_story(client, model, lambda doc_id: next((r["text"] for r in db.query(
        "SELECT text FROM clean_document WHERE doc_id = :d AND clean_version = :v", d=doc_id,
        v=version)), ""))
    for doc, reading in sorted(readings, key=lambda r: (r[0]["available_at"], r[0]["doc_id"])):
        try:
            if reading is None:
                _add_copy(db, version, doc, now)
                result.copies += 1
            else:
                _place(db, intake, book, version, doc, reading, names, makers, ask, reader, now,
                       result)
        except (ModelError, BudgetExceeded) as problem:
            # The reply that was already paid for is stored, so nothing is lost.
            result.stopped, result.waiting = str(problem), result.waiting + 1
    return result


def _waiting(db, intake, version, as_of, result):
    seen = {r["doc_id"] for r in db.query("SELECT doc_id FROM event_reading")}
    waiting = []
    for doc in documents(db, version, as_of):
        if doc["doc_id"] in seen:
            continue
        if intake["feeds"].get(doc["feed"], {}).get("send_to_ai", False):
            waiting.append(doc)
        else:
            result.not_allowed += 1
    return waiting


def _relevant(doc, names, book, config):
    """Rule EVT-5: also about companies we do not follow. Costs no request."""
    if names.find(doc["text"]):
        return True
    text = " " + doc["text"].lower()
    hits = sum(any(mark + word in text for mark in (" ", "\n", "(", '"', "-"))
               for word in book.body["relevant_words"])
    relevance = min(1.0, 0.5 * hits / WORDS_NEEDED[doc["source_tier"]])
    return relevance >= config["event"]["min_relevance"]


def _said_before(db, version, doc, book, in_hand):
    """Is this a copy of a text that was read, without much more to say?"""
    lengths = [len(d["text"].split()) for d in in_hand if d["story_id"] == doc["story_id"]
               and d["available_at"] <= doc["available_at"]]
    lengths += [len(r["text"].split()) for r in db.query(
        "SELECT c.text FROM clean_document c JOIN event_reading e ON e.doc_id = c.doc_id "
        "JOIN raw_document r ON r.doc_id = c.doc_id WHERE c.clean_version = :v "
        "AND c.story_id = :s AND e.status = 'read' AND r.available_at <= :t",
        v=version, s=doc["story_id"], t=doc["available_at"])]
    return bool(lengths) and (len(doc["text"].split())
                              <= book.reading["reread_if_longer"] * max(lengths))


def _prepare(doc, book):
    """The text as the model may see it: without words aimed at it, and not too
    long. (text, was it cut, the words taken out)."""
    text, hostile = screen(doc["text"])
    limit, count, end = book.reading["words_per_text"], 0, len(text)
    if len(text.split()) > limit:
        for i, char in enumerate(text):
            if char.isspace() and i and not text[i - 1].isspace():
                count += 1
                if count == limit:
                    end = i
                    break
    return text[:end], end < len(text), hostile


def _place(db, intake, book, version, doc, reading, names, makers, ask, reader, now, result):
    """Decides where each event of a text belongs, then writes them together."""
    when = doc["available_at"]
    stories = load_stories(db, book, version, when)
    steps, evidence = [], []
    drafts = sorted(reading.drafts, key=lambda d: (not d.background,
                                                   book.stage(d.kind, d.stage).rank))
    source = {"tier": tier_of(doc["publisher"], intake["publishers"]), "origin": doc["origin_id"],
              "usable": doc["evidence_allowed"], "doc_id": doc["doc_id"]}
    for order, draft in enumerate(drafts):
        found = _companies(draft, names, makers)
        companies = {c for c in found if c.startswith("company:")}
        story = find_story(draft, companies, stories, book, when,
                           lambda d, s: ask(d, s, doc["doc_id"]))
        draft = second_house(draft, story, book)
        new = new_step(draft, story, book)
        if new is None:
            same = [s for s in story.steps if s.stage == draft.stage]
            if same:
                evidence.append((same[-1].event_id, draft.quote))
                same[-1].evidence.append({**source, "quote": draft.quote})
            continue
        what, before, after = new
        code = step_id(doc["doc_id"], draft)
        step = Step(f"evt-{code}", story.thread_id if story else f"story-{code}", draft.kind,
                    draft.stage, when, before, after,
                    make_record(draft, companies, what, order, doc, reader),
                    [{**source, "quote": draft.quote}])
        if any(s.event_id == step.event_id for s, _ in steps):
            continue
        # A later event in the same text must see this one as it now stands.
        step.confirmed = enough(book.stage(step.kind, step.stage).needs,
                                {(source["tier"], source["origin"])} if source["usable"] else set())
        steps.append((step, found))
        stories.setdefault(step.thread_id, Story(step.thread_id, [])).steps.append(step)
        evidence.append((step.event_id, draft.quote))
    with db.transaction():
        for step, found in steps:
            db.insert("event", event_id=step.event_id, thread_id=step.thread_id,
                      **{"class": step.kind}, stage=step.stage, available_at=when,
                      prob_before=step.prob_before, prob_after=step.prob_after,
                      record=json.dumps(step.record, ensure_ascii=False, sort_keys=True))
            for entity_id, known_from in found.items():
                db.insert("event_entity", event_id=step.event_id, entity_id=entity_id,
                          known_from=max(when, known_from))
        for event_id, quote in dict(reversed(evidence)).items():
            if not db.query("SELECT 1 AS x FROM event_evidence WHERE event_id = :e AND doc_id = :d",
                            e=event_id, d=doc["doc_id"]):
                db.insert("event_evidence", event_id=event_id, doc_id=doc["doc_id"], quote=quote,
                          known_from=when)
        for words in reading.hostile:
            db.insert("text_warning", doc_id=doc["doc_id"], words=words[:500], found_at=now())
        for reason, item in reading.review:
            code = hashlib.sha256("\0".join((doc["doc_id"], reason, item)).encode()).hexdigest()
            if not db.query("SELECT 1 AS x FROM event_review WHERE review_id = :r", r=code):
                db.insert("event_review", review_id=code, doc_id=doc["doc_id"], reason=reason,
                          item=item, found_at=now())
        _note(db, doc, "read", now, "read only the start of a long text" if reading.cut else "",
              reader, len(steps), reading.facts, reading.dropped)
    result.read += 1
    result.new_steps += [step for step, _ in steps]
    result.facts += reading.facts
    result.dropped += reading.dropped
    result.review += len(reading.review)
    result.warnings += len(reading.hostile)


def _add_copy(db, version, doc, now):
    """A copy adds evidence to the steps whose words it repeats. No model needed."""
    with db.transaction():
        rows = db.query(
            "SELECT DISTINCT v.event_id, v.quote FROM event_evidence v JOIN clean_document c "
            "ON c.doc_id = v.doc_id AND c.clean_version = :v WHERE c.story_id = :s "
            "AND v.known_from <= :t ORDER BY v.event_id, v.quote", v=version, s=doc["story_id"],
            t=doc["available_at"])
        added = set()
        for row in rows:
            quote = find_quote(doc["text"], row["quote"]) if row["quote"] else None
            if quote and row["event_id"] not in added:
                added.add(row["event_id"])
                db.insert("event_evidence", event_id=row["event_id"], doc_id=doc["doc_id"],
                          quote=quote, known_from=doc["available_at"])
        _note(db, doc, "copy", now, f"repeats {len(added)} known steps")


def _companies(draft, names, makers):
    """{entity: when we knew the name}, for the companies and products named."""
    facts = [*draft.fields.values(), *draft.parties]
    text = "\n".join([draft.quote, *(f["quote"] for f in facts), *(f["value"] for f in facts)])
    found = {}
    for hit in names.find(text):
        found[hit.entity_id] = min(found.get(hit.entity_id, hit.known_from), hit.known_from)
        maker = makers.get(hit.entity_id)
        if maker:
            found[maker] = min(found.get(maker, hit.known_from), hit.known_from)
    return {k: v for k, v in found.items() if not k.startswith(OTHER + ":")}


def _note(db, doc, status, now, detail, reader=None, events=0, facts=0, dropped=0):
    db.insert("event_reading", doc_id=doc["doc_id"], status=status, read_at=now(), reader=reader,
              events=events, facts=facts, facts_dropped=dropped, detail=detail)


def starts_search(step, config):
    """May this step start a search for linked companies in phase 6? It must be
    shown to be true, be news, and surprise enough (rule EVT-4)."""
    return (step.confirmed and not step.record["background"] and "stage" in step.record["new"]
            and abs(step.surprise) >= config["event"]["min_abs_surprise"])
