"""Rules ARC-1 and TXT-9 for phase 4: nothing that comes later may change what an
earlier day looked like."""
from datetime import timedelta

import pytest
from conftest import ist
from desk import MOTORS
from scripted import claim

from sutra.text.observations import observations
from sutra.text.show import claims_of
from sutra.text.signal import text_signals
from sutra.text.sources import first_shares, record

JULY, OCTOBER, EARLY, LATE = ist(2026, 7, 30), ist(2026, 10, 28), ist(2026, 10, 28, 23), ist(2026, 12, 20)


def grew(desk, words, when, period, site):
    desk.tell(f"By {site}: revenue of Example Motors grew {words} from a year earlier in {period}, we count.", when,
              [claim(f"grew {words} from a year earlier", "sales", 1, words, "change", "up", measure="revenue",
                     period=period)], site)


@pytest.fixture
def twice(desk):
    """(what each view shows as of EARLY, before and after more texts came in)."""
    def look():
        ledger, read = desk.ledger(), lambda table: desk.db.query(f"SELECT * FROM {table}")
        rows = observations(desk.db, desk.lists, desk.config, desk.version, EARLY)
        return dict(
            claims=[(c["claim_id"], c["effect"], c["mean"]) for c in claims_of(desk.db, EARLY)],
            beliefs=[ledger.current(MOTORS, "revenue, growth", p, EARLY) for p in ("FY2027-Q1", "FY2027-Q2", "FY2027-Q3")],
            records=[record(desk.db, desk.lists, desk.config, f"outlet:{s}.example", "news", "fact", EARLY)
                     for s in ("daily", "herald", "exchange")],
            rows=[(r.claims, r.surprises, r.revisions, r.scores, r.kind) for r in rows],
            signals=text_signals(desk.db, desk.lists, desk.config, desk.version, EARLY),
            first=first_shares(desk.db, desk.version, EARLY),
            tables=len(read("belief")))
    grew(desk, "10%", JULY, "the quarter ended 30 June 2026", "exchange.example")
    grew(desk, "13%", OCTOBER, "the September quarter", "daily.example")
    story = ("(ENA) A new showroom opens in Example Nagar next week, and the mayor of the town will cut the ribbon in "
             "front of schoolchildren, a band and the oldest customer of all, who is ninety years old and still drives.")
    desk.tell(story, OCTOBER, site="herald.example")
    desk.tell(story, OCTOBER + timedelta(hours=1), site="daily.example")
    before = look()
    grew(desk, "15%", OCTOBER + timedelta(days=3), "the September quarter", "exchange.example")
    desk.tell(story, LATE - timedelta(days=35), site="exchange.example")
    grew(desk, "19%", LATE, "the September quarter", "herald.example")
    grew(desk, "21%", LATE, "the quarter ended 30 June 2026", "herald.example")
    return before, look()


@pytest.mark.parametrize("view", ["claims", "beliefs", "records", "rows", "signals", "first"])
def test_ARC_1_later_texts_do_not_change_an_earlier_day(twice, view):
    before, after = twice
    assert before[view] == after[view] and before[view]


def test_and_the_later_texts_did_something(twice, desk):
    before, after = twice
    assert after["tables"] > before["tables"]
    assert record(desk.db, desk.lists, desk.config, "outlet:daily.example", "news", "fact", LATE).checked == 1


def test_G10_a_text_from_tomorrow_changes_nothing_today(desk):
    grew(desk, "10%", JULY, "the quarter ended 30 June 2026", "exchange.example")
    desk.file("By herald: revenue of Example Motors grew 40% from a year earlier in the September quarter.", LATE, [])
    result = desk.read(OCTOBER)                       # the text is in the store, but not yet known
    assert (result.read, result.waiting) == (0, 0) and len(desk.asked) == 1


def test_the_ledger_only_grows(desk):
    grew(desk, "10%", JULY, "the quarter ended 30 June 2026", "exchange.example")
    was = desk.db.query("SELECT * FROM belief")
    grew(desk, "15%", OCTOBER, "the September quarter", "daily.example")
    now = desk.db.query("SELECT * FROM belief")
    assert all(row in now for row in was) and len(now) > len(was)
