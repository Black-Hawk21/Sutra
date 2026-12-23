"""The text engine (Stage 4) for news and filings. Texts are taken in time order.
For each one: write down what is expected, then read it, then see what changed."""
from collections import Counter
from dataclasses import dataclass, field, replace

from .. import clock
from ..clean.entities import Names, active_edges
from ..clean.run import documents
from ..events.run import TIER_ORDER, prepare
from ..llm import InvalidReply, ModelError
from ..llm.client import BudgetExceeded
from ..llm.prompts import template
from .beliefs import Ledger
from .claims import BESIDE, PROMPT, Source, read_claims, to_row
from .mask import compare, mask
from .sources import check_claims, marks_of, salt, store_profiles


@dataclass
class Result:
    read: int = 0
    copies: int = 0
    skipped: int = 0               # names none of our companies
    failed: int = 0
    claims: int = 0
    dropped: int = 0
    effects: Counter = field(default_factory=Counter)
    expected: int = 0              # expectations written before a text was read
    settled: int = 0               # claims that turned out right or wrong
    audited: int = 0
    waiting: int = 0
    stopped: str = ""


def run_claims(db, intake, config, book, lists, version, client, model, as_of, limit=None, now=clock.now):
    """Reads texts available by as_of that name a company we follow. book: the event
    settings, for the length limit and the search for copies. model may be None."""
    clock.aware(as_of)
    result = Result()
    seen = {r["doc_id"] for r in db.query("SELECT doc_id FROM claim_reading")}
    names = Names(db, as_of)
    makers = {e["dst"]: e["src"] for e in active_edges(db, as_of, rels=("MAKES",))}
    chosen = []
    for doc in documents(db, version, as_of):
        if doc["doc_id"] in seen or not intake["feeds"].get(doc["feed"], {}).get("send_to_ai", False):
            continue
        companies = companies_in(doc["text"], names, makers, lists.reading["companies_per_text"])
        if companies:
            chosen.append((doc, companies))
        elif model is not None:
            _note(db, doc, "no_company", now)
            result.skipped += 1
    if model is None:
        result.waiting = len(chosen)
        return result
    limit = lists.reading["texts_per_run"] if limit is None else limit
    chosen.sort(key=lambda x: (TIER_ORDER[x[0]["source_tier"]], x[0]["available_at"], x[0]["doc_id"]))
    left = []                                 # official texts come first when requests are few
    for doc, companies in chosen:
        if said_before(db, version, doc, book, [d for d, _ in left]):
            _note(db, doc, "copy", now)
            result.copies += 1
        else:
            left.append((doc, companies))
    result.waiting = max(0, len(left) - limit)
    if result.waiting:
        result.stopped = f"the limit of {limit} texts a run was reached"
    ledger = Ledger(db, lists, config, now)
    reader = f"{model.model}, {PROMPT} v{template(PROMPT)[2]}"
    todo = sorted(left[:limit], key=lambda x: (x[0]["available_at"], x[0]["doc_id"]))
    for i, (doc, companies) in enumerate(todo):
        text, cut, _ = prepare(doc, book)
        published = clock.ist_day(doc["published_at"] or doc["available_at"])
        source = Source(doc["publisher"], doc["source_tier"], published, salt(db))
        # Rule TXT-5: first the expectations, then the text that tests them.
        result.expected += sum(ledger.expect(c, doc["available_at"]) for c in companies)
        try:
            reading = read_claims(client, model, lists, names, companies, text, doc["doc_id"], source)
        except InvalidReply as problem:
            _note(db, doc, "failed", now, reader, detail=str(problem)[:300])
            result.failed += 1
            continue
        except (ModelError, BudgetExceeded) as problem:
            result.stopped, result.waiting = str(problem), result.waiting + len(todo) - i
            break
        _store(db, ledger, doc, reading, marks_of(doc, lists), reader, now, result,
               "read only the start of a long text" if cut else "")
        if int(doc["doc_id"][:8], 16) / 2 ** 32 < lists.reading["masked_share"]:
            try:
                _audit(db, client, model, lists, names, companies, makers, text, doc, source, reading,
                       reader, now)
                result.audited += 1
            except (ModelError, BudgetExceeded, InvalidReply):
                pass                                    # the audit must never cost us the reading
    result.settled = check_claims(db, lists, as_of)
    store_profiles(db, lists, config, version, as_of)
    return result


def companies_in(text, names, makers, most):
    """{company: the names this text uses for it and its products}, most named first."""
    found, count = {}, Counter()
    for hit in names.find(text):
        company = makers.get(hit.entity_id, hit.entity_id)
        if company.startswith("company:"):
            found.setdefault(company, []).append(hit.alias)
            count[company] += hit.mentions
    return {c: found[c] for c, _ in sorted(count.items(), key=lambda x: (-x[1], x[0]))[:most]}


def said_before(db, version, doc, book, in_hand):
    """Is this a copy of a text that was read, from a source as good, without much
    more to say? A copy in a listed paper is read again when we only had a blog's."""
    rank = TIER_ORDER[doc["source_tier"]]
    lengths = [len(d["text"].split()) for d in in_hand if d["story_id"] == doc["story_id"]]
    lengths += [len(r["text"].split()) for r in db.query(
        "SELECT c.text, c.source_tier FROM clean_document c JOIN claim_reading e ON e.doc_id = c.doc_id "
        "WHERE c.clean_version = :v AND c.story_id = :s AND e.status = 'read'",
        v=version, s=doc["story_id"]) if TIER_ORDER[r["source_tier"]] <= rank]
    return bool(lengths) and len(doc["text"].split()) <= book.reading["reread_if_longer"] * max(lengths)


def _store(db, ledger, doc, reading, marks, reader, now, result, detail):
    """Writes the claims of one text and what each one did, all or nothing."""
    moment, effects = now(), Counter()
    order = {"fact": 0, "guidance": 1, "forecast": 2, "opinion": 3}
    # What had been expected comes before the result that tests it. Then the firmest first.
    claims = sorted((replace(c, marks=(*c.marks, *marks)) for c in reading.claims),
                    key=lambda c: (BESIDE not in c.marks, order.get(c.modality, 4)))
    with db.transaction():
        for claim in claims:
            row = to_row(claim, doc, moment)
            db.insert("claim", **row)
            effect = ledger.apply(row["claim_id"], claim, doc)
            db.insert("claim_effect", claim_id=row["claim_id"], effect=effect.kind, reason=effect.reason)
            effects[effect.kind] += 1
        for reason, quote in reading.dropped:
            detail += f"; {reason}: {quote[:80]}" if detail else f"{reason}: {quote[:80]}"
        _note(db, doc, "read", now, reader, len(claims), len(reading.dropped), detail[:2000])
    result.read += 1
    result.claims += len(claims)
    result.dropped += len(reading.dropped)
    result.effects += effects


def _audit(db, client, model, lists, names, companies, makers, text, doc, source, plain, reader, now):
    hidden, cover = mask(text, names, companies, makers)
    code = {f"company:{letter[-1].lower()}": c for c, letter in cover.items()}      # an id would give the name away
    second = read_claims(client, model, lists, names, {k: [cover[c]] for k, c in code.items()}, hidden,
                         doc["doc_id"], Source(source.outlet, source.tier, None, source.salt))
    same, shift = compare(plain.claims, [replace(c, company_id=code[c.company_id]) for c in second.claims])
    db.insert("mask_audit", doc_id=doc["doc_id"], read_at=now(), reader=reader, claims_plain=len(plain.claims),
              claims_masked=len(second.claims), claims_same=same, lean_shift=shift)


def _note(db, doc, status, now, reader=None, claims=0, dropped=0, detail=""):
    db.insert("claim_reading", doc_id=doc["doc_id"], status=status, read_at=now(), reader=reader,
              claims=claims, dropped=dropped, detail=detail)
