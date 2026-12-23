"""One row per company and trading day with news: what each method says about it,
and what the share did afterwards. The ladder of baselines works on these rows."""
import json
from dataclasses import dataclass, field

from .. import clock
from ..clean.run import documents
from .baselines import word_list
from .claims import BESIDE
from .lists import LEVEL

NO_EVENT = "none"


@dataclass
class Row:
    company_id: str
    entry: int                                    # index of the first day we could trade
    day: object
    available_at: object
    kind: str = NO_EVENT                          # event class
    direction: int = 0                            # of the news: +1, -1, or 0 for neutral
    text: str = ""
    scores: dict = field(default_factory=dict)    # word list, finbert, ai
    claims: dict = field(default_factory=dict)    # aspect: how good the news is
    surprises: dict = field(default_factory=dict) # aspect: against what was expected
    revisions: dict = field(default_factory=dict) # aspect: the change of the belief
    variances: dict = field(default_factory=dict) # aspect: of the belief afterwards
    new: int = 0                                  # claims that told us something
    outcomes: dict = field(default_factory=dict)  # horizon: Outcome
    size: float = float("nan")                    # rupees traded on a usual day
    beside: bool = False                          # relies on an expectation printed beside the result


def observations(db, lists, config, version, as_of, market=None):
    """Every company-day whose texts were read by as_of, oldest first. Copies count
    once. market: adds what the shares did, as far as it was known at as_of."""
    clock.aware(as_of)
    docs = {d["doc_id"]: d for d in documents(db, version, as_of)}
    effects = db.query(
        "SELECT c.*, e.effect, e.reason, b.mean, b.variance, b.revision FROM claim c "
        "JOIN claim_effect e ON e.claim_id = c.claim_id LEFT JOIN belief b ON b.cause_claim = c.claim_id "
        "WHERE c.available_at <= :t ORDER BY c.available_at, c.doc_id, c.claim_id", t=as_of)
    kinds = _kinds(db, as_of)
    groups = {}
    for claim in effects:
        if claim["doc_id"] in docs:
            entry = market.entry(claim["available_at"]) if market else clock.ist_day(claim["available_at"])
            groups.setdefault((claim["company_id"], entry), []).append(claim)
    rows, extra = [], _scores(db)
    for (company, entry), claims in groups.items():
        about = [docs[d] for d in dict.fromkeys(c["doc_id"] for c in claims)]
        first = {}                                # one text per origin
        for doc in about:
            first.setdefault(doc["origin_id"], doc)
        row = Row(company, entry, clock.ist_day(about[0]["available_at"]), about[0]["available_at"])
        row.text = "\n".join(d["text"] for d in first.values())
        row.scores["word list"] = _mean(word_list(d["text"]) for d in first.values())
        for scorer in {s for d in first for s in extra.get((d, company), ())}:
            row.scores[scorer] = _mean(extra[d, company][scorer] for d in first
                                       if scorer in extra.get((d, company), ()))
        found = [kinds[d["doc_id"], company] for d in about if (d["doc_id"], company) in kinds]
        row.kind = max(found)[1] if found else NO_EVENT
        # What analysts expect is the measure of the news, not news itself.
        serious = [c for c in claims if c["effect"] not in ("attention", "held") and c["speaker_kind"] != "consensus"
                   and BESIDE not in json.loads(c["marks"])]
        old = {(c["doc_id"], c["topic"], c["period"]) for c in claims
               if BESIDE in json.loads(c["marks"]) and c["effect"] in ("moved", "opened")}
        row.beside = any((c["doc_id"], c["topic"], c["period"]) in old for c in serious)
        row.claims = _by_aspect(serious, lambda c: c["lean"] / 2)
        row.surprises = _by_aspect(serious, lambda c: _surprise(db, lists, config, c))
        moved = [c for c in serious if c["effect"] == "moved"]
        row.revisions = _by_aspect(moved, lambda c: lists.good(c["topic"]) * c["revision"] / _start(lists, c))
        row.variances = _by_aspect(moved, lambda c: c["variance"] / _start(lists, c) ** 2)
        row.new = sum(c["effect"] in ("moved", "opened") for c in serious)
        total = sum(c["lean"] for c in serious)
        row.direction = (total > 0) - (total < 0)
        if market:
            row.size = market.traded(company, row.available_at)
            named = {c["company_id"] for d in about for c in effects if c["doc_id"] == d["doc_id"]}
            for horizon in config["event_study"]["horizons"]:
                outcome = market.outcome(company, row.available_at, horizon, named - {company})
                if outcome:
                    row.outcomes[horizon] = outcome
        rows.append(row)
    return sorted(rows, key=lambda r: (r.entry, r.company_id))


def _surprise(db, lists, config, claim):
    """The claim against what had been expected, trusting every source alike. None when
    nothing was expected."""
    if claim["period"] is None:
        return None
    rows = db.query(
        "SELECT b.mean FROM belief b LEFT JOIN claim k ON k.claim_id = b.cause_claim WHERE b.company_id = :c "
        "AND b.topic = :p AND b.period = :q AND ((b.as_of <= :t AND (b.cause_claim IS NULL OR k.doc_id <> :d)) "
        "OR (k.doc_id = :d AND k.marks LIKE :beside)) "
        "ORDER BY b.as_of DESC LIMIT 1", c=claim["company_id"], p=claim["topic"], q=claim["period"],
        t=claim["available_at"], d=claim["doc_id"], beside=f'%"{BESIDE}"%')
    if not rows and claim["unit"] != LEVEL:
        return None
    before = rows[0]["mean"] if rows else 0.0
    sd = lists.spread(claim["topic"], "start", before) or 1.0
    return lists.good(claim["topic"]) * (claim["value"] - before) / sd


def _start(lists, claim):
    return lists.spread(claim["topic"], "start", claim["mean"] - claim["revision"]) or 1.0


def _by_aspect(claims, value):
    groups = {}
    for claim in claims:
        found = value(claim)
        if found is not None:
            groups.setdefault(claim["aspect"], []).append(found)
    return {aspect: _mean(values) for aspect, values in groups.items()}


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _kinds(db, as_of):
    """{(text, company): (surprise, event class)} of the largest event step."""
    kinds = {}
    for r in db.query(
            "SELECT v.doc_id, n.entity_id, e.class AS kind, ABS(e.prob_after - e.prob_before) AS size "
            "FROM event e JOIN event_evidence v ON v.event_id = e.event_id JOIN event_entity n "
            "ON n.event_id = e.event_id WHERE e.available_at <= :t AND v.known_from <= :t", t=as_of):
        key = r["doc_id"], r["entity_id"]
        kinds[key] = max(kinds.get(key, (-1.0, "")), (r["size"], r["kind"]))
    return kinds


def _scores(db):
    found = {}
    for r in db.query("SELECT * FROM text_score"):
        name = "ai" if r["scorer"].startswith("ai:") else r["scorer"]
        found.setdefault((r["doc_id"], r["company_id"]), {})[name] = r["score"]
    return found
