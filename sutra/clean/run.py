"""The cleaning stage. Reads raw_document, writes clean_document. It never
changes a raw row (rule CLN-1), and it can be run again at any time."""
import hashlib
import json

from .. import clock
from ..connectors.text import tier_of
from .copies import credit, find_story, pieces, same_text, sample
from .entities import Names
from .text import language, passages, tidy, trafilatura

CODE = 2              # raise this when a change here changes what comes out


def version_of(intake):
    """(version, body). Anything that can change the result is in the body, so
    a new setting, publisher or library version gives a new version."""
    body = json.dumps({"code": CODE, "trafilatura": trafilatura.__version__,
                       **{k: intake[k] for k in ("publishers", "agencies", "copies")}},
                      sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16], body


def clean(db, intake, as_of):
    """Cleans every document available by as_of that this version has not seen.
    Returns (version, how many)."""
    clock.aware(as_of)
    version, body = version_of(intake)
    if not db.query("SELECT 1 AS x FROM clean_setup WHERE clean_version = :v", v=version):
        db.insert("clean_setup", clean_version=version, body=body)
    waiting = db.query(
        "SELECT r.* FROM raw_document r WHERE r.available_at <= :t AND r.body <> '' "
        "AND r.licence_tag <> 'companies' AND NOT EXISTS (SELECT 1 FROM clean_document c WHERE c.doc_id = r.doc_id "
        "AND c.clean_version = :v) ORDER BY r.available_at, r.doc_id", t=as_of, v=version)
    names = Names(db, as_of)
    for raw in waiting:
        with db.transaction():
            _clean_one(db, intake, version, raw, names)
    return version, len(waiting)


def _clean_one(db, intake, version, raw, names):
    marks = {r["flag"] for r in db.query("SELECT flag FROM raw_flag WHERE doc_id = :id",
                                         id=raw["doc_id"])}
    text, flags = tidy(raw["body"], "partial" in marks)
    title = tidy(raw["title"])[0] if raw["title"] else ""
    if title and not text.startswith(title):
        text = f"{title}\n{text}".strip()
    lang = language(text, raw["lang"])
    english = lang == "en"
    if not english:
        flags.append("needs_translation")
    if "scanned" in marks:
        flags.append("scanned")
    if raw["published_at"] is None:
        flags.append("no_publication_time")
    agency = credit(text, intake["agencies"])
    story, origin = find_story(db, version, raw["doc_id"], text, agency, raw["available_at"],
                               intake["copies"]) if text else (raw["doc_id"], raw["doc_id"])
    db.insert("clean_document", doc_id=raw["doc_id"], clean_version=version, text=text,
              text_en=text if english else None, lang=lang, publisher=raw["source_id"],
              source_tier=tier_of(raw["source_id"], intake["publishers"]), story_id=story,
              origin_id=origin, credit=agency, same_text=same_text(text),
              quality_flags=json.dumps(sorted(flags)))
    if not text:
        return
    db.query("INSERT INTO shingle (clean_version, value, doc_id) "
             "SELECT :v, UNNEST(CAST(:values AS BIGINT[])), :id",
             v=version, values=sorted(sample(pieces(text))), id=raw["doc_id"])
    for seq, piece in enumerate(passages(text)):
        db.insert("passage", doc_id=raw["doc_id"], clean_version=version, seq=seq, text=piece)
    for found in names.find(text):
        db.insert("doc_mention", doc_id=raw["doc_id"], clean_version=version,
                  entity_id=found.entity_id, alias=found.alias, mentions=found.mentions,
                  known_from=max(raw["available_at"], found.known_from))


def documents(db, version, as_of):
    """Cleaned documents available by as_of, oldest first."""
    rows = db.query(
        "SELECT c.*, r.title, r.url, r.published_at, r.available_at, r.fetched_at, "
        "r.licence_tag AS feed FROM clean_document c JOIN raw_document r ON r.doc_id = c.doc_id "
        "WHERE c.clean_version = :v AND r.available_at <= :t AND c.text <> '' "
        "ORDER BY r.available_at, c.doc_id", v=version, t=clock.aware(as_of))
    for row in rows:
        row["quality_flags"] = json.loads(row["quality_flags"])
        row["evidence_allowed"] = not {"partial", "no_main_text"} & set(row["quality_flags"])
    return rows


def mentions(db, version, as_of):
    return db.query(
        "SELECT m.* FROM doc_mention m WHERE m.clean_version = :v AND m.known_from <= :t "
        "ORDER BY m.doc_id, m.entity_id, m.alias", v=version, t=clock.aware(as_of))
