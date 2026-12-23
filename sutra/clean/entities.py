"""Which company, brand or person a name means, and which share it leads to
(Section 6.3). Every lookup is as of a time.

A name is matched exactly first, then with small spelling differences. A name
that fits several companies, or an everyday word such as "Scorpio" with no word
about cars near it, is left unresolved. A wrong link is worse than none. Phase 3
adds a model that picks from the candidates."""
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher

from .. import clock
from .units import LETTER

NEAR = 200            # characters on each side that count as "near"
FUZZY = 0.90          # Table 8: entity match confidence
OTHER = "other"       # a known name that is NOT one of ours, such as "Tech Mahindra"


@dataclass(frozen=True)
class Name:
    entity_id: str
    alias: str
    kind: str
    known_from: datetime
    words: tuple[str, ...]          # one of these must be near. Empty: always clear


@dataclass(frozen=True)
class Found:
    entity_id: str
    alias: str
    mentions: int
    known_from: datetime


@dataclass(frozen=True)
class Match:
    entity_id: str | None           # None when it is not clear
    confidence: float
    candidates: tuple[str, ...]     # at most ten, for a person or a model


@dataclass(frozen=True)
class Listing:
    company_id: str
    security_id: str
    symbol: str
    exchange: str
    share: float                    # of the maker's profit that reaches this company
    tradable: bool                  # listed on NSE


def simple(name):
    """One spelling for "Mahindra & Mahindra Ltd." and "Mahindra and Mahindra"."""
    name = re.sub(r"\s*&\s*", " and ", name.lower())
    name = re.sub(r"[.,'’()\-]", " ", name)
    name = re.sub(r"\b(limited|ltd|pvt|private|inc|corporation|corp)\b", " ", name)
    return " ".join(name.split())


class Names:
    """All names known at one moment, ready for searching."""

    def __init__(self, db, as_of):
        rows = db.query(
            "SELECT a.entity_id, a.alias, e.kind, MAX(a.known_from) AS known_from "
            "FROM entity_alias a JOIN entity e ON e.entity_id = a.entity_id "
            "WHERE a.known_from <= :t AND NOT EXISTS (SELECT 1 FROM alias_closure x "
            "WHERE x.entity_id = a.entity_id AND x.alias = a.alias "
            "AND x.known_from >= a.known_from AND x.known_from <= :t) "
            "GROUP BY a.entity_id, a.alias, e.kind ORDER BY a.alias, a.entity_id",
            t=clock.aware(as_of))
        needs = {}
        for row in db.query("SELECT entity_id, alias, words FROM alias_context "
                            "WHERE known_from <= :t ORDER BY known_from", t=as_of):
            needs[row["entity_id"], row["alias"]] = tuple(json.loads(row["words"]))
        self.by_alias, self.by_simple = {}, {}
        for row in rows:
            name = Name(**row, words=needs.get((row["entity_id"], row["alias"]), ()))
            self.by_alias.setdefault(self._key(name.alias), []).append(name)
            self.by_simple.setdefault(simple(name.alias), []).append(name)
        longest = sorted(self.by_alias, key=len, reverse=True)
        self.pattern = re.compile(
            rf"(?<![{LETTER}&])(?:" + "|".join(
                re.escape(a) if self._exact_case(a) else f"(?i:{re.escape(a)})"
                for a in longest) + rf")(?![{LETTER}&])") if longest else None

    @staticmethod
    def _exact_case(alias):
        """BEL is a company. "bel" is not."""
        return alias.isascii() and alias.isupper() and len(alias) <= 6

    def _key(self, alias):
        return alias if self._exact_case(alias) else alias.lower()

    def find(self, text):
        """Every clear mention in a text. The longest name wins, so "Tech
        Mahindra" is never read as "Mahindra"."""
        count, names = Counter(), {}
        for _, _, name in self.spans(text):
            count[name.entity_id, name.alias] += 1
            names[name.entity_id, name.alias] = name
        return [Found(*key, n, names[key].known_from) for key, n in sorted(count.items())]

    def spans(self, text):
        """Where each clear mention stands: (start, end, Name)."""
        for hit in self.pattern.finditer(text) if self.pattern else ():
            near = text[max(0, hit.start() - NEAR):hit.end() + NEAR]
            name = self._choose(self._named(hit[0]), near)
            if name and name.kind != OTHER:
                yield hit.start(), hit.end(), name

    def resolve(self, name, context=""):
        """What one given name means. Without a context, a name that fits only
        one entity is taken at its word."""
        exact = self._named(name) or self.by_simple.get(simple(name), [])
        ids = tuple(sorted({n.entity_id for n in exact}))[:10]
        if exact:
            chosen = self._choose(exact, context) if context or len(ids) > 1 else exact[0]
            return Match(chosen.entity_id if chosen else None, 1.0 if chosen else 0.5, ids)
        wanted = simple(name)
        scored = sorted(((SequenceMatcher(None, wanted, known).ratio(), known)
                         for known in self.by_simple if len(known) >= 5), reverse=True)[:10]
        close = [n for score, known in scored if score >= FUZZY for n in self.by_simple[known]]
        candidates = tuple(dict.fromkeys(n.entity_id for score, known in scored if score >= 0.6
                                         for n in self.by_simple[known]))[:10]
        best = scored[0][0] if scored else 0.0
        if len({n.entity_id for n in close}) == 1 and self._supported(close[0], context):
            return Match(close[0].entity_id, best, candidates)
        return Match(None, best, candidates)

    def _named(self, text):
        return self.by_alias.get(text) or self.by_alias.get(text.lower(), [])

    def _choose(self, names, near):
        """The only name that fits, or None."""
        fits = [n for n in names if not n.words or _has_word(near, n.words)]
        if len({n.entity_id for n in fits}) != 1:
            return None
        return fits[0]

    def _supported(self, name, context):
        """A misspelt name needs a second sign that it is this company."""
        others = [n.alias for group in self.by_alias.values() for n in group
                  if n.entity_id == name.entity_id]
        return _has_word(context, (*name.words, *others))


def _has_word(text, words):
    return any(re.search(rf"(?<![{LETTER}]){re.escape(w)}(?![{LETTER}])", text, re.IGNORECASE)
               for w in words)


def listings(db, entity_id, as_of, share=1.0, seen=()):
    """The listed companies that a product or company leads to. A private maker
    passes its owner's share on. An empty list means "not tradable" (CLN-4)."""
    clock.aware(as_of)
    if entity_id in seen or len(seen) > 5:
        return []
    own = db.query(
        "SELECT security_id, symbol, exchange FROM security WHERE issuer_id = :id "
        "AND listed_from <= CAST(:t AS DATE) "
        "AND (listed_to IS NULL OR listed_to > CAST(:t AS DATE)) ORDER BY security_id",
        id=entity_id, t=as_of)
    if own:
        return [Listing(entity_id, r["security_id"], r["symbol"], r["exchange"], share,
                        r["exchange"] == "NSE") for r in own]
    found = []
    for edge in active_edges(db, as_of, dst=entity_id):
        if edge["rel"] in ("MAKES", "OWNS_SHARE"):
            part = share * (edge["strength"] if edge["rel"] == "OWNS_SHARE" else 1.0)
            found += listings(db, edge["src"], as_of, part, (*seen, entity_id))
    return found


def makers_of(db, as_of):
    """{product: the company that makes it}."""
    return {e["dst"]: e["src"] for e in active_edges(db, as_of, rels=("MAKES",))}


def active_edges(db, as_of, dst=None, rels=("MAKES", "OWNS_SHARE")):
    """Structural links known and true at as_of. They decide which share a brand leads
    to, so only the owner's list and official texts count here."""
    rows = db.query(
        "SELECT DISTINCT e.edge_id, e.src, e.rel, e.dst, e.strength FROM edge e "
        "JOIN edge_evidence v ON v.edge_id = e.edge_id "
        "WHERE v.known_from <= :t AND v.stance = 'supports' "
        "AND (v.origin_id = 'companies' OR v.tier IN ('official', 'measured')) "
        "AND e.valid_from <= CAST(:t AS DATE) "
        "AND (e.valid_to IS NULL OR e.valid_to > CAST(:t AS DATE)) "
        "AND NOT EXISTS (SELECT 1 FROM edge_closure c WHERE c.edge_id = e.edge_id "
        "AND c.known_from <= :t AND c.valid_to <= CAST(:t AS DATE)) "
        "AND e.dst = COALESCE(CAST(:dst AS TEXT), e.dst) ORDER BY e.edge_id",
        t=clock.aware(as_of), dst=dst)
    return [r for r in rows if r["rel"] in rels]
