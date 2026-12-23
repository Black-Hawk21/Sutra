from datetime import date

import pytest

from sutra.text.periods import MONTHS, ends, following, read_period, shift, starts

NOVEMBER = date(2026, 11, 5)


@pytest.mark.parametrize("words, period", [
    ("Q2 FY27", "FY2027-Q2"), ("Q1FY27", "FY2027-Q1"), ("2QFY27", "FY2027-Q2"), ("fy'27", "FY2027"),
    ("the September quarter", "FY2027-Q2"), ("July-September", "FY2027-Q2"), ("second quarter", "FY2027-Q2"),
    ("quarter ended 30 June 2026", "FY2027-Q1"), ("the quarter ended June 30, 2026", "FY2027-Q1"),
    ("three months to September", "FY2027-Q2"), ("fourth quarter of FY26", "FY2026-Q4"),
    ("last quarter of FY27", "FY2027-Q4"), ("Q2 of the current fiscal", "FY2027-Q2"),
    ("FY2026-27", "FY2027"), ("2026-27", "FY2027"), ("fiscal 2027", "FY2027"), ("year ended March 2026", "FY2026"),
    ("H1 FY27", "FY2027-H1"), ("first half", "FY2027-H1"), ("nine months", "FY2026-9M"),
    ("October", "2026-10"), ("in October 2026", "2026-10"), ("December", "2025-12"), ("last month", "2026-10"),
    ("this quarter", "FY2027-Q3"), ("during the current quarter", "FY2027-Q3"), ("the quarter", "FY2027-Q2"),
    ("last quarter", "FY2027-Q2"), ("next year", "FY2028"), ("the previous financial year", "FY2026"),
    ("this fiscal", "FY2027"), ("2026", "CY2026"),
    ("सितंबर तिमाही", "FY2027-Q2"), ("पिछली तिमाही", "FY2027-Q2"), ("इस साल", "FY2027"),
    ("the half year", "FY2027-H1"), ("six months ended September", "FY2027-H1"), ("half-year", "FY2027-H1"),
    ("the full year", "FY2027"), ("last two years", None), ("the next model year", None), ("the next three years", None), ("the past few quarters", None),
    # Not clear, so nothing is guessed: is it the calendar or the financial year?
    ("Q1 2026", None), ("the festive season", None), ("a year earlier", None), ("recently", None),
    ("2026-28", None), ("1,200 crore", None)])
def test_what_a_period_means_on_5_november_2026(words, period):
    assert read_period(words, NOVEMBER) == period


@pytest.mark.parametrize("words, period", [
    ("March quarter", "FY2027-Q4"), ("Q4", "FY2027-Q4"), ("next quarter", "FY2027-Q4"), ("December", "2026-12"),
    ("Q3", "FY2027-Q3"), ("April", "2027-04"), ("second half", "FY2027-H2"), ("the quarter", "FY2027-Q3")])
def test_a_forecast_means_the_one_to_come(words, period):
    assert read_period(words, NOVEMBER, ahead=True) == period


def test_a_preview_is_about_the_quarter_that_just_ended():
    """In October a bare "September quarter" means the results that are due now."""
    assert read_period("the September quarter", date(2026, 10, 10), ahead=True) == "FY2027-Q2"
    assert read_period("the September quarter", date(2026, 12, 10), ahead=True) == "FY2028-Q2"
    assert read_period("December", date(2027, 1, 2), ahead=True) == "2026-12"
    assert read_period("December", date(2027, 2, 2), ahead=True) == "2027-12"


def test_the_same_words_mean_another_year_in_january():
    assert read_period("the December quarter", date(2027, 1, 20)) == "FY2027-Q3"
    assert read_period("nine months", date(2027, 1, 20)) == "FY2027-9M"
    assert read_period("Q4", date(2027, 5, 10)) == "FY2027-Q4"


def test_every_month_is_known_in_hindi_too():
    """जनवरी and फरवरी end in a vowel sign, which Python does not count as a letter."""
    for name, number in MONTHS.items():
        assert read_period(f"{name} में", NOVEMBER)[-2:] == f"{number:02d}", name


def test_the_first_and_last_days():
    for period, first, after in (("FY2027-Q1", date(2026, 4, 1), date(2026, 7, 1)),
                                 ("FY2027-Q4", date(2027, 1, 1), date(2027, 4, 1)),
                                 ("FY2027-H2", date(2026, 10, 1), date(2027, 4, 1)),
                                 ("FY2027-9M", date(2026, 4, 1), date(2027, 1, 1)),
                                 ("FY2027", date(2026, 4, 1), date(2027, 4, 1)),
                                 ("CY2026", date(2026, 1, 1), date(2027, 1, 1)),
                                 ("2026-12", date(2026, 12, 1), date(2027, 1, 1))):
        assert (starts(period), ends(period)) == (first, after), period


def test_the_next_period_and_the_same_one_last_year():
    assert [following(p) for p in ("FY2027-Q3", "FY2027-Q4", "2026-12", "FY2027", "CY2026", "FY2027-H1")] == [
        "FY2027-Q4", "FY2028-Q1", "2027-01", "FY2028", "CY2027", None]
    assert [shift(p, -1) for p in ("FY2027-Q3", "2026-11", "CY2026")] == ["FY2026-Q3", "2025-11", "CY2025"]
