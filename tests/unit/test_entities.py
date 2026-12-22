from datetime import timedelta

import pytest
import yaml
from conftest import COMPANIES, ist

from sutra.clean.companies import load_companies, read
from sutra.clean.entities import Names, listings

NOW = ist(2026, 12, 23, 10, 0)


@pytest.fixture
def names(db):
    load_companies(db, COMPANIES, now=lambda: NOW)
    return Names(db, NOW)


def found(names, text):
    return {f.entity_id.partition(":")[2] for f in names.find(text)}


def test_there_are_fifty_companies_with_valid_codes():
    book = read(COMPANIES)[1]
    assert len(book["companies"]) == 50 and all("nse" in c for c in book["companies"])


@pytest.mark.parametrize("text, expected", [
    ("MLAs received red Mahindra Scorpio SUVs", {"scorpio"}),
    ("A Scorpio parked beside two cars", {"scorpio"}),
    ("Your Scorpio horoscope for today", set()),
    ("Tech Mahindra and Kotak Mahindra shares rose", set()),
    ("Mahindra shares rose while Tech Mahindra fell", {"mahindra"}),
    ("Businesses claim ITC on purchases under GST", set()),
    ("ITC may raise cigarette prices", {"itc"}),
    ("BEL wins a radar order", {"bel"}), ("The bel fruit is in season", set()),
    ("L&T Finance grew. L&T won a metro order", {"larsen"}),
    ("Siemens Energy India was listed", set()),
    ("Tata Motors truck sales rose", {"tmcv"}), ("Tata Motors car sales rose", {"tmpv"}),
    ("Tata Motors held its annual meeting", set()),
    ("मारुति की नई कार", {"maruti"}), ("Every politician needs Fortuners", {"fortuner"})])
def test_names_are_read_in_context(names, text, expected):
    assert found(names, text) == expected


def test_a_misspelt_name_needs_a_second_sign(names):
    assert names.resolve("Hindustan Aeronotics Ltd").entity_id is None
    assert names.resolve("Hindustan Aeronotics Ltd", "HAL builds jets").entity_id == "company:hal"
    unclear = names.resolve("Tata Motors")
    assert unclear.entity_id is None and set(unclear.candidates) == {"company:tmcv", "company:tmpv"}
    assert names.resolve("Completely Unknown Ltd").entity_id is None


def test_CLN_4_unlisted_without_an_owner_is_not_tradable(db, names):
    db.insert("entity", entity_id="company:private", kind="company", canonical="Private")
    assert listings(db, "company:private", NOW) == []


def test_ownership_multiplies_along_the_way_and_loops_end(db, names):
    for name in ("a", "b"):
        db.insert("entity", entity_id=f"company:{name}", kind="company", canonical=name)
    doc = db.query("SELECT doc_id FROM raw_document")[0]["doc_id"]
    for src, dst, share in (("mahindra", "a", .5), ("a", "b", .4), ("b", "a", .1)):
        edge = f"{src}-{dst}"
        db.insert("edge", edge_id=edge, src=f"company:{src}", rel="OWNS_SHARE", sign=1,
                  dst=f"company:{dst}", origin="extracted", strength=share, valid_from=NOW.date())
        db.insert("edge_evidence", edge_id=edge, doc_id=doc, stance="supports", tier="official",
                  origin_id="x", quote="x", known_from=NOW)
    only, = listings(db, "company:b", NOW)
    assert (only.symbol, only.share) == ("M&M", pytest.approx(.2))


@pytest.mark.parametrize("wait", [timedelta(hours=1), timedelta(days=1)])
def test_an_edited_list_changes_the_future_and_not_the_past(db, names, tmp_path, wait):
    book = yaml.safe_load(COMPANIES.read_text(encoding="utf-8"))
    toyota = next(c for c in book["related"] if c["id"] == "toyota-kirloskar")
    toyota["owners"][0]["share"] = 0.8
    toyota["brands"].remove("Innova")
    toyota["brands"].append("Taisor")
    path = tmp_path / "companies.yaml"
    path.write_text(yaml.safe_dump(book, allow_unicode=True), encoding="utf-8")
    later = NOW + wait
    assert load_companies(db, path, now=lambda: later)
    assert not load_companies(db, path, now=lambda: later)

    def view(when):
        n = Names(db, when)
        return (found(n, "Innova"), found(n, "Taisor"),
                [x.share for x in listings(db, "product:fortuner", when)])
    assert view(NOW) == ({"innova"}, set(), [0.89])
    assert view(later) == (set(), {"taisor"}, [0.8])
    # Undoing the edit works too.
    assert load_companies(db, COMPANIES, now=lambda: later + timedelta(days=1))
    assert view(later + timedelta(days=1)) == ({"innova"}, set(), [0.89])


@pytest.mark.parametrize("change", [{"isin": "INE585B01011"}, {"isin": "INE101A01026"},
                                    {"brand": ["typo in the key"]}])
def test_a_mistake_in_the_list_is_refused(tmp_path, change):
    book = yaml.safe_load(COMPANIES.read_text(encoding="utf-8"))
    book["companies"][0].update(change)
    path = tmp_path / "companies.yaml"
    path.write_text(yaml.safe_dump(book, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError):
        read(path)
