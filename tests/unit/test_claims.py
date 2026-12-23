"""Reading the claims of one text. The model's answers here are written by hand."""
from datetime import date

import pytest
from desk import MOTORS
from scripted import ClaimReader, claim

from sutra.clean.companies import load_companies
from sutra.clean.entities import Names
from sutra.db import Database
from sutra.llm import Client
from sutra.text.claims import Source, read_claims

DAY = date(2026, 11, 5)


@pytest.fixture(scope="module")
def names():
    from desk import EXAMPLES, ist
    db = Database()
    db.create_schema()
    load_companies(db, EXAMPLES / "companies.yaml", now=lambda: ist(2025, 1, 1))
    return Names(db, ist(2026, 11, 5))


@pytest.fixture
def read(names, config, lists):
    def run(text, *answers, tier="news", day=DAY):
        db = Database()
        db.create_schema()
        return read_claims(Client(db, config), ClaimReader({text[:30]: answers}), lists, names,
                           {MOTORS: ["Example Motors", "Comet"]}, text, "doc-1",
                           Source("daily.example", tier, day, "salt"))
    return run


@pytest.fixture
def one(read):
    def run(text, *answers, **more):
        got, = read(text, *answers, **more).claims
        return got
    return run


# ---------- TXT-2: quote, speaker, modality, basis ----------
def test_TXT_2_a_claim_whose_words_are_not_in_the_text_is_dropped(read):
    text = "Example Motors said its revenue rose 12% in the September quarter."
    got = read(text, claim("revenue rose 13% in the September quarter", "sales", 1),
               claim("its revenue rose 12%", "sales", 1), claim("Example", "sales", 1))
    assert [c.quote for c in got.claims] == ["its revenue rose 12%"] and len(got.dropped) == 2


@pytest.mark.parametrize("speaker, kind, key", [
    (None, "news", "outlet:daily.example"),
    ((None, "the company"), "company", MOTORS),
    (("Asha Verma", "Example Motors"), "company", MOTORS),
    ((None, "Example Motors Ltd."), "company", MOTORS),               # another spelling
    (("Ravi Kumar", "Sample Securities"), "house", "house:sample securities"),
    (("Analysts", None), "consensus", "consensus"),
    (("Somebody Else", "Nobody Bank"), "person", "unclear:daily.example")])   # not in the text
def test_TXT_2_who_is_speaking(one, speaker, kind, key):
    text = ("Example Motors will do well, Asha Verma of the company said. Ravi Kumar of Sample Securities and "
            "other Analysts agree: demand is strong.")
    got = one(text, claim("demand is strong", "sales", 1, modality="opinion", speaker=speaker))
    assert (got.speaker_kind, got.speaker_key) == (kind, key)


@pytest.mark.parametrize("quote, kind", [
    ("Analysts had expected a rise of 12%", "consensus"), ("above the Street estimate of 12%", "consensus"),
    ("against market expectations of 12%", "consensus"), ("our reporter expected a rise of 12%", "news"),
    ("the carmaker estimates a rise of 12%", "news")])
def test_what_analysts_expect_is_known_without_a_speaker(one, quote, kind):
    got = one(f"Example Motors: {quote} in revenue in the September quarter.", claim(
        quote, "sales", 0, "12%", "change", "up", measure="revenue", period="the September quarter", modality="forecast"))
    assert (got.speaker_kind, got.value) == (kind, 12)


def test_TXT_8_a_person_is_kept_as_a_hash(one):
    text = "Demand for Example Motors is strong, said Meera Rao in a post."
    said = claim("Demand for Example Motors is strong", "sales", 1, modality="opinion", speaker=("Meera Rao", None))
    got = one(text, said, tier="social")
    assert got.speaker_kind == "person" and "meera" not in (got.speaker_key + got.speaker).lower()
    assert one(text, said).speaker_key == got.speaker_key            # the same person, the same key


def test_unnamed_people_are_a_rumour_whatever_the_model_says(one):
    text = "Example Motors is about to sell its plant, two people familiar with the matter said."
    got = one(text, claim("about to sell its plant", "capacity", modality="fact",
                          speaker=("two people familiar with the matter", None)))
    assert got.modality == "rumour"
    text = "Example Motors has reportedly sold its plant."
    assert one(text, claim("has reportedly sold its plant", "capacity")).modality == "rumour"


@pytest.mark.parametrize("quote, period, modality", [
    ("revenue will grow 12% in the September quarter", "the September quarter", "forecast"),
    ("revenue grew 12% in FY27", "FY27", "forecast"),                 # the year is not over
    ("revenue grew 12% in the September quarter", "the September quarter", "fact")])
def test_a_prediction_is_never_a_fact(one, quote, period, modality):
    text = f"At Example Motors {quote}, by our count."
    got = one(text, claim(quote, "sales", 1, "12%", "change", "up", measure="revenue", period=period))
    assert got.modality == modality


def test_words_about_the_future_are_not_a_fact_without_a_number_either(one):
    text = "Example Motors plans to add dealers. Demand will improve."
    assert one(text, claim("Demand will improve", "sales", 1)).modality == "forecast"


def test_more_claims_than_asked_for_are_cut_not_refused(read, lists):
    text = "Example Motors: " + " ".join(f"point {i} is fine." for i in range(30))
    answers = [claim(f"point {i} is fine", list(lists.aspects)[i % 10], i // 10 - 1) for i in range(30)]
    assert len(read(text, *answers).claims) == lists.reading["claims_per_text"]


def test_guidance_is_only_what_the_company_says_itself(one):
    text = "Example Motors will see revenue grow 12% in the March quarter, the company and Sample Securities said."
    ask = dict(quote="revenue grow 12% in the March quarter", aspect="sales", level=1, number="12%", kind="change",
               moved="up", measure="revenue", period="the March quarter")
    assert one(text, claim(**ask, modality="forecast", speaker=(None, "the company"))).modality == "guidance"
    assert one(text, claim(**ask, modality="guidance", speaker=(None, "Sample Securities"))).modality == "forecast"
    filing = one(text, claim(**ask, modality="guidance"), tier="official")
    assert (filing.modality, filing.speaker_key) == ("guidance", MOTORS)


# ---------- numbers are read by code ----------
@pytest.mark.parametrize("quote, words, measure, kind, moved, topic, value", [
    ("revenue rose 12% this time", "12%", "revenue", "change", "up", "revenue, growth", 12),
    ("revenue fell 12% this time", "12%", "revenue", "change", "down", "revenue, growth", -12),
    ("revenue rose 12% to Rs 1,200 crore", "Rs 1,200 crore", "revenue", "size", None, "revenue, INR", 1.2e10),
    ("revenue rose 12% to Rs 1,200 crore", "1,200", "revenue", "size", None, "revenue, INR", 1.2e10),
    ("the margin was 11.2% of sales", "11.2%", "operating margin", "size", None, "operating margin, percent", 11.2),
    ("the margin rose by 120 bps", "120 bps", "operating margin", "change", "up", "operating margin, points", 1.2),
    ("the share fell 2 percentage points", "2", "market share", "change", "down", "market share, points", -2),
    ("it sold 41,200 vehicles", "41,200", "units sold", "size", None, "units sold, number", 41200),
    ("a net loss of Rs 40 crore", "Rs 40 crore", "net profit", "size", None, "net profit, INR", -4e8),
    ("a profit of Rs 9 crore after a loss of Rs 40 crore", "Rs 9 crore", "net profit", "size", None,
     "net profit, INR", 9e7),
    ("from a profit of Rs 9 crore to a loss of Rs 40 crore", "Rs 40 crore", "net profit", "size", None,
     "net profit, INR", -4e8)])
def test_the_number_and_its_sign_come_from_the_words(one, quote, words, measure, kind, moved, topic, value):
    got = one(f"At Example Motors {quote} in October.", claim(quote, "sales", 0, words, kind, moved, measure=measure,
                                                             period="October"))
    assert (got.topic, got.value, got.period) == (topic, pytest.approx(value), "2026-10")


def test_a_range_is_its_middle_and_its_width(one):
    text = "Example Motors expects revenue growth of 12-14% in FY27."
    got = one(text, claim("expects revenue growth of 12-14% in FY27", "sales", 1, "12-14%", "change", "up",
                          measure="revenue", period="FY27", modality="guidance", speaker=(None, "Example Motors")))
    assert (got.value, got.half_range) == (13, 1)


@pytest.mark.parametrize("quote, words, measure, kind, moved", [
    ("revenue rose 12% and 14% there", "13%", "revenue", "change", "up"),             # not in the quote
    ("the margin rose 2% this time", "2%", "operating margin", "change", "up"),       # of what? not clear
    ("profit rose by Rs 50 crore", "Rs 50 crore", "net profit", "change", "up"),
    ("the loss widened 20% this time", "20%", "net profit", "change", "up"),
    ("it sold cars for Rs 50 crore", "Rs 50 crore", "units sold", "size", None),      # rupees are not cars
    ("the target is Rs 3,450 a share", "Rs 3,450", "other", "size", None)])
def test_a_number_that_is_not_clear_leaves_only_the_level(one, quote, words, measure, kind, moved):
    got = one(f"At Example Motors {quote}.", claim(quote, "sales", 1, words, kind, moved, measure=measure))
    assert (got.topic, got.value, got.marks) == ("sales, level", 1, ("number_not_used",))


def test_a_direction_that_the_words_deny_is_dropped(read):
    got = read("At Example Motors revenue fell 12% in October.",
               claim("revenue fell 12% in October", "sales", 1, "12%", "change", "up", measure="revenue"))
    assert got.claims == [] and "direction" in got.dropped[0][0]


# ---------- what a claim is about ----------
def test_parts_and_comparisons_have_their_own_topic(read):
    text = "Example Motors: SUV sales rose 30% in October, all sales rose 6%, and 2% on the month before. Comet did well."
    ask = dict(aspect="sales", level=1, kind="change", moved="up", measure="units sold", period="October")
    got = read(text, claim("SUV sales rose 30%", number="30%", part="the SUV segment", **ask),
               claim("all sales rose 6%", number="6%", part="Total", **ask),
               claim("6%, and 2% on the month before", number="2%", against="previous_period", **ask),
               claim("Comet did well", "sales", 1, part="Comet"))
    assert [c.topic for c in got.claims] == [
        "units sold, growth / suv", "units sold, growth", "units sold, growth on the period before",
        "sales, level / product:comet"]


def test_the_period(one):
    text = "Demand at Example Motors is strong. Debt is Rs 90 crore. Revenue rose 5%. It rose 7% in July."
    assert one(text, claim("is strong", "sales", 1)).period == "FY2027-Q3"                       # now
    assert one(text, claim("Debt is Rs 90 crore", "debt and cash", 0, "Rs 90 crore", measure="debt")).period == "any"
    rose = dict(aspect="sales", level=1, kind="change", moved="up", measure="revenue")
    assert one(text, claim("Revenue rose 5%", number="5%", **rose)).period is None
    assert one(text, claim("rose 7% in July", number="7%", period="July", **rose)).period == "2026-07"
    assert one(text, claim("rose 7% in July", number="7%", period="August", **rose)).period is None   # not in the text


def test_a_forecast_of_a_figure_the_text_reports_is_the_old_expectation(read):
    """Even when the model does not say so. A forecast for a later quarter is not."""
    text = ("At Example Motors revenue rose 15% in the September quarter. Analysts saw revenue up 12%. "
            "They see revenue up 9% in the March quarter.")
    rose = dict(aspect="sales", level=1, kind="change", moved="up", measure="revenue")
    got = read(text, claim("revenue rose 15%", number="15%", period="the September quarter", **rose),
               claim("Analysts saw revenue up 12%", number="12%", period="the September quarter", modality="forecast",
                     speaker=("Analysts", None), **rose),
               claim("see revenue up 9%", number="9%", period="the March quarter", modality="forecast",
                     speaker=("Analysts", None), **rose))
    assert [c.marks for c in got.claims] == [(), ("expected_before",), ()]


def test_the_same_claim_twice_is_one(read):
    said = claim("revenue rose 5%", "sales", 1, "5%", "change", "up", measure="revenue")
    assert len(read("At Example Motors revenue rose 5% again.", said, said).claims) == 1
