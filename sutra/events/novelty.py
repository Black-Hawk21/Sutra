"""Places each event in a story, and decides whether it is new (Section 7.3).

A story ("thread" in the paper) is one outcome followed over time. A step is new
when it takes the story to a stage it has not reached, or brings a new number.
Repeats only add evidence. A story that failed can start again: the first step
after a failure opens a new attempt in the same story (rule EVT-2)."""
import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from ..clean.entities import simple
from ..clean.text import WORD
from ..clock import aware
from .extract import screen
from .stage import FAILED, enough, family

STORY_PROMPT = "p12_story"
CLEAR = 0.8                 # share of topic words that settles it without asking the model
MAX_CANDIDATES = 10
EXCERPT = 400               # letters of a text that show the model what a story is about
AMENDMENT = re.compile(r"\b(\d+)(?:st|nd|rd|th)\s+amendment\b", re.IGNORECASE)
HOUSES = {"lower": re.compile(r"lok sabha|lower house|house of the people|vidhan sabha|"
                              r"legislative assembly|लोक ?सभा", re.IGNORECASE),
          "upper": re.compile(r"rajya sabha|upper house|council of states|vidhan parishad|"
                              r"legislative council|राज्य ?सभा", re.IGNORECASE)}
ONE_HOUSE, BOTH_HOUSES = "passed_one_house", "passed_both_houses"
# Words that say nothing about WHICH law, order or company is meant.
COMMON = set("""the and for with from into that this will would has have had been were was its their new
bill bills act acts law laws amendment order orders contract contracts government govt state states central
centre union india indian minister ministry cabinet parliament house lok rajya sabha assembly company
companies limited crore lakh rupees rs worth passed passes pass introduced introduces won wins win
awarded signed announced announces approved approves said says year years month about over under against
votes vote per cent percent first second plan plans proposal proposed""".split())


@dataclass
class Step:
    """One row of the event table, with its evidence as known at one moment."""
    event_id: str
    thread_id: str
    kind: str
    stage: str
    available_at: datetime
    prob_before: float
    prob_after: float
    record: dict
    evidence: list = field(default_factory=list)   # rows: doc, tier, origin, usable, quote
    confirmed: bool = False

    @property
    def surprise(self):
        return self.prob_after - self.prob_before


@dataclass
class Story:
    thread_id: str
    steps: list                                    # oldest first

    @property
    def kind(self):
        return self.steps[0].kind

    @property
    def news(self):
        """Steps that were news when they came, not things recalled later."""
        return [s for s in self.steps if not s.record["background"]]

    def current(self):
        """(news since the last confirmed failure, was there a failure). A failed
        law can be brought back, and then the same stages count again."""
        news = self.news
        for i in range(len(news) - 1, -1, -1):
            if news[i].confirmed and news[i].stage == FAILED:
                return news[i + 1:], True
        return news, False

    @property
    def now(self):
        """The step the story stands at: the newest confirmed one, else the newest."""
        moved = [s for s in self.news if "stage" in s.record["new"]]
        return ([s for s in moved if s.confirmed] or moved or self.steps)[-1]

    @property
    def surprise_since_start(self):
        """For a link found late (rule EVT-6): the change since the story began."""
        return self.now.prob_after - (self.news or self.steps)[0].prob_before


def load_stories(db, book, version, as_of):
    """{thread_id: Story}, holding only what was known at as_of (rule ARC-1)."""
    steps = {r["event_id"]: Step(r["event_id"], r["thread_id"], r["class"], r["stage"],
                                 r["available_at"], r["prob_before"], r["prob_after"],
                                 json.loads(r["record"]))
             for r in db.query('SELECT event_id, thread_id, "class", stage, available_at, '
                               "prob_before, prob_after, CAST(record AS TEXT) AS record FROM event "
                               "WHERE available_at <= :t", t=aware(as_of))}
    for row in db.query(
            "SELECT v.event_id, v.doc_id, v.quote, v.known_from, c.source_tier AS tier, "
            "c.origin_id AS origin, c.publisher, c.quality_flags FROM event_evidence v "
            "JOIN clean_document c ON c.doc_id = v.doc_id AND c.clean_version = :v "
            "WHERE v.known_from <= :t ORDER BY v.known_from, v.doc_id", v=version, t=as_of):
        if row["event_id"] in steps:
            row["usable"] = not {"partial", "no_main_text"} & set(json.loads(row["quality_flags"]))
            steps[row["event_id"]].evidence.append(row)
    stories = {}
    for step in sorted(steps.values(), key=lambda s: (s.available_at, s.record.get("order", 0),
                                                      s.event_id)):
        if step.record.get("engine") != "sutra":
            continue                               # written by something else, such as the demo
        stage = book.stage(step.kind, step.stage)
        step.confirmed = stage is not None and enough(stage.needs, {
            (e["tier"], e["origin"]) for e in step.evidence if e["usable"]})
        stories.setdefault(step.thread_id, Story(step.thread_id, [])).steps.append(step)
    return stories


# ---------- which story ----------
def topic(draft_or_record):
    """The words that tell one story from another, without years and numbers."""
    get = (draft_or_record.get if isinstance(draft_or_record, dict)
           else lambda k, d=None: getattr(draft_or_record, k, d))
    fields = get("fields", {})
    about = fields.get("object") or fields.get("action") or {"value": ""}
    text = " ".join([about["value"], *(p["value"] for p in get("places", []))])
    words = {w.lower() for w in WORD.findall(text)}
    words = {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in words}
    return {w for w in words if len(w) > 2 and w not in COMMON and not w[0].isdigit()}


def likeness(a, b):
    """Share of the smaller set of topic words that the other has too."""
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def find_story(draft, companies, stories, book, when, ask_model):
    """The story this event belongs to, or None for a new one. companies: the
    listed companies it names. ask_model decides unclear cases."""
    mine, name, candidates = topic(draft), _object(draft.fields), []
    numbers = _amendments(draft.fields, draft.quote)
    for story in stories.values():
        if not _open(story, draft, book, when):
            continue
        theirs, others, actors, objects, known = set(), set(), set(), set(), set()
        for step in story.steps:
            objects.add(_object(step.record["fields"]))
            known |= _amendments(step.record["fields"], step.record["quote"])
            theirs |= topic(step.record)
            others |= set(step.record["companies"])
            actors.add(simple(step.record["fields"].get("actor", {}).get("value", "")))
        same_company = bool(companies & others)
        if family(draft.kind) in ("corporate", "supply") and not same_company:
            actor = simple(draft.fields.get("actor", {}).get("value", ""))
            if companies and others or actor not in actors:
                continue                           # another company's story
        alike, shared = likeness(mine, theirs), len(mine & theirs)
        if draft.kind == story.kind:
            if not shared and not same_company and not numbers & known:
                continue
        elif shared < 2 or alike < 0.5:
            continue
        # The same law or full name settles it. So does most of the same wording.
        named = bool(numbers & known) or any(_same_name(name, other) for other in objects)
        sure = draft.kind == story.kind and (
            named or alike >= CLEAR and shared >= 2 - same_company)
        candidates.append((sure, alike, story.steps[-1].available_at, story.thread_id, story))
    candidates.sort(key=lambda c: c[:4], reverse=True)
    if not candidates:
        return None
    if candidates[0][0] and not (len(candidates) > 1 and candidates[1][0]):
        return candidates[0][-1]
    return ask_model(draft, [c[-1] for c in candidates[:MAX_CANDIDATES]])


def _object(fields):
    return simple(fields.get("object", {}).get("value", ""))


def _amendments(fields, quote):
    """Numbers of the laws an event names. "The 132nd Amendment Bill" and
    "Constitution (132nd Amendment) Bill, 2026" are one law."""
    text = " ".join([quote, *(f"{f['value']} {f['quote']}" for f in fields.values())])
    return set(AMENDMENT.findall(text))


def _same_name(a, b):
    """Are these the same full name, give or take "the" and a year?"""
    first, second = ({w for w in name.split() if w != "the" and not re.fullmatch(r"(19|20)\d\d", w)}
                     for name in (a, b))
    return len(first) >= 3 and first == second


def _open(story, draft, book, when):
    """Can this story still take the event?"""
    if family(story.kind) != family(draft.kind):
        return False
    quiet = when - story.steps[-1].available_at
    if not timedelta(0) <= quiet <= timedelta(days=book.story_days(draft.kind)):
        return False
    now = story.now
    if now.prob_after == 1.0 or (now.stage == FAILED and book.ladder(now.kind) != "law"):
        # Finished. This quarter's results are not a new step of last quarter's.
        return quiet <= timedelta(days=book.body["closed_after_days"])
    return True


def choose_story(client, model, text_of):
    """Asks the model which of a few stories an event belongs to. text_of(doc_id)
    gives a text. Names alone are not enough: that the 131st and the 132nd Amendment
    both change the number of seats can only be seen in the texts."""
    def start(doc_id):
        text = " ".join(screen(text_of(doc_id))[0].split())
        return text[:EXCERPT].rsplit(" ", 1)[0] if len(text) > EXCERPT else text

    def ask(draft, stories, doc_id):
        lines = [f"NEW EVENT: {draft.kind}, {draft.stage}: {draft.summary}. "
                 f"From: \"{start(doc_id)}\"", "OPEN STORIES:"]
        sources = [doc_id]
        for i, story in enumerate(stories, 1):
            now = story.now
            sources.append(now.record["doc_id"])
            lines.append(f"{i}. {story.kind}, {now.stage}, {now.available_at:%d %b %Y}: "
                         f"{now.record['summary']}. From: \"{start(now.record['doc_id'])}\"")
        text = "\n".join(lines)
        reply = client.ask(model, STORY_PROMPT, {
            "type": "object", "additionalProperties": False, "required": ["story"],
            "properties": {"story": {"type": "integer", "minimum": 0, "maximum": len(stories)}}},
            documents={"event_id": hashlib.sha256(text.encode()).hexdigest()[:16], "stories": text},
            max_tokens=200, sources=sources)
        return stories[reply["story"] - 1] if reply["story"] else None
    return ask


# ---------- what is new ----------
def house_of(fields, quote):
    """Which house acted: lower, upper, or None."""
    for text in (fields.get("actor", {}).get("value", ""), quote):
        found = sorted((hit.start(), name) for name, words in HOUSES.items()
                       if (hit := words.search(text)))
        if found:
            return found[0][1]
    return None


def second_house(draft, story, book):
    """A text that says "the Rajya Sabha passed the bill" reports one house. Only the
    story knows that the other house had passed it before."""
    if (story is None or draft.stage != ONE_HOUSE or draft.background
            or book.stage(draft.kind, BOTH_HOUSES) is None):
        return draft
    mine = house_of(draft.fields, draft.quote)
    others = {house_of(s.record["fields"], s.record["quote"]) for s in story.current()[0]
              if s.stage == ONE_HOUSE and s.confirmed}
    if mine and others - {mine, None}:
        return replace(draft, stage=BOTH_HOUSES, read_as=ONE_HOUSE)
    return draft


def new_step(draft, story, book):
    """(what is new, chance before, chance after), or None when the event only
    repeats something known."""
    stage = book.stage(draft.kind, draft.stage)
    after = stage.probability
    if draft.background:
        if story and any(s.stage == draft.stage for s in story.steps):
            return None
        return ["stage"], after, after             # the market knew it already
    since, failed_before = story.current() if story else ([], False)
    sure = [s for s in since if s.confirmed]
    if stage.name == FAILED and failed_before and not sure:
        return None                                # the same failure, told again
    here = [s for s in since if s.stage == stage.name]
    if here:
        fresh = _new_numbers(draft, story)
        return (["number"], here[-1].prob_after, here[-1].prob_after) if fresh else None
    known = sure[-1].prob_after if sure else 0.0
    if stage.name == FAILED:
        return ["stage"], known or book.before_failing(draft.kind), after
    if any(book.stage(s.kind, s.stage).rank > stage.rank for s in sure
           if book.ladder(s.kind) == book.ladder(draft.kind)):
        return None                                # an earlier step, told again
    # The stage before this one must have been reached in public. So its chance is
    # the least that was known, even when we did not see it happen.
    return ["stage"], min(after, max(known, stage.before)), after


def _new_numbers(draft, story):
    seen = [(q["low"], q["high"], q["unit"]) for s in story.steps for q in s.record["quantities"]]

    def known(q):
        return any(q["unit"] == unit and abs(q["low"] - low) <= 0.02 * abs(low)
                   and abs(q["high"] - high) <= 0.02 * abs(high) for low, high, unit in seen)
    return [q for q in draft.quantities if not known(q)]


def make_record(draft, companies, new, order, doc, reader):
    return {"engine": "sutra", "summary": draft.summary, "quote": draft.quote, "new": new,
            "background": draft.background, "fields": draft.fields, "parties": draft.parties,
            "places": draft.places,
            "quantities": draft.quantities, "happened_on": draft.happened_on,
            "effective_from": draft.effective_from, "companies": sorted(companies), "order": order,
            "doc_id": doc["doc_id"], "reader": reader,
            **({"read_as": draft.read_as} if draft.read_as else {})}


def step_id(doc_id, draft):
    key = "\0".join((doc_id, draft.kind, draft.stage, draft.summary, str(draft.background)))
    return hashlib.sha256(key.encode()).hexdigest()[:16]
