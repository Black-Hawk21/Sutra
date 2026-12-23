"""What each source's record says about it (Section 8.6). A record counts only
claims whose outcome was known before the decision (rule TXT-9)."""
import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from .. import clock
from ..core.text_core import reliability
from .claims import ANY
from .lists import EXPECTS, OFFICIAL, group_of


@dataclass(frozen=True)
class Record:
    right: int
    checked: int
    start: tuple                # the record it was given on trust

    @property
    def reliability(self):
        return reliability(self.right, self.checked, *self.start)


def record(db, lists, config, key, kind, modality, as_of):
    """The record of one source at a moment. Facts and predictions are apart."""
    group = group_of(modality)
    rows = db.query(
        "SELECT k.correct, COUNT(*) AS n FROM claim_check k JOIN claim c ON c.claim_id = k.claim_id "
        "WHERE c.speaker_key = :s AND k.known_from < :t AND (c.modality IN ('guidance','forecast','opinion')) = :e "
        "GROUP BY k.correct", s=key, t=clock.aware(as_of), e=group == "expects")
    count = {r["correct"]: r["n"] for r in rows}
    known = lists.body["start_records"][group].get(kind)
    start = known or (config["sources_learned"]["prior_hits"], config["sources_learned"]["prior_n"])
    return Record(count.get(True, 0), sum(count.values()), tuple(start))


def check_claims(db, lists, as_of):
    """Looks for claims whose true figure is now known. Returns how many were settled.

    The truth is a figure in an official text, or one that two other independent
    listed sources agree on. A source never confirms itself. Figures without a period,
    such as a debt, change with time, so a later one proves nothing about them."""
    open_claims = db.query(
        "SELECT * FROM claim c WHERE c.available_at <= :t AND c.period <> :any AND c.unit <> 'level' "
        "AND c.modality <> 'joke' AND NOT EXISTS (SELECT 1 FROM claim_check k WHERE k.claim_id = c.claim_id) "
        "AND EXISTS (SELECT 1 FROM claim f WHERE f.company_id = c.company_id AND f.topic = c.topic AND f.period = c.period "
        "AND f.modality = 'fact' AND f.origin_id <> c.origin_id AND f.available_at <= :t) "
        "ORDER BY c.available_at, c.claim_id", t=clock.aware(as_of), any=ANY)
    settled = 0
    for claim in open_claims:
        truth = _truth(db, lists, claim, as_of)
        if truth is None:
            continue
        value, when = truth
        # A fact must match. A forecast came true if it was as close as a decent
        # source can be expected to come.
        size = "noise" if claim["modality"] in EXPECTS else "exact"
        near = lists.spread(claim["topic"], size, value) + claim["half_range"]
        db.insert("claim_check", claim_id=claim["claim_id"], known_from=max(when, claim["available_at"]),
                  correct=abs(claim["value"] - value) <= near + 1e-9, truth=value)
        settled += 1
    return settled


def _truth(db, lists, claim, as_of):
    facts = db.query(
        "SELECT value, tier, origin_id, speaker_key, outlet, available_at FROM claim WHERE company_id = :c "
        "AND topic = :p AND period = :q AND modality = 'fact' AND available_at <= :t AND half_range = 0 "
        "AND origin_id <> :o ORDER BY available_at, claim_id", c=claim["company_id"], p=claim["topic"],
        q=claim["period"], t=as_of, o=claim["origin_id"])
    official = [f for f in facts if f["tier"] in OFFICIAL]
    if official:
        return official[0]["value"], official[0]["available_at"]
    if claim["tier"] in OFFICIAL:
        return None
    news = [f for f in facts if f["tier"] == "news" and f["outlet"] != claim["outlet"]]
    for i, second in enumerate(news):
        for first in news[:i]:
            if first["origin_id"] != second["origin_id"] and first["outlet"] != second["outlet"] and abs(
                    first["value"] - second["value"]) <= lists.spread(claim["topic"], "exact", first["value"]):
                return first["value"], second["available_at"]
    return None


def first_shares(db, version, as_of):
    """{outlet: how often it was first, among stories that others printed too}."""
    rows = db.query(
        "SELECT c.publisher, c.story_id FROM clean_document c JOIN raw_document r ON r.doc_id = c.doc_id "
        "WHERE c.clean_version = :v AND r.available_at <= :t ORDER BY r.available_at, c.doc_id",
        v=version, t=clock.aware(as_of))
    stories = {}
    for r in rows:
        stories.setdefault(r["story_id"], []).append(r["publisher"])
    told, first = Counter(), Counter()
    for papers in stories.values():
        if len(set(papers)) > 1:
            told.update(set(papers))
            first[papers[0]] += 1
    return {paper: first[paper] / told[paper] for paper in told}


def store_profiles(db, lists, config, version, as_of, skill=None):
    """One row per source and day in the paper's table. For reading only: decisions
    use `record`, which knows the exact moment. skill: {key: shrunk return in bps}."""
    day, shares = clock.ist_day(as_of), first_shares(db, version, as_of)
    keys = db.query("SELECT speaker_key, speaker_kind, MIN(modality) AS any_modality, "
                    "modality IN ('guidance','forecast','opinion') AS ahead FROM claim "
                    "WHERE available_at <= :t AND modality <> 'joke' GROUP BY 1, 2, 4 ORDER BY 1, 4", t=as_of)
    rows = {}
    for k in keys:
        name = f"{k['speaker_key']} {'expects' if k['ahead'] else 'says'}"
        kept = record(db, lists, config, k["speaker_key"], k["speaker_kind"],
                      "forecast" if k["ahead"] else "fact", as_of + timedelta(microseconds=1))
        kind = "company" if k["speaker_kind"] == "company" else (
            "outlet" if k["speaker_key"].startswith("outlet:") else "author")
        rows[name] = dict(kind=kind, claims_right=kept.right, claims_total=kept.checked,
                          mean_car_bps=(skill or {}).get(k["speaker_key"]),
                          first_share=shares.get(k["speaker_key"].partition(":")[2]) if kind == "outlet" else None)
    with db.transaction():
        for name, row in rows.items():           # a second run on one day replaces the first
            db.query("INSERT INTO source_profile (source_key, as_of, kind, claims_right, claims_total, mean_car_bps, "
                     "first_share) VALUES (:key, :day, :kind, :claims_right, :claims_total, :mean_car_bps, :first_share) "
                     "ON CONFLICT (source_key, as_of) DO UPDATE SET claims_right = excluded.claims_right, "
                     "claims_total = excluded.claims_total, mean_car_bps = excluded.mean_car_bps, "
                     "first_share = excluded.first_share", key=name, day=day, **row)
    return len(rows)


def salt(db):
    """Made once per database. Without it, a hash of a name could be guessed."""
    rows = db.query("SELECT salt FROM hash_salt")
    if rows:
        return rows[0]["salt"]
    value = secrets.token_hex(16)
    db.insert("hash_salt", salt=value)
    return value


def marks_of(doc, lists):
    """What the text itself shows about how far to trust it."""
    text = doc["text"].lower()
    found = ["interest"] if any(w in text for w in lists.body["interest_words"]) else []
    return tuple(found + (["scanned"] if "scanned" in doc["quality_flags"] else []))
