"""Golden tests G4, G8 and G10 (Section 23.1). Texts are SYNTHETIC."""
import json
from datetime import timedelta

import pytest
from conftest import COMPANIES, ist

from sutra.clean.companies import load_companies
from sutra.clean.entities import Names, listings
from sutra.clean.run import clean, documents, mentions
from sutra.connectors.text import TextIntake
from sutra.validate.quality import run_checks

NOW = ist(2026, 12, 23, 10, 0)
STORY = [
    "Mahindra & Mahindra has won an order for 1,200 Scorpio SUVs from the state of Example "
    "Pradesh, officials said on Monday.",
    "The order is worth Rs 155 crore and deliveries will begin in March 2027.",
    "The vehicles will be used by district offices and the police across the state.",
    "The company would supply spare parts and service for five years under the same contract.",
    "The state had asked for bids in September and received four of them.",
    "Officials said the lowest bid was chosen after a technical review that lasted six weeks."]


def test_G4_listing_and_ownership(db):
    load_companies(db, COMPANIES, now=lambda: NOW)
    names = Names(db, NOW)

    def leads_to(name):
        return listings(db, names.resolve(name).entity_id, NOW)
    for name in ("Toyota Kirloskar Motor", "Fortuner", "Innova"):
        toyota, = leads_to(name)
        assert (toyota.company_id, toyota.share) == ("company:toyota-motor", 0.89)
        assert not toyota.tradable and toyota.exchange != "NSE"
    scorpio, = leads_to("Scorpio")
    assert (scorpio.company_id, scorpio.symbol, scorpio.exchange, scorpio.share,
            scorpio.tradable) == ("company:mahindra", "M&M", "NSE", 1.0, True)


def test_G8_ten_copies_of_one_agency_story_are_one_origin(db, intake):
    full = " ".join(STORY)
    copies = [
        full, "NEW DELHI (PTI): " + full, full + "\n(With inputs from PTI)",
        " ".join(STORY[:3]), " ".join(STORY[:4]) + " PTI", full.upper(),
        "".join(f"<p>{s}</p>" for s in STORY),
        "<!DOCTYPE html><html><body><nav><a href='/'>Home</a></nav><article>"
        + "".join(f"<p>{s}</p>" for s in STORY) + "</article></body></html>",
        full.replace("officials said on Monday", "sources in the department said"),
        "BIG WIN FOR CARMAKER\n" + full.replace("  ", " ") + "\nSubscribe to our newsletter"]
    for n, body in enumerate(copies):
        door = TextIntake(db, intake, now=lambda n=n: NOW + timedelta(hours=n))
        assert door.add({"url": f"https://paper{n}.example/x", "body": body}, "json")["new"] == 1
    version, count = clean(db, intake, NOW + timedelta(days=1))
    docs = documents(db, version, NOW + timedelta(days=1))
    assert count == len(docs) == 10
    assert len({d["origin_id"] for d in docs}) == 1
    assert len({d["story_id"] for d in docs}) == 1


@pytest.mark.parametrize("arrives", ["before the run", "after the run"])
def test_G10_a_document_from_tomorrow_changes_nothing_today(db, intake, arrives):
    """The strange document is a copy of today's story, a name for a new brand
    and a pile of posts, so it would show in every output if it leaked."""
    load_companies(db, COMPANIES, now=lambda: NOW - timedelta(days=1))
    today = TextIntake(db, intake, now=lambda: NOW)
    tomorrow = TextIntake(db, intake, now=lambda: NOW + timedelta(days=1))

    def later():
        for n in range(5):
            tomorrow.add({"url": f"https://later{n}.example", "body": " ".join(STORY)}, "json")
        db.insert("entity_alias", entity_id="company:mahindra", alias="district offices",
                  lang="en", known_from=NOW + timedelta(days=1))
    if arrives == "before the run":
        later()
    today.add({"url": "https://a.example", "body": " ".join(STORY)}, "json")
    version, count = clean(db, intake, NOW)
    assert count == 1
    if arrives == "after the run":
        later()
        clean(db, intake, NOW + timedelta(days=2))
    output = json.dumps([documents(db, version, NOW), mentions(db, version, NOW),
                         run_checks(db, intake, version, NOW, now=lambda: NOW)], default=str)
    assert "later" not in output and "district offices\"" not in output
    assert len(documents(db, version, NOW)) == 1
    assert {m["entity_id"] for m in mentions(db, version, NOW)} == {"company:mahindra",
                                                                    "product:scorpio"}
    # Exactly what a store that never saw tomorrow gives:
    for table in ("doc_mention", "shingle", "passage", "clean_document", "quality_check"):
        db.query(f"DELETE FROM {table}")
    for table in ("raw_document",):
        if not db.postgres:
            db.query(f"DELETE FROM {table} WHERE available_at > :t", t=NOW)
    clean(db, intake, NOW)
    again = json.dumps([documents(db, version, NOW), mentions(db, version, NOW),
                        run_checks(db, intake, version, NOW, now=lambda: NOW)], default=str)
    assert again == output
