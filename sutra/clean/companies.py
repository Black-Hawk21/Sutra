"""Loads companies.yaml into the entity tables. Loading it again after an edit
adds what is new and closes what is gone, dated now. Nothing is deleted, so a
rerun of an earlier day still sees what was known then."""
import hashlib
import json
import re
from pathlib import Path

import yaml

from .. import clock
from ..schemas import validate
from .entities import OTHER, active_edges

DEFAULT = Path(__file__).parents[1] / "config" / "companies.yaml"
FEED = "companies"            # marks the file itself in raw_document


def slug(name):
    return re.sub(r"[^\w\u0900-\u0DFF]+", "-", name.lower()).strip("-")


def check_isin(isin):
    """The last digit of an ISIN catches a typing error."""
    digits = "".join(str(int(c, 36)) for c in isin[:-1])
    total = sum(sum(divmod(int(d) * (2 if i % 2 == 0 else 1), 10))
                for i, d in enumerate(reversed(digits)))
    if len(isin) != 12 or str(-total % 10) != isin[-1]:
        raise ValueError(f"{isin} is not a valid ISIN")


def read(path=DEFAULT):
    body = Path(path).read_text(encoding="utf-8")
    book = yaml.safe_load(body)
    validate("companies", json.loads(json.dumps(book, default=str)))
    everyone = book["companies"] + book["related"]
    for key in ("id", "isin"):
        values = [c[key] for c in everyone if key in c]
        if len(values) != len(set(values)):
            raise ValueError(f"companies.yaml uses the same {key} twice")
    for company in everyone:
        if "isin" in company:
            check_isin(company["isin"])
    return body, book


def load_companies(db, path=DEFAULT, now=clock.now):
    """Returns True if anything changed."""
    body, book = read(path)
    moment = now()
    doc_id = hashlib.sha256(f"{FEED}\0{body}".encode()).hexdigest()
    last = db.query("SELECT doc_id FROM raw_document WHERE licence_tag = :f "
                    "ORDER BY available_at DESC LIMIT 1", f=FEED)
    if last and last[0]["doc_id"] == doc_id:
        return False
    with db.transaction():
        if not db.query("SELECT 1 AS x FROM raw_document WHERE doc_id = :id", id=doc_id):
            db.insert("raw_document", doc_id=doc_id, source_id=FEED, title="companies.yaml",
                      body=body, available_at=moment, fetched_at=moment, licence_tag=FEED)
        names, links = {}, {}
        for company in book["companies"] + book["related"]:
            _company(db, book, company, names, links)
        _names(db, names, moment)
        _links(db, links, moment, doc_id)
    return True


def _company(db, book, company, names, links):
    """Collects names {(entity, alias): context words} and
    links {(rel, src, dst): (share, quote)}."""
    company_id = f"company:{company['id']}"
    sector = book["near"][company["sector"]]
    _entity(db, company_id, "company", company["name"])
    clear = dict.fromkeys([company["name"], *company.get("also", [])])
    for name in clear:
        names[company_id, name] = ()
    near = company.get("near") or sector + book["near"]["shares"]
    for name in company.get("unclear", []):
        names[company_id, name] = tuple(near)

    products = {b: () for b in company.get("brands", [])}
    products |= {b: (*sector, *clear) for b in company.get("unclear_brands", [])}
    for brand, words in products.items():
        # "Mahindra Scorpio" and "Scorpio" are one product. "Thar Roxx" is not "Thar".
        main = company.get("same", {}).get(brand) or min(
            (b for b in products if brand == b or brand.endswith(" " + b)), key=len)
        product_id = f"product:{slug(main)}"
        _entity(db, product_id, "product", main)
        names[product_id, brand] = words
        if brand.isascii() and brand[-1].isalpha() and not brand.endswith("s"):
            names[product_id, brand + "s"] = words
        links["MAKES", company_id, product_id] = (None, brand)
    for name in company.get("not", []):
        _entity(db, f"{OTHER}:{slug(name)}", OTHER, name)
        names[f"{OTHER}:{slug(name)}", name] = ()
    for owner in company.get("owners", []):
        links["OWNS_SHARE", f"company:{owner['id']}", company_id] = (owner["share"], owner["id"])
    if "isin" in company:
        exchange, symbol = company.get("exchange", "NSE"), company.get("nse") or company["symbol"]
        known = db.query("SELECT symbol FROM security WHERE security_id = :id", id=company["isin"])
        if not known:
            db.insert("security", security_id=company["isin"], issuer_id=company_id,
                      symbol=symbol, exchange=exchange, listed_from=company["listed"],
                      shortable=False)
        elif known[0]["symbol"] != symbol:       # a new ticker. The ISIN is the identity
            db.query("UPDATE security SET symbol = :s WHERE security_id = :id",
                     s=symbol, id=company["isin"])


def _entity(db, entity_id, kind, canonical):
    if not db.query("SELECT 1 AS x FROM entity WHERE entity_id = :id", id=entity_id):
        db.insert("entity", entity_id=entity_id, kind=kind, canonical=canonical)


def _names(db, names, moment):
    active = {(r["entity_id"], r["alias"]) for r in db.query(
        "SELECT a.entity_id, a.alias FROM entity_alias a WHERE NOT EXISTS "
        "(SELECT 1 FROM alias_closure x WHERE x.entity_id = a.entity_id "
        "AND x.alias = a.alias AND x.known_from >= a.known_from)")}
    words = {}
    for r in db.query("SELECT entity_id, alias, words FROM alias_context ORDER BY known_from"):
        words[r["entity_id"], r["alias"]] = tuple(json.loads(r["words"]))
    for entity_id, alias in sorted(active - set(names)):
        db.insert("alias_closure", entity_id=entity_id, alias=alias, known_from=moment)
    for (entity_id, alias), near in names.items():
        if (entity_id, alias) not in active:
            db.insert("entity_alias", entity_id=entity_id, alias=alias, known_from=moment,
                      lang="en" if alias.isascii() else "hi")
        if near != words.get((entity_id, alias), ()):
            db.insert("alias_context", entity_id=entity_id, alias=alias, known_from=moment,
                      words=json.dumps(list(near), ensure_ascii=False))


def _links(db, links, moment, doc_id):
    today = clock.ist_day(moment)
    ours = {r["edge_id"] for r in db.query("SELECT edge_id FROM edge_evidence WHERE origin_id = :f", f=FEED)}
    # Links that were read in a text are not ours to close.
    active = {(e["rel"], e["src"], e["dst"]): e for e in active_edges(db, moment) if e["edge_id"] in ours}
    for key, edge in active.items():
        if key not in links or links[key][0] != edge["strength"]:
            db.insert("edge_closure", edge_id=edge["edge_id"], valid_to=today,
                      known_from=moment, reason="changed in companies.yaml")
    for key, (share, quote) in links.items():
        if key in active and active[key]["strength"] == share:
            continue
        rel, src, dst = key
        edge_id = f"{rel}:{src}:{dst}:{clock.utc_text(moment)}"
        # The day we learned it. When it became true is not in the file.
        db.insert("edge", edge_id=edge_id, src=src, rel=rel, dst=dst, sign=1,
                  origin="extracted", strength=share, valid_from=today,
                  strength_unit="share of profit" if share is not None else None)
        # Typed by us, without a document behind it, so it carries the weakest tier.
        db.insert("edge_evidence", edge_id=edge_id, doc_id=doc_id, stance="supports",
                  tier="social", origin_id=FEED, quote=quote, known_from=moment)
