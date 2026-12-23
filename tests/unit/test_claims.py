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
    assert [c.quote for c in got.claims] == [text] and len(got.dropped) == 2      # a short quote is shown in its sentence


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


# ---------- what the first run with the real model taught us ----------
def up(quote, number, measure="other", **more):
    return claim(quote, "sales", 1, number, "change", "up", measure=measure, **more)


def test_up_6_percent_means_what_the_sentence_before_was_about(read):
    """The real model wrote "other" for the measure of both growth rates."""
    text = ("Example Motors sold 41,200 vehicles in October 2026, up 6% from a year earlier. Sales of SUVs rose 30% from "
            "a year earlier.")
    got = read(text, claim("sold 41,200 vehicles in October 2026", "sales", 1, "41,200", measure="units sold",
                           period="October 2026"),
               up("Sales of SUVs rose 30% from a year earlier", "30%", part="SUVs"),
               up("up 6% from a year earlier", "6%", period="October 2026")).claims
    assert [(c.topic, c.value, c.period) for c in got] == [
        ("units sold, number", 41200, "2026-10"), ("units sold, growth", 6, "2026-10"),
        ("units sold, growth / suv", 30, "2026-10")]
    assert "period_from_context" in got[2].marks and got[0].marks == ()


@pytest.mark.parametrize("quote, given, period, measure", [
    ("revenue rose 6%", "other", "October", "revenue"), ("volumes rose 6%", "other", "Q2", "units sold"),
    ("sales rose 6%", "revenue", "October", "units sold"),            # monthly sales are counted in vehicles
    ("sales rose 6%", "other", "Q2", "revenue"), ("sales rose 6%", "units sold", "Q2", "units sold"),
    ("the unit's sales rose 6%", "other", "Q2", "revenue"), ("sales by value rose 6%", "units sold", "October", "revenue"),
    ("राजस्व 6% बढ़ा", "other", "Q2", "revenue"), ("बिक्री 6% बढ़ी", "revenue", "October", "units sold")])
def test_which_kind_of_sales_is_decided_by_the_words(one, quote, given, period, measure):
    got = one(f"At Example Motors {quote} in {period}.", up(quote, "6%", given, period=period))
    assert got.topic == f"{measure}, growth"


@pytest.mark.parametrize("quote, aspect, topic", [
    ("profits rose 6% there", "profit", "net profit, growth"), ("the margin rose 60 bps", "margin", "operating margin, points"),
    ("other income rose 6%", "profit", "profit, level")])
def test_a_plain_word_has_its_usual_meaning(one, quote, aspect, topic):
    number = "60 bps" if "bps" in quote else "6%"
    assert one(f"At Example Motors {quote} in Q2.", claim(quote, aspect, 1, number, "change", "up", measure="other",
                                                         period="Q2")).topic == topic


def test_the_period_is_taken_from_the_sentence_before(read):
    text = ("Revenue of Example Motors grew 15% in the September quarter. Analysts had expected a rise of 12%. The "
            "operating margin improved to 12.2%. For the half year, revenue grew 9%. It will grow 20%, the paper thinks.")
    got = read(text, up("grew 15% in the September quarter", "15%", "revenue", period="the September quarter"),
               up("Analysts had expected a rise of 12%", "12%", "revenue", modality="forecast", speaker=("Analysts", None)),
               claim("to 12.2%", "margin", 1, "12.2%", measure="operating margin"),
               up("For the half year, revenue grew 9%", "9%", "revenue", period="the half year"),
               up("It will grow 20%", "20%", "revenue")).claims
    assert [(c.value, c.period) for c in got] == [
        (15, "FY2027-Q2"), (12, "FY2027-Q2"), (12.2, "FY2027-Q2"), (9, "FY2027-H1"), (20, None)]
    assert "expected_before" in got[1].marks                          # "had expected", whatever the model says
    assert got[2].quote == "The operating margin improved to 12.2%."  # "to 12.2%" would show little


def test_a_headline_takes_the_only_period_of_the_text(read):
    text = "Example Motors: revenue up 15%. The September quarter was good, with 9,000 vehicles sold."
    sold = claim("with 9,000 vehicles sold", "sales", 1, "9,000", measure="units sold", period="The September quarter")
    assert [c.period for c in read(text, up("revenue up 15%", "15%", "revenue"), sold).claims] == ["FY2027-Q2"] * 2
    text += " In July it had sold 2,000 units."
    more = claim("In July it had sold 2,000 units", "sales", 1, "2,000", measure="units sold", period="July")
    assert read(text, up("revenue up 15%", "15%", "revenue"), sold, more).claims[0].period is None    # two: not clear


@pytest.mark.parametrize("quote, number", [
    ("has repaid loans of Rs 500 crore", "Rs 500 crore"), ("borrowed Rs 500 crore from banks", "Rs 500 crore"),
    ("cut its debt by Rs 500 crore", "Rs 500 crore"), ("prepaid debt worth Rs 500 crore", "Rs 500 crore")])
def test_money_that_was_repaid_is_not_the_debt(one, quote, number):
    """The real model gave the Rs 500 crore that was repaid as the size of the debt."""
    got = one(f"Example Motors {quote}.", claim(quote, "debt and cash", 1, number, measure="debt"))
    assert (got.topic, got.marks) == ("debt and cash, level", ("number_not_used",))


@pytest.mark.parametrize("period", ["a year earlier", None, "the June quarter"])
@pytest.mark.parametrize("quote", ["against Rs 580 crore a year earlier",
                                   "was Rs 640 crore in the June quarter, against Rs 580 crore a year earlier"])
def test_the_figure_of_a_year_earlier_belongs_to_that_year(read, quote, period):
    text = "The revenue of Example Motors was Rs 640 crore in the June quarter, against Rs 580 crore a year earlier."
    got = read(text, claim(quote, "sales", 0, "Rs 580 crore", measure="revenue", period=period),
               claim("was Rs 640 crore in the June quarter", "sales", 1, "Rs 640 crore", measure="revenue",
                     period="the June quarter")).claims
    assert {(c.period, c.value) for c in got} == {("FY2027-Q1", 6.4e9), ("FY2026-Q1", 5.8e9)}


def test_an_older_figure_without_a_date_is_not_todays(read):
    text = "The debt of Example Motors fell from Rs 1,400 crore to Rs 900 crore. Its margin was 12% against 11%."
    got = read(text, claim("fell from Rs 1,400 crore to Rs 900 crore", "debt and cash", 1, "Rs 1,400 crore", measure="debt"),
               claim("fell from Rs 1,400 crore to Rs 900 crore", "debt and cash", 1, "Rs 900 crore", measure="debt"),
               claim("Its margin was 12% against 11%", "margin", 0, "11%", measure="operating margin", period=None)).claims
    assert [(c.unit, c.value) for c in got if c.unit != "level"] == [("INR", 9e9)]


def test_the_figure_of_the_quarter_before(read):
    text = ("Example Motors: the margin was 12% in the September quarter, against 11% in the June quarter. Revenue rose "
            "5%. Costs were 70% against 60%.")
    margin = dict(aspect="margin", level=0, measure="operating margin")
    got = read(text, claim("was 12% in the September quarter", number="12%", period="the September quarter", **margin),
               claim("against 11% in the June quarter", number="11%", period="the June quarter", **margin),
               up("Revenue rose 5%", "5%", "revenue"),
               claim("70% against 60%", number="60%", **margin)).claims
    assert [(c.unit, c.value, c.period) for c in got] == [
        ("percent", 12, "FY2027-Q2"), ("percent", 11, "FY2027-Q1"), ("growth", 5, "FY2027-Q2"), ("level", 0, "FY2027-Q3")]


def test_a_time_that_cannot_be_placed_is_not_replaced_by_another(read):
    text = "Example Motors: revenue rose 15% in the September quarter. In the festive weeks revenue rose 40%."
    got = read(text, up("revenue rose 15% in the September quarter", "15%", "revenue", period="the September quarter"),
               up("In the festive weeks revenue rose 40%", "40%", "revenue", period="the festive weeks")).claims
    assert [(c.value, c.period) for c in got] == [(15, "FY2027-Q2"), (40, None)]


def test_two_figures_for_one_thing_are_marked(read):
    text = "Example Motors: revenue rose 12% in the September quarter. Revenue rose 15% in the September quarter."
    got = read(text, *(up(f"evenue rose {n} in the September quarter".replace("evenue", w), n, "revenue",
                          period="the September quarter") for w, n in (("revenue", "12%"), ("Revenue", "15%")))).claims
    assert [c.marks for c in got] == [("two_figures",)] * 2


@pytest.mark.parametrize("quote, number, value", [
    ("Rs 40 crore for the quarter", "Rs 40 crore", -4e8), ("posted a Rs 40 crore net loss", "Rs 40 crore", -4e8),
    ("made Rs 9 crore, against", "Rs 9 crore", 9e7)])
def test_a_loss_is_seen_in_the_sentence(one, quote, number, value):
    text = {"Rs 40 crore for the quarter": "Example Motors reported a net loss of Rs 40 crore for the quarter.",
            "posted a Rs 40 crore net loss": "Example Motors posted a Rs 40 crore net loss, after a profit.",
            "made Rs 9 crore, against": "Example Motors made Rs 9 crore, against a loss last year."}[quote]
    got = one(text, claim(quote, "profit", 0, number, measure="net profit", period=None))
    assert (got.unit, got.value) == ("INR", value)


def test_rs_does_not_end_a_sentence(one):
    text = "Example Motors reported a net loss of Rs. 40 crore. It was a hard year."
    assert one(text, claim("40 crore", "profit", -2, "40 crore", measure="net profit")).quote == (
        "Example Motors reported a net loss of Rs. 40 crore.")


GREW = "Revenue of Example Motors grew 15% in the September quarter."
MARGIN = "The operating margin of Example Motors was 12.2% in the September quarter."
PROFIT = "Example Motors made a net profit of Rs 90 crore in the September quarter."
FACTS = {GREW: up("grew 15% in the September quarter", "15%", "revenue", period="the September quarter"),
         MARGIN: claim("was 12.2% in the September quarter", "margin", 0, "12.2%", measure="operating margin",
                       period="the September quarter"),
         PROFIT: claim("made a net profit of Rs 90 crore in the September quarter", "profit", 1, "Rs 90 crore",
                       measure="net profit", period="the September quarter")}


@pytest.mark.parametrize("fact, sentence, topic, value, half", [
    (GREW, "Analysts had expected a rise of 12%.", "revenue, growth", 12, 0),
    (GREW, "That beat the Street estimate of 12%.", "revenue, growth", 12, 0),
    (GREW, "Economists had forecast a fall of 3%.", "revenue, growth", -3, 0),
    (GREW, "Analysts had expected growth of 12-14%.", "revenue, growth", 13, 1),
    (MARGIN, "Analysts had estimated 11.5%.", "operating margin, percent", 11.5, 0),
    (PROFIT, "Analysts had expected Rs 80 crore.", "net profit, INR", 8e8, 0),
    (PROFIT, "Analysts had expected a loss of Rs 10 crore.", "net profit, INR", -1e8, 0)])
def test_what_analysts_had_expected_is_found_when_the_model_leaves_it_out(read, fact, sentence, topic, value, half):
    """The real model once skipped "Analysts had expected a rise of 12%"."""
    first, got = read(f"{fact} {sentence}", FACTS[fact]).claims
    assert (got.topic, got.value, got.half_range, got.period) == (topic, value, half, "FY2027-Q2")
    assert (got.speaker_kind, got.modality, got.quote) == ("consensus", "forecast", sentence)
    assert got.marks == ("expected_before", "found_by_code") and first.marks == ()


def test_result_and_expectation_in_one_sentence(read):
    text = "Revenue of Example Motors grew 15% in the September quarter, against the 12% that analysts had expected."
    assert [c.value for c in read(text, FACTS[GREW]).claims] == [15, 12]


@pytest.mark.parametrize("text", [
    f"{GREW} Analysts had expected a rise of 15%.",
    "Revenue of Example Motors grew 15% in the September quarter, just the 15% that analysts had expected."])
def test_a_result_that_was_fully_expected(read, text):
    """No surprise at all is worth knowing too."""
    got = read(text, FACTS[GREW]).claims
    assert [(c.value, c.modality) for c in got] == [(15, "fact"), (15, "forecast")]


@pytest.mark.parametrize("sentence", [
    "Analysts expect a rise of 12% next year.",                       # about the future
    "Analysts had expected a rise.",                                  # no number
    "Analysts had expected a rise of 12% or even 13%.",               # which one?
    "Analysts had expected a rise after last year's fall of 12%.",    # up or down?
    "The company had expected a rise of 12%.",                        # not the market
    "Analysts had expected 12 new models.",                           # another kind of number
    "Analysts had expected Rs 80 crore.",                             # no figure of this kind was reported
    "At Example Parts, analysts had expected a rise of 12%."])        # another company
def test_code_adds_nothing_when_it_is_not_clear(read, sentence):
    assert [c.value for c in read(f"{GREW} {sentence}", FACTS[GREW]).claims] == [15]


def test_code_does_not_repeat_the_model(read):
    said = up("Analysts had expected a rise of 12%", "12%", "revenue", modality="forecast", speaker=("Analysts", None))
    got = read(f"{GREW} Analysts had expected a rise of 12%.", FACTS[GREW], said).claims
    assert [c.value for c in got] == [15, 12] and "found_by_code" not in got[1].marks


def test_an_expectation_before_any_result_is_left_alone(read):
    assert [c.value for c in read(f"Analysts had expected a rise of 12%. {GREW}", FACTS[GREW]).claims] == [15]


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
