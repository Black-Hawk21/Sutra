"""The store of links (Section 9). Every link says when it was true and when we knew it
(rule KG-1). A question about a day is answered with what was known on that day (KG-2)."""
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .. import clock
from ..clean.companies import FEED
from ..events.stage import enough
from .nodes import merges

RANK = {"official": 3, "measured": 3, "news": 2, "social": 1}
USABLE = ("given", "supported", "measured")


@dataclass(frozen=True)
class Proof:
    doc_id: str
    tier: str
    origin_id: str
    quote: str
    known_from: datetime
    supports: bool


@dataclass
class Link:
    """One link as it was known on one day, from all its rows."""
    src: str
    rel: str
    dst: str
    sign: int
    origin: str                          # extracted, or imagined for ever (Section 9.2)
    known_from: datetime
    valid_from: date
    strength: float | None = None
    unit: str | None = None
    status: str = "proposed"             # given, proposed, supported, measured, stale, doubted
    proofs: list = field(default_factory=list)
    edges: list = field(default_factory=list)      # ids of its rows
    why: str = ""

    @property
    def usable(self):
        """May a scored chain use it? An idea without proof may not."""
        return self.status in USABLE


def add_link(db, src, rel, dst, sign, valid_from, *, origin="extracted", strength=None, unit=None, made=None):
    """The row for a link with this strength. Makes it if there is none that was true on
    that day. made: (time, maker, why), for an idea without a document. Returns its id."""
    known = db.query("SELECT e.edge_id, e.strength, e.strength_unit FROM edge e WHERE e.src = :s AND e.rel = :r AND e.dst = :d "
                     "AND e.valid_from <= :v AND NOT EXISTS (SELECT 1 FROM edge_closure c WHERE c.edge_id = e.edge_id "
                     "AND c.valid_to <= :v) ORDER BY e.valid_from, e.edge_id", s=src, r=rel, d=dst, v=valid_from)
    for row in known:
        if (row["strength"] is None and strength is None) or (
                None not in (row["strength"], strength) and row["strength_unit"] == unit
                and abs(row["strength"] - strength) <= 0.0005 * max(1.0, abs(strength))):
            return row["edge_id"]
    body = "\0".join((src, rel, dst, repr(strength), str(unit), valid_from.isoformat()))
    edge_id = f"edge-{hashlib.sha256(body.encode()).hexdigest()[:20]}"
    db.insert("edge", edge_id=edge_id, src=src, rel=rel, dst=dst, sign=sign, origin=origin, strength=strength,
              strength_unit=unit, valid_from=valid_from)
    # An old text that comes in late speaks of the time before the link ended.
    for end in db.query("SELECT c.valid_to, c.known_from, c.reason FROM edge_closure c JOIN edge e ON e.edge_id = c.edge_id "
                        "WHERE e.src = :s AND e.rel = :r AND e.dst = :d AND e.valid_from <= :v AND c.valid_to > :v "
                        "ORDER BY c.valid_to LIMIT 1", s=src, r=rel, d=dst, v=valid_from):
        db.insert("edge_closure", edge_id=edge_id, **end)
    if made:
        db.insert("edge_made", edge_id=edge_id, made_at=made[0], maker=made[1], why=made[2])
    return edge_id


def add_proof(db, edge_id, doc, quote, supports=True):
    """One text for or against a link. The same text counts once."""
    stance = "supports" if supports else "contradicts"
    if not db.query("SELECT 1 AS x FROM edge_evidence WHERE edge_id = :e AND doc_id = :d AND stance = :s",
                    e=edge_id, d=doc["doc_id"], s=stance):
        db.insert("edge_evidence", edge_id=edge_id, doc_id=doc["doc_id"], stance=stance, tier=doc["source_tier"],
                  origin_id=doc["origin_id"], quote=quote, known_from=doc["available_at"])


def links(db, vocabulary, as_of, about=None, rel=None, ended=False):
    """Links known at as_of and true on that day, strongest first. about: a node, on
    either side. ended: also those that were known to have ended."""
    clock.aware(as_of)
    now_called = merges(db, as_of)
    ids = None
    if about:                                         # every name that this node ever had
        home = now_called.get(about, about)
        ids = [home, *(old for old, new in now_called.items() if new == home)]
    here = ("" if ids is None else "AND (e.src = ANY(CAST(:ids AS TEXT[])) OR e.dst = ANY(CAST(:ids AS TEXT[]))) ")
    part = {} if ids is None else {"ids": ids}
    rows = db.query(
        "SELECT e.*, m.made_at, m.why FROM edge e LEFT JOIN edge_made m ON m.edge_id = e.edge_id "
        "WHERE e.valid_from <= CAST(:t AS DATE) AND (m.made_at IS NULL OR m.made_at <= :t) "
        f"AND e.rel = COALESCE(CAST(:r AS TEXT), e.rel) {here}ORDER BY e.valid_from, e.edge_id", t=as_of, r=rel, **part)
    proofs = {}
    for p in db.query(f"SELECT v.* FROM edge_evidence v JOIN edge e ON e.edge_id = v.edge_id WHERE v.known_from <= :t {here}"
                      "ORDER BY v.known_from, v.doc_id", t=as_of, **part):
        proofs.setdefault(p["edge_id"], []).append(Proof(
            p["doc_id"], p["tier"], p["origin_id"], p["quote"], p["known_from"], p["stance"] == "supports"))
    over = {r["edge_id"] for r in db.query(
        "SELECT edge_id FROM edge_closure WHERE known_from <= :t AND valid_to <= CAST(:t AS DATE)", t=as_of)}
    groups = {}
    for row in rows:
        if row["made_at"] is None and row["edge_id"] not in proofs:
            continue                                  # not known yet
        gone = row["edge_id"] in over or (row["valid_to"] and row["valid_to"] <= clock.ist_day(as_of))
        if gone and not ended:
            continue
        src, dst = (now_called.get(n, n) for n in (row["src"], row["dst"]))
        groups.setdefault((src, row["rel"], dst), []).append(row)
    found = [_join(key, members, proofs, vocabulary, as_of) for key, members in groups.items()]
    return sorted(found, key=lambda x: (not x.usable, x.rel, -(x.strength or 0), x.src, x.dst))


def _join(key, rows, proofs, vocabulary, as_of):
    """One Link from all rows about it."""
    about = lambda row: proofs.get(row["edge_id"], [])
    first = min(rows, key=lambda r: (r["made_at"] or min(p.known_from for p in about(r)), r["edge_id"]))
    every = [p for row in rows for p in about(row)]
    link = Link(*key, first["sign"], first["origin"],
                min([p.known_from for p in every] + [r["made_at"] for r in rows if r["made_at"]]),
                min(r["valid_from"] for r in rows), proofs=every, edges=[r["edge_id"] for r in rows],
                why=next((r["why"] for r in rows if r["why"]), ""))
    # The strength from the best kind of source, and of those the newest.
    stated = [(max((RANK[p.tier], p.known_from) for p in about(r) if p.supports), r) for r in rows
              if r["strength"] is not None and any(p.supports for p in about(r))]
    best = max(stated, key=lambda x: (x[0], x[1]["edge_id"]), default=None)
    if best:
        link.strength, link.unit = best[1]["strength"], best[1]["strength_unit"]
    link.status = _status(link, best and about(best[1]), vocabulary, as_of)
    return link


def _status(link, measured_by, vocabulary, as_of):
    """Where a link stands in its life (Section 9.3)."""
    if any(p.origin_id == FEED for p in link.proofs):
        return "given"                                # by the owner, in companies.yaml
    pro = [p for p in link.proofs if p.supports]
    con = [p for p in link.proofs if not p.supports]
    passes = lambda side: enough("any", {(p.tier, p.origin_id) for p in side})
    if con and passes(con) and (not pro or max(p.known_from for p in con) > max(p.known_from for p in pro)):
        return "doubted"
    if not passes(pro):
        return "proposed"
    months = vocabulary.relations.get(link.rel, {}).get("months")
    if months and max(p.known_from for p in pro) < as_of - timedelta(days=30.44 * months):
        return "stale"
    if measured_by and any(p.supports and RANK[p.tier] == 3 for p in measured_by):
        return "measured"
    return "supported"


def end_link(db, link, day, reason, known_from):
    """It was true and is no longer. The rows stay (rule: closed, never deleted)."""
    for edge_id in link.edges:
        if not db.query("SELECT 1 AS x FROM edge_closure WHERE edge_id = :e", e=edge_id):
            db.insert("edge_closure", edge_id=edge_id, valid_to=day, known_from=known_from, reason=reason)
