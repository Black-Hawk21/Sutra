"""Source records: how good each source has been, by what was known at the time."""
from datetime import timedelta

import pytest
from conftest import ist
from desk import MOTORS
from scripted import claim

from sutra.text.sources import check_claims, record, store_profiles

DAY = timedelta(days=1)
GROWTH = "revenue, growth"


def grew(words, **more):
    return claim(f"revenue grew {words} from a year earlier", "sales", 1, words, "change", "up", measure="revenue",
                 period="the September quarter", **more)


def says(desk, words, when, site="daily.example", extra="", **more):
    desk.tell(f"{extra} Example Motors: revenue grew {words} from a year earlier in the September quarter.", when,
              [grew(words, **more)], site)


OCTOBER = ist(2026, 10, 5)


def test_TXT_9_a_record_counts_only_what_was_settled_before(desk, lists, config):
    kept = lambda when: record(desk.db, lists, config, "outlet:daily.example", "news", "fact", when)
    says(desk, "12%", OCTOBER)
    assert kept(ist(2026, 12, 1)).checked == 0
    filed = ist(2026, 10, 28, 17)
    says(desk, "15%", filed, "exchange.example")                 # the true figure
    assert kept(filed).checked == 0                              # the moment itself is not "before"
    after = kept(filed + timedelta(seconds=1))
    assert (after.right, after.checked) == (0, 1)
    assert after.reliability == pytest.approx(18 / 21)
    assert kept(ist(2026, 10, 27)).checked == 0                  # and history does not change


def test_a_forecast_may_miss_by_a_little_and_a_fact_may_not(desk):
    house = dict(modality="forecast", speaker=(None, "Sample Securities"))
    says(desk, "14%", OCTOBER, extra="Sample Securities writes.", **house)
    says(desk, "14%", OCTOBER + DAY, extra="Our own count.")
    says(desk, "15%", OCTOBER + 20 * DAY, "exchange.example")
    settled = {r["modality"]: r["correct"] for r in desk.db.query(
        "SELECT c.modality, k.correct FROM claim_check k JOIN claim c ON c.claim_id = k.claim_id")}
    assert settled == {"forecast": True, "fact": False}


def test_facts_and_predictions_have_separate_records(desk, lists, config):
    says(desk, "25%", OCTOBER, modality="forecast")
    says(desk, "15%", OCTOBER + 20 * DAY, "exchange.example")
    kept = lambda modality: record(desk.db, lists, config, "outlet:daily.example", "news", modality, ist(2026, 12, 1))
    assert (kept("forecast").checked, kept("fact").checked) == (1, 0)
    assert kept("opinion").start == (11, 20) and kept("fact").start == (18, 20)


def test_without_a_filing_two_other_papers_must_agree(desk):
    says(desk, "12%", OCTOBER, "herald.example", "First.")
    settled = lambda: {(r["outlet"], r["correct"]) for r in desk.db.query(
        "SELECT c.outlet, k.correct FROM claim_check k JOIN claim c ON c.claim_id = k.claim_id")}
    says(desk, "15%", OCTOBER + DAY, "daily.example", "A second paper has counted for itself.")
    assert settled() == set()
    says(desk, "15%", OCTOBER + 2 * DAY, "blog.example", "An unknown blog agrees with that.")
    assert settled() == set()                                    # an unlisted site proves nothing
    desk.intake["publishers"]["news"].append("third.example")
    says(desk, "15%", OCTOBER + 3 * DAY, "third.example", "And here is one more paper, with its own reporters.")
    assert ("herald.example", False) in settled() and ("daily.example", True) not in settled()


def test_a_source_cannot_confirm_itself(desk):
    for i in range(4):
        says(desk, "15%", OCTOBER + i * DAY, "daily.example", f"Report number {i} by our own desk, written afresh.")
    assert desk.db.query("SELECT * FROM claim_check") == []


def test_a_papers_second_story_does_not_help_to_confirm_its_first(desk):
    settled = lambda: {(r["outlet"], r["correct"]) for r in desk.db.query(
        "SELECT c.outlet, k.correct FROM claim_check k JOIN claim c ON c.claim_id = k.claim_id")}
    says(desk, "15%", OCTOBER, "daily.example", "The first story, by the desk in the capital.")
    says(desk, "15%", OCTOBER + DAY, "herald.example", "Another paper with a reporter of its own at the gate.")
    says(desk, "15%", OCTOBER + 2 * DAY, "daily.example", "A follow-up with pictures of the showroom and its owner.")
    assert not {outlet for outlet, _ in settled()} & {"daily.example"}


def test_a_debt_that_changed_does_not_make_the_old_figure_wrong(desk):
    for amount, site, when in (("900", "daily.example", OCTOBER), ("500", "exchange.example", OCTOBER + 60 * DAY)):
        desk.tell(f"The debt of Example Motors is Rs {amount} crore, says {site}.", when, [
            claim(f"is Rs {amount} crore", "debt and cash", 0, f"Rs {amount} crore", measure="debt")], site)
    assert len(desk.claims()) == 2 and desk.db.query("SELECT * FROM claim_check") == []


def test_checking_twice_changes_nothing(desk, lists):
    says(desk, "12%", OCTOBER)
    says(desk, "15%", OCTOBER + DAY, "exchange.example")
    before = desk.db.query("SELECT * FROM claim_check")
    assert before and check_claims(desk.db, lists, ist(2026, 12, 1)) == 0
    assert desk.db.query("SELECT * FROM claim_check") == before


def test_a_bad_record_makes_a_source_worthless(desk, lists, config):
    """TXT-9 and equation (r = r0 / (2q - 1)^2): right half the time means infinite noise."""
    from sutra.text.sources import Record
    assert Record(0, 16, (18, 20)).reliability == 0.5
    assert Record(0, 0, (5, 10)).reliability == 0.5


def test_the_daily_table(desk, lists, config):
    says(desk, "12%", OCTOBER)
    says(desk, "15%", OCTOBER + DAY, "exchange.example")
    rows = {r["source_key"]: r for r in desk.db.query("SELECT * FROM source_profile WHERE as_of = :d",
                                                      d=(OCTOBER + DAY).date())}
    assert set(rows) == {"outlet:daily.example says", "outlet:exchange.example says"}
    assert (rows["outlet:daily.example says"]["claims_right"], rows["outlet:daily.example says"]["claims_total"]) == (0, 1)
    assert store_profiles(desk.db, lists, config, desk.version, OCTOBER + DAY) == 2       # again: replaced, not doubled


def test_who_was_first_with_a_story(desk):
    text = ("(ENA) Example Motors has repaid loans of Rs 500 crore ahead of time, its finance chief told reporters on "
            "Tuesday. The rest will be repaid over the next two years, and no new loans are planned before then.")
    desk.tell(text, OCTOBER, [claim("has repaid loans of Rs 500 crore", "debt and cash", 1)], "herald.example")
    desk.tell(text, OCTOBER + timedelta(hours=2), [], "daily.example")
    from sutra.text.sources import first_shares
    assert first_shares(desk.db, desk.version, OCTOBER + DAY) == {"herald.example": 1.0, "daily.example": 0.0}


@pytest.mark.parametrize("words, marked", [("This is a Brand Post.", True), ("", False)])
def test_interest_is_marked(desk, words, marked):
    desk.tell(f"Demand for Example Motors is strong. {words}", OCTOBER,
              [claim("Demand for Example Motors is strong", "sales", 1)])
    assert ("interest" in desk.claims(company_id=MOTORS)[0]["marks"]) == marked
