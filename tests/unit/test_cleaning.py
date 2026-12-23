"""Everything here is SYNTHETIC. No real agency wrote these stories."""
import json
from datetime import timedelta

import pytest
from conftest import COMPANIES, ist

from sutra.clean.copies import credit, new_figures
from sutra.clean.run import clean, documents, version_of
from sutra.clean.text import language, normalise, passages, tidy
from sutra.clean.units import quantities
from sutra.config import Config
from sutra.connectors.text import TextIntake

NOW = ist(2026, 12, 23, 10, 0)
STORY = [
    "Example Motors has won an order for 1,200 vehicles from the state of Example Pradesh, the "
    "company said on Monday.",
    "The order is worth Rs 155 crore and deliveries will begin in March 2027.",
    "The vehicles will be used by district offices and the police.",
    "The company would supply spare parts and service for five years under the same contract.",
    "The state had asked for bids in September and received four of them.",
    "Officials said the lowest bid was chosen after a technical review that lasted six weeks.",
    "The finance department approved the purchase last week."]


@pytest.fixture
def world(db, intake):
    return World(db, intake)


class World:
    def __init__(self, db, intake):
        self.db, self.intake = db, intake

    def add(self, body, hours=0, site="a.example", **fields):
        door = TextIntake(self.db, self.intake, now=lambda: NOW + timedelta(hours=hours))
        count = door.add({"url": f"https://{site}/{hours}", "body": body, **fields}, "json")
        assert count["new"] == 1

    def docs(self, as_of=NOW + timedelta(days=100)):
        version, _ = clean(self.db, self.intake, as_of)
        return documents(self.db, version, as_of)

    def origins(self):
        return len({d["origin_id"] for d in self.docs()})


# ---------- CLN-2: units ----------
@pytest.mark.parametrize("text, low, high, unit", [
    ("3 lakh", 3e5, 3e5, "number"), ("Rs 15.86 crore", 158_600_000, 158_600_000, "INR"),
    ("₹1,23,456", 123456, 123456, "INR"), ("Rs 1.2 lakh crore", 1.2e12, 1.2e12, "INR"),
    ("Rs. 10-12 crore", 1e8, 1.2e8, "INR"), ("Rs 10 crore to Rs 12 crore", 1e8, 1.2e8, "INR"),
    ("Rs 50,000-crore", 5e11, 5e11, "INR"), ("5 to 10 lakh", 5e5, 1e6, "number"),
    ("US$ 5 bn", 5e9, 5e9, "USD"), ("$5 million", 5e6, 5e6, "USD"),
    ("20 lakh dollars", 2e6, 2e6, "USD"), ("Re 0.90", .9, .9, "INR"),
    ("१५.८६ करोड़ रुपये", 158_600_000, 158_600_000, "INR"), ("३ लाख", 3e5, 3e5, "number"),
    ("15%", 15, 15, "percent"), ("40 bps", .4, .4, "percent"), ("-3.5 per cent", -3.5, -3.5, "percent")])
def test_CLN_2_units(text, low, high, unit):
    found, = quantities(f"It was {text} in all")
    assert (found.low, found.high, found.unit) == (pytest.approx(low), pytest.approx(high), unit)
    assert found.words == text                       # the original words are kept


def test_CLN_2_look_alikes_are_left_alone():
    assert [q.low for q in quantities("a 2 crorepati show")] == [2]        # not 2 crore
    assert [q.low for q in quantities("5m wide")] == [5]                   # metres
    assert [q.low for q in quantities("in 2026-27")] == [2026]             # a year, not a range
    assert quantities("the XUV700 and FY27") == []


# ---------- text ----------
def test_a_web_page_loses_its_menu_and_adverts():
    page = ("<!DOCTYPE html><html><head><title>Order won</title><script>var x=1</script></head><body>"
            "<nav><a href='/'>Home</a> <a href='/m'>Markets</a></nav><article><h1>Order won</h1>"
            + "".join(f"<p>{s}</p>" for s in STORY) + "<p>Also read: ten hot stocks</p></article>"
            "<footer>All rights reserved</footer></body></html>")
    text, flags = tidy(page)
    assert flags == [] and all(s in text for s in STORY)
    assert not any(junk in text for junk in ("Home", "var x", "Also read", "rights reserved"))


def test_a_page_with_nothing_to_read_is_marked():
    assert "no_main_text" in tidy("<html><body><nav><a href='/'>Home</a></nav></body></html>")[1]


def test_fragments_entities_and_cut_text():
    assert tidy("<p>Profit &amp; loss</p><p>rose&nbsp;by 5%</p>")[0] == "Profit & loss\nrose by 5%"
    text, flags = tidy("Example Motors has won an ord… [+1432 chars]")
    assert text.endswith("an ord") and "partial" in flags


def test_indian_text_survives_tidying():
    word = "क\u094d\u200dष"                                # a joiner that changes the letters
    assert normalise(f"{word}  १२३\u200b") == f"{word} 123"


@pytest.mark.parametrize("text, claimed, expected", [
    ("Sales rose in the quarter", None, "en"), ("बिक्री बढ़ी", None, "hi"), ("विक्री वाढली", "mr", "mr"),
    ("விற்பனை உயர்ந்தது", None, "ta"), ("Results mast hai, par margin gira", None, "hi-Latn"),
    ("Sales rose, says Ka Ltd", None, "en"), ("Les ventes ont augmenté", "fr", "fr"),
    ("बिक्री बढ़ी", "en", "hi")])
def test_language(text, claimed, expected):
    assert language(text, claimed) == expected


def test_passages_overlap_by_one_sentence_and_lose_nothing():
    text = " ".join(f"Sentence number {i} has exactly seven words." for i in range(200))
    pieces = passages(text)
    assert all(200 <= len(p.split()) <= 400 for p in pieces[:-1])
    for before, after in zip(pieces, pieces[1:]):
        assert after.split(". ")[0] in before
    assert all(any(f"number {i} has" in p for p in pieces) for i in range(200))
    assert max(len(p.split()) for p in passages("word " * 1500)) == 400


# ---------- CLN-1 ----------
def test_CLN_1_cleaning_never_changes_the_raw_text(world):
    body = "<p>Sales   of ३ लाख units &amp; more.</p>"
    world.add(body)
    doc, = world.docs()
    assert doc["text"] == "Sales of 3 लाख units & more."
    raw, = world.db.query("SELECT * FROM raw_document")
    assert raw["body"] == body and raw["doc_id"] == doc["doc_id"]


def test_CLN_1_new_settings_make_a_new_version_beside_the_old(world, intake):
    world.add(STORY[0])
    old, _ = clean(world.db, intake, NOW)
    changed = Config({**intake, "publishers": {**intake["publishers"], "news": ["a.example"]}})
    new, count = clean(world.db, changed, NOW)
    assert old != new and count == 1
    assert [documents(world.db, v, NOW)[0]["source_tier"] for v in (old, new)] == ["social", "news"]
    assert clean(world.db, changed, NOW) == (new, 0)
    saved = world.db.query("SELECT body FROM clean_setup WHERE clean_version = :v", v=new)
    assert json.loads(saved[0]["body"]) == json.loads(version_of(changed)[1])


# ---------- CLN-3: copies ----------
def test_CLN_3_a_shortened_copy_counts_once(world):
    world.add(" ".join(STORY), 0)
    world.add(" ".join(STORY[:4]), 1, "b.example")           # as newspapers print them
    assert world.origins() == 1


def test_CLN_3_last_months_report_is_not_a_copy(world):
    def report(month, *numbers):
        return ("Example Motors sold {} vehicles in {} against {} a year ago. Domestic sales were {} "
                "units while exports stood at {} units. The company said demand from rural buyers "
                "held up well and dealers carried normal stock at the end of the month.").format(
                    numbers[0], month, *numbers[1:])
    world.add(report("November", "50,210", "47,900", "45,000", "5,210"), 0)
    world.add(report("December", "61,870", "52,300", "55,120", "6,750"), 24 * 28, "b.example")
    assert world.origins() == 2


def test_CLN_3_the_same_form_with_other_numbers_is_not_a_copy(world):
    """Only the figures differ, so by wording alone it would pass as a copy."""
    form = " ".join(f"standard clause {i} of the monthly notice remains in force" for i in range(20))
    world.add(f"Vehicles sold in the month: 50210. {form}", 0)
    world.add(f"Vehicles sold in the month: 61870. {form}", 24 * 20, "b.example")
    world.add(f"Vehicles sold in the month: 61870. {form} Reporting by our staff", 24 * 20 + 1,
              "c.example")
    assert world.origins() == 2


@pytest.mark.parametrize("fewer, more, new", [
    ("sold 50,210 cars", "sold 50210 cars in all", False), ("worth Rs 155 crore", "worth Rs 155.4 crore", False),
    ("sold 50,210 cars", "sold 61,870 cars", True), ("no figures here", "sold 5 cars", False),
    ("on December 21 it sold 5 cars", "it sold 5 cars", False)])
def test_new_figures(fewer, more, new):
    assert new_figures(fewer, more) == new


def test_an_old_document_added_late_does_not_point_to_a_newer_one(world):
    world.add(" ".join(STORY), 0)
    world.docs()
    door = TextIntake(world.db, world.intake, now=lambda: NOW + timedelta(hours=5))
    door.add({"url": "https://old.example", "body": " ".join(STORY),
              "date": (NOW - timedelta(days=9)).isoformat()}, "json", backfill=True)
    old, new = world.docs()
    assert old["publisher"] == "old.example" and old["origin_id"] == old["doc_id"]
    assert world.docs(NOW - timedelta(days=1)) == [old]


def test_CLN_3_two_reporters_are_two_sources(world):
    world.add(" ".join(STORY), 0)
    world.add("District offices in Example Pradesh will get 1,200 new vehicles. Tender papers seen "
              "by this newspaper show that Example Motors quoted the lowest price, about 155 crore "
              "rupees, ahead of three rivals. A senior official confirmed the award.", 1, "b.example")
    assert world.origins() == 2


def test_CLN_3_a_rewrite_that_credits_the_agency_counts_once(world):
    world.add("PTI: " + " ".join(STORY), 0)
    world.add("According to PTI, Example Motors has won a state order for 1,200 vehicles. Deliveries "
              "of the vehicles to district offices and police begin in March 2027, the company "
              "said, and the order is worth Rs 155 crore.", 2, "b.example")
    world.add("PTI: Heavy rain closed schools in the coastal districts today. Forecasters expect the "
              "showers to weaken by the weekend.", 3, "c.example")
    docs = world.docs()
    assert len({d["origin_id"] for d in docs}) == 2                  # the rain is another story
    assert all(d["origin_id"].startswith("pti:") for d in docs)


@pytest.mark.parametrize("text, agency", [
    ("NEW DELHI, Dec 22 (PTI) Sales rose.", "pti"), ("Sales rose.\n(With inputs from ANI)", "ani"),
    ("Sales rose, a minister told PTI.", "pti"), ("Sales rose. - Reuters", "reuters"),
    ("AP cabinet clears the plan", None), ("The AP government said so.", None),
    ("The PTI party in Pakistan held a rally in the city.", None)])
def test_only_a_clear_credit_names_an_agency(intake, text, agency):
    assert credit(text, intake["agencies"]) == agency


def test_text_that_is_not_english_waits_for_a_translator(world):
    world.add("मारुति की बिक्री इस महीने बढ़ी है और कंपनी खुश है")
    doc, = world.docs()
    assert doc["text_en"] is None and "needs_translation" in doc["quality_flags"]


def test_a_name_is_not_seen_before_we_knew_it(world):
    """An old article, cleaned today with today's list of names."""
    from sutra.clean.companies import load_companies
    from sutra.clean.run import mentions
    load_companies(world.db, COMPANIES, now=lambda: NOW)
    door = TextIntake(world.db, world.intake, now=lambda: NOW)
    door.add({"body": "Maruti Suzuki sold more cars.", "date": "2026-11-01T10:00:00+05:30"}, "json",
             backfill=True)
    version, _ = clean(world.db, world.intake, NOW)
    assert len(documents(world.db, version, ist(2026, 11, 5))) == 1
    assert mentions(world.db, version, ist(2026, 11, 5)) == []
    assert len(mentions(world.db, version, NOW)) == 1


def test_a_summary_may_not_be_used_as_evidence(world):
    world.add("Example… [+900 chars]", 0, title="T", description="A longer summary of the story.")
    world.add(STORY[0], 1)
    assert [d["evidence_allowed"] for d in world.docs()] == [False, True]


@pytest.mark.parametrize("text, figures", [
    ("fell from Rs 1,400 crore to Rs 900 crore", [("Rs 1,400 crore", 1.4e10, "INR"), ("Rs 900 crore", 9e9, "INR")]),
    ("rose from 10 to 12 crore", [("10", 1e8, "number"), ("12 crore", 1.2e8, "number")]),
    ("raised from 12 to 14%", [("12", 12, "percent"), ("14%", 14, "percent")]),
    ("raised from 5% to 12%", [("5%", 5, "percent"), ("12%", 12, "percent")])])
def test_CLN_2_from_one_figure_to_another_is_not_a_range(text, figures):
    got = quantities(text)
    assert [(q.words, q.low, q.unit) for q in got] == figures and all(q.low == q.high for q in got)
    assert all(text[q.start:].startswith(q.words) for q in got)


def test_CLN_2_a_range_is_still_a_range():
    q, = quantities("a growth of 12 to 14%")
    assert (q.low, q.high) == (12, 14)
