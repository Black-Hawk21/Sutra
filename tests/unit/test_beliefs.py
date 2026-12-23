"""The belief ledger: what may change it, by how much, and what was expected."""
from datetime import timedelta

import pytest
from conftest import ist
from desk import MOTORS, PARTS
from scripted import claim

from sutra.core.text_core import belief_update
from sutra.text.beliefs import trend
from sutra.text.claims import Claim

JULY, AUGUST, OCTOBER = ist(2026, 7, 30), ist(2026, 8, 5), ist(2026, 10, 28)
Q1, Q2, Q3 = "FY2027-Q1", "FY2027-Q2", "FY2027-Q3"
GROWTH = "revenue, growth"


def grew(words, period="the September quarter", **more):
    return claim(f"revenue grew {words} from a year earlier", "sales", 1, words, "change", "up", measure="revenue",
                 period=period, **more)


def results(desk, words, when, period, site="exchange.example", **more):
    return desk.tell(f"Example Motors: revenue grew {words} from a year earlier in {period}.", when,
                     [grew(words, period, **more)], site)


# ---------- TXT-3 ----------
@pytest.mark.parametrize("site, more, effect, reason", [
    ("exchange.example", dict(modality="joke"), "attention", "JOKE"),
    ("blog.example", dict(modality="opinion", basis="none"), "attention", "NO_REASON_GIVEN"),
    ("blog.example", dict(modality="fact", basis="none"), "attention", "NO_REASON_GIVEN"),
    ("blog.example", dict(modality="opinion"), "none", "SOURCE_UNPROVEN"),
    ("daily.example", dict(modality="rumour"), "held", "RUMOUR"),
    ("daily.example", dict(), "moved", "")])
def test_TXT_3_what_may_change_a_belief(desk, site, more, effect, reason):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    before = desk.db.query("SELECT COUNT(*) AS n FROM belief WHERE cause_claim IS NOT NULL")
    results(desk, "15%", OCTOBER, "the September quarter", site, **more)
    got, = desk.claims(value=15.0)
    assert (got["effect"], got["reason"]) == (effect, reason)
    after = desk.db.query("SELECT COUNT(*) AS n FROM belief WHERE cause_claim IS NOT NULL")
    assert (after != before) == (effect == "moved")


def test_a_view_of_the_share_is_not_a_belief_about_the_business(desk):
    desk.tell("Example Motors is a screaming buy at this price, writes our columnist.", JULY,
              [claim("a screaming buy at this price", "shares", 2, modality="opinion")])
    assert desk.claims()[0]["reason"] == "VIEW_OF_THE_SHARE" and desk.db.query("SELECT * FROM belief") == []


# ---------- TXT-4 ----------
def test_TXT_4_one_origin_one_update_and_a_speaker_is_an_origin_too(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    for day, words, extra in ((11, "14%", "Steel is dear."), (13, "14%", "The monsoon was fine."),
                              (19, "17%", "He changed his mind.")):
        text = f"{extra} Example Motors: revenue grew {words} from a year earlier in Q3, thinks Sample Securities."
        desk.tell(text, ist(2026, 10, day), [grew(words, "Q3", modality="forecast", speaker=(None, "Sample Securities"))])
    got = [(c["value"], c["effect"], c["reason"]) for c in reversed(desk.claims(period=Q3))]
    assert got == [(14.0, "moved", ""), (14.0, "none", "SAID_BEFORE"), (17.0, "moved", "")]


# ---------- TXT-5 ----------
def test_TXT_5_the_expectation_is_written_before_the_text_is_read(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    results(desk, "15%", OCTOBER, "the September quarter")
    rows = desk.db.query("SELECT * FROM belief WHERE topic = :t AND period = :p ORDER BY as_of", t=GROWTH, p=Q2)
    expected, result = rows
    assert (expected["origin"], expected["mean"]) == ("expected", 10) and expected["cause_claim"] is None
    read_at = desk.claims(value=15.0)[0]["read_at"]
    assert expected["stored_at"] <= read_at and expected["as_of"] < result["as_of"]


def test_TXT_5_the_model_has_not_seen_the_text_when_the_expectation_is_stored(desk, monkeypatch):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    seen = []
    import sutra.text.run as engine
    real = engine.read_claims

    def spy(*args, **kwargs):
        seen.append(desk.db.query("SELECT mean FROM belief WHERE topic = :t AND period = :p AND origin = 'expected'",
                                  t=GROWTH, p=Q2))
        return real(*args, **kwargs)
    monkeypatch.setattr(engine, "read_claims", spy)
    results(desk, "15%", OCTOBER, "the September quarter")
    assert seen[0] == [{"mean": 10}]


@pytest.mark.parametrize("use", [False, True])
def test_TXT_5_an_expectation_printed_beside_the_result(desk, use):
    desk.lists.body["use_expectations_quoted_beside_the_result"] = use
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    text = ("Example Motors: revenue grew 15% from a year earlier in the September quarter. "
            "Analysts had expected a rise of 14%.")
    desk.tell(text, OCTOBER, [grew("15%"), claim("Analysts had expected a rise of 14%", "sales", 0, "14%", "change", "up",
                              measure="revenue", period="the September quarter", modality="forecast",
                              speaker=("Analysts", None), before=True)], "exchange.example")
    beside, = desk.claims(value=14.0)
    result, = desk.claims(value=15.0)
    assert result["effect"] == "moved"
    if use:           # the belief first goes to what analysts expected, then the result surprises less
        assert beside["effect"] == "opened" and 0 < result["revision"] < 1
    else:
        assert beside["reason"] == "EXPECTATION_QUOTED_WITH_THE_RESULT" and result["revision"] > 4.9


def quarter(desk, when, words, expected=None, site="daily.example", **more):
    """A report on the September quarter, with or without what analysts had expected."""
    text = f"By {site} on {when:%d %B at %H}: Example Motors, revenue grew {words} from a year earlier in Q2."
    claims = [grew(words, "Q2", **more)]
    if expected:
        text += f" Analysts had expected a rise of {expected}."
        claims.append(claim(f"Analysts had expected a rise of {expected}", "sales", 0, expected, "change", "up",
                            measure="revenue", period="Q2", modality="forecast", speaker=("Analysts", None), before=True))
    desk.tell(text, when, claims, site)


@pytest.mark.parametrize("result, sign", [("15%", 1), ("9%", -1)])
def test_with_no_history_the_expectation_in_the_article_tells_good_from_bad(desk, result, sign):
    quarter(desk, OCTOBER, result, "12%")
    got, = desk.claims(value=float(result[:-1]))
    assert got["effect"] == "moved" and got["revision"] * sign > 1
    assert got["mean"] - got["revision"] == 12


def test_an_expectation_published_earlier_comes_first(desk):
    """Rule TXT-5 where it can be kept: the preview was stored before the result."""
    desk.tell("Analysts expect that at Example Motors revenue grew 12% from a year earlier in Q2.", ist(2026, 10, 10), [
        grew("12%", "Q2", modality="forecast", speaker=("Analysts", None))])
    quarter(desk, OCTOBER, "15%", "14%")
    assert desk.claims(value=14.0)[0]["reason"] == "EXPECTATION_KNOWN_EARLIER"
    got, = desk.claims(value=15.0)
    assert got["mean"] - got["revision"] == 12


def test_once_the_result_is_known_an_old_forecast_changes_nothing(desk):
    quarter(desk, OCTOBER, "15%", site="exchange.example")
    known = desk.belief(GROWTH, Q2, when=ist(2026, 11, 1))
    quarter(desk, OCTOBER + timedelta(hours=3), "15%", "12%", "herald.example")
    assert desk.claims(value=12.0)[0]["reason"] == "RESULT_ALREADY_KNOWN"
    assert desk.belief(GROWTH, Q2, when=ist(2026, 11, 1)).mean == pytest.approx(known.mean)


# ---------- equation 10 ----------
def test_the_update_is_equation_10(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    before = desk.belief(GROWTH, Q2, when=OCTOBER - timedelta(days=30))
    assert before is None                              # nobody has asked yet. It is written with the next text
    results(desk, "15%", OCTOBER, "the September quarter")
    got, = desk.claims(value=15.0)
    # Official and exact: 0.5 points of rounding, printed by a source with 99 of 100 right.
    mean, _, surprise = belief_update(10, 25, 15, 0.25 / 0.98 ** 2)
    assert got["mean"] == pytest.approx(mean) and got["surprise"] == pytest.approx(surprise)


def a_claim(**more):
    return Claim(**{**dict(
        company_id=MOTORS, aspect="sales", topic=GROWTH, unit="growth", value=5.0, half_range=0.0, lean=1.0, period=Q2,
        modality="fact", basis="fundamental", speaker="", speaker_key="outlet:daily.example", speaker_kind="news",
        quote="x"), **more})


def test_a_trusted_source_moves_a_belief_more(desk):
    desk.tell("Example Motors sells cars.", JULY)
    noise = lambda outlet, tier, **more: desk.ledger().noise(a_claim(**more), outlet, tier, OCTOBER)
    filing = noise("exchange.example", "official", speaker_key="outlet:exchange.example", speaker_kind="official")
    paper = noise("daily.example", "news")
    quoted = noise("daily.example", "news", speaker_key="house:sample securities", speaker_kind="house")
    blog = noise("blog.example", "social", speaker_key="outlet:blog.example", speaker_kind="social")
    assert filing < paper < quoted < blog == float("inf")
    # A good source quoted by an unknown site is still unknown.
    assert noise("blog.example", "social", speaker_key="house:sample securities", speaker_kind="house") == blog


def test_marks_and_doubtful_kinds_add_noise(desk):
    desk.tell("Example Motors sells cars.", JULY)
    noise = lambda **more: desk.ledger().noise(a_claim(**more), "daily.example", "news", OCTOBER)
    assert noise() == pytest.approx(4 / 0.8 ** 2)                          # 18 of 20 right to start with
    assert noise(marks=("interest",)) == pytest.approx(4 * noise())
    assert noise(half_range=1.0) == pytest.approx(noise() + 1)             # "12-14%"
    assert noise(modality="opinion") > noise(modality="forecast") > noise()
    filing = dict(speaker_key="outlet:exchange.example", speaker_kind="official")
    exact = lambda **more: desk.ledger().noise(a_claim(**filing, **more), "exchange.example", "official", OCTOBER)
    assert exact(marks=("scanned",)) > 50 * exact()                        # a scan is never exact


def test_profit_jumps_about_more_than_sales(desk, lists):
    """One loss after a fire must not make us sure of the next one."""
    start = lambda topic: lists.spread(topic, "start", 100.0)
    assert start("net profit, INR") == 3 * start("revenue, INR") and start("net profit, growth") == 3 * start(GROWTH)
    assert lists.spread("net profit, INR", "noise", 100.0) == lists.spread("revenue, INR", "noise", 100.0)


def test_from_no_debt_to_some(desk):
    """Sizes are measured as a share of what was expected. A share of zero is zero."""
    for amount, when in (("0", JULY), ("0", AUGUST), ("500", OCTOBER)):
        desk.tell(f"The debt of Example Motors is Rs {amount} crore on {when:%d %B}.", when, [
            claim(f"is Rs {amount} crore", "debt and cash", 0, f"Rs {amount} crore", measure="debt")], "exchange.example")
    got, = desk.claims(value=5e9)
    assert got["mean"] - got["revision"] == 0 and got["mean"] > 4.8e9


def test_old_knowledge_fades_and_never_below_a_fresh_start(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    sure = [desk.belief(GROWTH, Q1, when=JULY + timedelta(days=d)).variance for d in (0, 10, 50, 119, 121, 900)]
    assert sure == sorted(sure) and sure[1] - sure[0] == pytest.approx(0.01 * 25 * 10, rel=1e-3)
    assert sure[0] < 1 and sure[-1] == sure[-2] == 25


def test_nothing_expected_nothing_surprising(desk):
    desk.tell("Example Parts: revenue grew 15% from a year earlier in the September quarter.", OCTOBER,
              [grew("15%", company=PARTS)])
    got, = desk.claims()
    assert (got["effect"], got["reason"], got["revision"]) == ("opened", "NO_EXPECTATION", None)


@pytest.mark.parametrize("result, sign", [("15%", -1), ("19%", 1)])
def test_guidance_replaces_past_figures(desk, result, sign):
    """The company grew 10% and promised 18%. Then 15% is a miss, not a success."""
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    desk.tell("Example Motors expects that revenue grew 18% from a year earlier in the September quarter.", AUGUST,
              [grew("18%", modality="guidance")], "exchange.example")
    told, = desk.claims(value=18.0)
    assert (told["effect"], told["revision"]) == ("moved", 8)              # the promise itself was news
    results(desk, result, OCTOBER, "the September quarter")
    got, = desk.claims(value=float(result[:-1]))
    assert got["mean"] - got["revision"] == 18 and got["revision"] * sign > 0


def test_a_debt_has_no_final_result(desk):
    """It can change again, so the company's word on it still counts."""
    said = lambda n: f"is Rs {n} crore"
    for n, when, more in (("900", JULY, {}), ("600", AUGUST, dict(modality="guidance"))):
        desk.tell(f"The debt of Example Motors {said(n)}, on {when:%d %B}.", when, [
            claim(said(n), "debt and cash", 0, f"Rs {n} crore", measure="debt", **more)], "exchange.example")
    assert desk.claims(value=6e9)[0]["effect"] == "moved"


def test_two_different_figures_in_one_text_move_nothing(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    text = "At Example Motors revenue grew 12% from a year earlier in Q2. Later on: revenue grew 15% from a year earlier in Q2."
    desk.tell(text, OCTOBER, [grew("12%", "Q2"), grew("15%", "Q2")])
    assert {c["reason"] for c in desk.claims(period=Q2)} == {"TWO_FIGURES"}
    assert desk.belief(GROWTH, Q2).mean == 10


def test_last_years_figure_gives_the_season(desk):
    """"Rs 640 crore, against Rs 580 crore a year earlier" is two quarters of history."""
    text = "The revenue of Example Motors was Rs 640 crore in the June quarter, against Rs 580 crore a year earlier."
    desk.tell(text, AUGUST, [
        claim("was Rs 640 crore in the June quarter", "sales", 1, "Rs 640 crore", measure="revenue", period="the June quarter"),
        claim("against Rs 580 crore a year earlier", "sales", 0, "Rs 580 crore", measure="revenue", period="a year earlier")])
    assert desk.belief("revenue, INR", "FY2026-Q1").mean == 5.8e9
    desk.tell("Example Motors sells cars.", OCTOBER)
    assert desk.belief("revenue, INR", Q2).mean == 6.4e9                  # no season known for that quarter yet
    assert desk.belief("revenue, INR", "FY2028-Q1").mean == pytest.approx(6.4e9 * 640 / 580)    # and for this one it is


def test_analysts_replace_guidance_and_past_figures(desk):
    """Section 8.4: consensus first, then guidance, then the trend. Never an average."""
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    desk.tell("Example Motors expects that revenue grew 18% from a year earlier in the September quarter.", AUGUST,
              [grew("18%", modality="guidance")], "exchange.example")
    quarter(desk, OCTOBER, "15%", "14%")
    got, = desk.claims(value=15.0)
    assert got["mean"] - got["revision"] == 14 and got["revision"] > 0
    assert desk.claims(value=14.0)[0]["reason"] == "SETS_EXPECTATION"


def test_one_broker_moves_the_expectation_only_by_his_record(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    desk.tell("At Example Motors revenue grew 20% from a year earlier in Q2, thinks Sample Securities.", ist(2026, 10, 10),
              [grew("20%", "Q2", modality="forecast", speaker=(None, "Sample Securities"))])
    assert 10 < desk.belief(GROWTH, Q2).mean < 13


def test_a_text_read_late_joins_at_the_end(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    results(desk, "15%", OCTOBER, "the September quarter")
    was = desk.db.query("SELECT * FROM belief ORDER BY topic, period, as_of")
    desk.file("Example Motors: revenue grew 14% from a year earlier in Q2, says a paper of early October.",
              ist(2026, 10, 27), [grew("14%", "Q2")])
    desk.read(ist(2026, 10, 30))
    now = desk.db.query("SELECT * FROM belief ORDER BY topic, period, as_of")
    assert all(row in now for row in was) and len(now) > len(was)
    late = [r for r in now if r not in was and r["cause_claim"]]
    assert late[0]["as_of"] > OCTOBER


# ---------- the trend and season model ----------
WIDE = lambda mean: 5.0


@pytest.mark.parametrize("unit, history, period, mean", [
    # Money follows the season: last year's quarter, moved by the usual yearly change.
    ("INR", {"FY2026-Q3": 200, "FY2026-Q4": 120, "FY2027-Q1": 110, "FY2026-Q1": 100, "FY2027-Q2": 132, "FY2026-Q2": 120},
     "FY2027-Q3", 220),
    ("INR", {"FY2027-Q1": 100, "FY2027-Q2": 90}, "FY2027-Q3", 90),         # no season known yet: the latest
    ("INR", {"FY2026-Q1": -10, "FY2027-Q1": -4, "FY2026-Q2": 5}, "FY2027-Q2", 11),    # a loss: by difference
    ("percent", {"FY2026-Q1": 10, "FY2027-Q1": 11, "FY2026-Q2": 14}, "FY2027-Q2", 15),
    # Growth already compares with last year, so the season is in it.
    ("growth", {"FY2026-Q4": 30, "FY2027-Q1": 10, "FY2027-Q2": 14, "FY2026-Q2": 40, "FY2026-Q3": 6},
     "FY2027-Q3", 15)])
def test_what_past_figures_lead_to(unit, history, period, mean):
    assert trend(history, period, unit, WIDE)[0] == pytest.approx(mean)


def test_the_trend_learns_from_its_own_misses():
    steady = {f"FY{y}-Q{q}": 10.0 for y in (2025, 2026) for q in (1, 2, 3, 4)}
    wild = {p: v + (30 if i % 2 else 0) for i, (p, v) in enumerate(steady.items())}
    assert trend(steady, "FY2027-Q1", "growth", WIDE)[1] == 2.5            # never surer than half the usual
    assert trend(wild, "FY2027-Q1", "growth", WIDE)[1] > 10


def test_the_further_ahead_the_less_sure(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    desk.tell("Example Motors sells cars.", AUGUST)
    sure = [desk.belief(GROWTH, f"FY{y}-Q{q}", when=AUGUST).variance for y, q in ((2027, 2), (2027, 3), (2027, 4), (2028, 1))]
    assert sure == [25, 50, 75, 100] and desk.belief(GROWTH, "FY2028-Q2", when=AUGUST) is None


def test_a_quarter_that_is_not_over_leads_to_nothing_yet(desk):
    desk.tell("Demand for Example Motors is strong.", OCTOBER, [claim("Demand for Example Motors is strong", "sales", 1)])
    desk.tell("Example Motors sells cars.", ist(2026, 11, 20))
    assert desk.belief("sales, level", "FY2027-Q4") is None
    desk.tell("Example Motors sells many cars.", ist(2027, 1, 5))
    assert desk.belief("sales, level", "FY2027-Q4").mean > 0


def test_expectations_are_renewed_by_new_figures_until_a_claim_is_used(desk):
    results(desk, "10%", JULY, "the quarter ended 30 June 2026")
    results(desk, "20%", OCTOBER, "the September quarter")
    desk.tell("Example Motors sells cars.", ist(2026, 11, 1))
    q3 = desk.db.query("SELECT mean, origin FROM belief WHERE topic = :t AND period = :p ORDER BY as_of", t=GROWTH, p=Q3)
    assert [r["origin"] for r in q3] == ["expected", "expected"] and q3[0]["mean"] == 10 and q3[1]["mean"] > 14
