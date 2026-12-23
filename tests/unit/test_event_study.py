"""Abnormal returns, the company-day rows and the daily text output, on INVENTED prices."""
from datetime import date, timedelta

import numpy as np
import pytest
from conftest import ist
from desk import MOTORS, PARTS
from scripted import claim

from sutra import clock
from sutra.text.observations import observations
from sutra.text.signal import fit, text_signals
from sutra.validate.event_study import Market

START, DAYS = date(2025, 11, 3), 260
PEERS = [f"company:peer-{i}" for i in range(6)]


def weekdays(start, count):
    day, found = start, []
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day)
        day += timedelta(days=1)
    return found


CALENDAR = weekdays(START, DAYS)
EVENT = CALENDAR[225]


@pytest.fixture
def priced(desk):
    """Motors follows its peers exactly, except around EVENT: +2% before the text,
    +3% on its day, +1% overnight, and +4% in the first session we could trade."""
    db, rng = desk.db, np.random.default_rng(3)
    crowd = rng.normal(0, 0.01, (DAYS, len(PEERS)))
    for i, peer in enumerate(PEERS):
        db.insert("entity", entity_id=peer, kind="company", canonical=peer)
        db.insert("security", security_id=f"INEPEER{i}", issuer_id=peer, symbol=f"PEER{i}", exchange="NSE",
                  listed_from=date(2010, 1, 1), shortable=False)
    have = {r["issuer_id"]: r["security_id"] for r in db.query("SELECT issuer_id, security_id FROM security")}

    def price(company, returns, overnight, size):
        close, isin = 100.0, have[company]
        for n, day in enumerate(CALENDAR):
            opened = close * (1 + overnight[n])
            close *= 1 + returns[n]
            moment = clock.cutoff(day, desk.config)
            db.insert("price_day", security_id=isin, day=day, series="EQ", open=opened, high=max(opened, close),
                      low=min(opened, close), close=close, volume=1000, value_inr=size, available_at=moment)
    flat = np.zeros(DAYS)
    with db.transaction():
        for i, peer in enumerate(PEERS):
            price(peer, crowd[:, i], flat, 1e8)
        motors, night = crowd[:, :3].mean(axis=1), flat.copy()
        motors[224] += 0.02
        motors[225] += 0.03
        night[226], motors[226] = 0.01, (1 + motors[226]) * 1.01 * 1.04 - 1
        price(MOTORS, motors, night, 5e8)
        price(PARTS, crowd[:, 3:].mean(axis=1), flat, 2e7)
    return desk


def at(hour, minute=0, day=EVENT):
    return ist(day.year, day.month, day.day, hour, minute)


def last(day=CALENDAR[-1]):
    return ist(day.year, day.month, day.day, 23)


def test_the_first_price_we_could_trade_at(priced):
    market = Market(priced.db, priced.config, last())
    assert market.days[market.entry(at(9))] == CALENDAR[226]              # the texts of a day are frozen at 15:45
    assert market.days[market.entry(at(15, 45))] == CALENDAR[226]
    assert market.days[market.entry(at(15, 46))] == CALENDAR[227]
    friday = next(d for d in CALENDAR[100:] if d.weekday() == 4)
    monday = friday + timedelta(days=3)
    assert market.days[market.entry(at(12, day=friday + timedelta(days=1)))] == monday       # Saturday noon
    assert market.days[market.entry(at(20, day=friday + timedelta(days=2)))] == monday + timedelta(days=1)


def test_three_windows_and_only_the_last_could_be_earned(priced):
    got = Market(priced.db, priced.config, last()).outcome(MOTORS, at(11), 1)
    assert got.entry == CALENDAR[226]
    assert got.before == pytest.approx(0.02, abs=0.004)
    assert got.on_the_day == pytest.approx(0.04, abs=0.004)               # +3% that day and +1% overnight
    assert got.after == pytest.approx(0.04, abs=0.004)
    assert got.market_check == pytest.approx(got.after, abs=0.02)


def test_a_text_after_the_close_has_its_day_before_it(priced):
    got = Market(priced.db, priced.config, last()).outcome(MOTORS, at(15, 40), 1)
    assert got.before == pytest.approx(0.05, abs=0.006) and got.on_the_day == pytest.approx(0.01, abs=0.004)


def test_a_split_is_not_a_return(priced):
    isin = priced.db.query("SELECT security_id FROM security WHERE issuer_id = :c", c=MOTORS)[0]["security_id"]
    before = Market(priced.db, priced.config, last()).outcome(MOTORS, at(11), 5)
    # The same prices printed after a split into ten, from the last day on.
    priced.db.query("UPDATE price_day SET open = open / 10, high = high / 10, low = low / 10, close = close / 10 "
                    "WHERE security_id = :s AND day >= :d", s=isin, d=CALENDAR[228]) if not priced.db.postgres else None
    if priced.db.postgres:
        pytest.skip("prices cannot be changed there")
    priced.db.insert("corporate_action", security_id=isin, ex_date=CALENDAR[228], purpose="split", kind="split",
                     share_factor=0.1, cash_inr=0.0, available_at=at(9))
    after = Market(priced.db, priced.config, last()).outcome(MOTORS, at(11), 5)
    assert after.after == pytest.approx(before.after)


def test_what_is_missing_gives_no_number(priced):
    market = Market(priced.db, priced.config, last())
    assert market.outcome("company:unknown", at(11), 1) is None
    assert market.outcome(MOTORS, at(11, day=CALENDAR[150]), 1) is None        # too little past
    assert market.outcome(MOTORS, at(11, day=CALENDAR[-2]), 5) is None         # not over yet
    assert market.outcome(MOTORS, at(11), 1, leave_out=PEERS + [PARTS]) is None


def test_ARC_1_the_market_of_an_earlier_day_knows_nothing_later(priced):
    early = Market(priced.db, priced.config, at(16))
    assert early.days[-1] == EVENT and early.outcome(MOTORS, at(11), 1) is None
    whole = Market(priced.db, priced.config, last())
    n = len(early.days)
    assert np.allclose(early.daily, whole.daily[:n], equal_nan=True)


def test_peers_named_in_the_same_text_are_left_out(priced):
    text = "Example Motors and Example Parts both see strong demand."
    priced.tell(text, at(11), [claim("both see strong demand", "sales", 1),
                               claim("both see strong demand", "sales", 1, company=PARTS)])
    asked = []

    class Spy(Market):
        def outcome(self, company, when, horizon, leave_out=()):
            asked.append((company, set(leave_out)))
            return super().outcome(company, when, horizon, leave_out)
    rows = observations(priced.db, priced.lists, priced.config, priced.version, last(), Spy(priced.db, priced.config, last()))
    assert (MOTORS, {PARTS}) in asked and (PARTS, {MOTORS}) in asked
    assert [r.outcomes[1].entry for r in rows] == [CALENDAR[226]] * 2 and rows[0].size == 5e8


def results(desk, words, when, period):
    desk.tell(f"Example Motors: revenue grew {words} from a year earlier in {period}.", when,
              [claim(f"revenue grew {words} from a year earlier", "sales", 1, words, "change", "up", measure="revenue",
                     period=period)], "exchange.example")


def test_a_row_holds_each_method_apart(desk):
    results(desk, "10%", ist(2026, 7, 30), "the quarter ended 30 June 2026")
    results(desk, "8%", ist(2026, 10, 28), "the September quarter")
    first, second = observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))
    assert first.claims == {"sales": 0.5} and first.surprises == {} and first.revisions == {}
    assert second.claims == {"sales": 0.5} and second.scores["word list"] > 0        # both sound good
    assert second.surprises["sales"] == pytest.approx(-2 / 5)                        # and it is below what was expected
    assert -2 / 5 < second.revisions["sales"] < 0
    assert (second.direction, second.new) == (1, 1)


def test_jokes_and_old_expectations_are_not_the_news(desk):
    text = "Demand for Example Motors is strong. Analysts had feared a collapse. To the moon, haha!"
    desk.tell(text, ist(2026, 10, 28), [
        claim("Demand for Example Motors is strong", "sales", 1),
        claim("Analysts had feared a collapse", "sales", -2, modality="forecast", speaker=("Analysts", None), before=True),
        claim("To the moon, haha", "sales", -2, modality="joke", basis="none")])
    row, = observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))
    assert len(desk.claims()) == 3 and row.claims == {"sales": 0.5} and row.direction == 1


def test_a_row_shows_when_it_relies_on_an_expectation_beside_the_result(desk):
    ask = dict(aspect="sales", kind="change", moved="up", measure="revenue", period="the September quarter")
    desk.tell("Example Motors: revenue rose 9% in the September quarter. Analysts had expected 12%.", ist(2026, 10, 28), [
        claim("revenue rose 9%", level=1, number="9%", **ask),
        claim("Analysts had expected 12%", level=0, number="12%", modality="forecast", speaker=("Analysts", None),
              before=True, **ask)], "exchange.example")
    row, = observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))
    assert row.beside and row.claims == {"sales": 0.5}                 # it sounds good
    assert row.surprises["sales"] == pytest.approx(-3 / 5) and row.revisions["sales"] < -0.4     # and it is a miss
    results(desk, "15%", ist(2026, 11, 20), "Q2 FY26")
    assert [r.beside for r in observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))] == [True, False]


def test_what_analysts_expect_is_not_news_itself(desk):
    results(desk, "10%", ist(2026, 7, 30), "the quarter ended 30 June 2026")
    desk.tell("Analysts expect revenue of Example Motors to rise 14% in the September quarter.", ist(2026, 10, 10), [
        claim("expect revenue of Example Motors to rise 14%", "sales", 1, "14%", "change", "up", measure="revenue",
              period="the September quarter", modality="forecast", speaker=("Analysts", None))])
    preview = observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))[-1]
    assert (preview.claims, preview.surprises, preview.revisions, preview.direction, preview.new) == ({}, {}, {}, 0, 0)
    assert text_signals(desk.db, desk.lists, desk.config, desk.version, ist(2026, 10, 10))[MOTORS].reasons == ["NOT_NEW"]


def test_debt_that_falls_is_good(desk):
    for amount, when in (("900", ist(2026, 7, 30)), ("500", ist(2026, 10, 28))):
        desk.tell(f"The debt of Example Motors is Rs {amount} crore.", when,
                  [claim(f"is Rs {amount} crore", "debt and cash", 0, f"Rs {amount} crore", measure="debt")],
                  "exchange.example")
    row = observations(desk.db, desk.lists, desk.config, desk.version, ist(2026, 12, 1))[-1]
    assert row.revisions["debt and cash"] > 0 and row.surprises["debt and cash"] == pytest.approx(400 / 90)


# ---------- the daily output ----------
def test_TXT_1_three_changes_and_no_sentiment(desk):
    results(desk, "10%", ist(2026, 7, 30), "the quarter ended 30 June 2026")
    results(desk, "15%", ist(2026, 10, 28), "the September quarter")
    signal = text_signals(desk.db, desk.lists, desk.config, desk.version, ist(2026, 10, 28))[MOTORS]
    fields = set(vars(signal))
    assert {"revisions", "attention", "variances", "split"} <= fields
    assert not {f for f in fields if "sentiment" in f or "tone" in f or "score" in f}
    assert signal.revisions["sales"] > 0 and signal.texts == 1
    assert (signal.signal_class, signal.reasons, signal.mean) == ("FEATURE_ONLY", ["NO_RETURN_MODEL"], None)


def test_a_day_holds_only_its_own_texts(desk):
    results(desk, "10%", ist(2026, 7, 30, 16), "the quarter ended 30 June 2026")      # after the cut-off
    ask = lambda when: text_signals(desk.db, desk.lists, desk.config, desk.version, when)
    assert ask(ist(2026, 7, 30, 23))[MOTORS].kind == "none" and ask(ist(2026, 7, 30, 23))[MOTORS].reasons == ["NOT_NEW"]
    assert ask(ist(2026, 7, 31))[MOTORS].reasons == ["NO_RETURN_MODEL"]              # it belongs to the next day
    assert ask(ist(2026, 8, 1, 15, 45)) == {}


def test_disagreement_counts_origins_not_copies(desk):
    for i, (words, level) in enumerate((("strong", 1), ("weak", -1), ("strong indeed", 1), ("weak indeed", -1))):
        desk.tell(f"Demand for Example Motors is {words}, a reader says in letter {i}.", ist(2026, 10, 28, 9 + i),
                  [claim(f"Demand for Example Motors is {words}", "sales", level, modality="opinion")], "blog.example")
    signal = text_signals(desk.db, desk.lists, desk.config, desk.version, ist(2026, 10, 28))[MOTORS]
    assert signal.split == 1.0 and signal.revisions == {}


def test_the_expected_return_of_equation_11(priced):
    """With enough finished cases: base rate and belief change, less what is priced in."""
    results(priced, "10%", ist(2026, 7, 30), "the quarter ended 30 June 2026")
    day = CALENDAR[258]                                        # 29 October 2026
    results(priced, "15%", at(11, day=day), "the September quarter")
    market = Market(priced.db, priced.config, at(16, day=day))
    from sutra.text.pretend import pretend_rows
    past = pretend_rows(days=200)
    model = fit(past, 5, priced.lists, priced.config)
    assert model.cases == 1000 and model.sensitivity[0] > 0.002
    guess = [model.rates[r.kind] * r.direction + model.sensitivity[0] * r.revisions["sales"] for r in past]
    slope = np.polyfit(guess, [r.outcomes[5].after for r in past], 1)[0]
    assert slope == pytest.approx(1, abs=0.2)                  # the sizes are right, nothing is counted twice
    assert fit(past[:100], 5, priced.lists, priced.config) is None
    import sutra.text.signal as engine
    got = {}
    for moved in (0.0, 0.002, 1.0):
        real, engine.fit = engine.fit, lambda *a: model
        market.moved_so_far = lambda *a, moved=moved: moved
        try:
            got[moved] = text_signals(priced.db, priced.lists, priced.config, priced.version, at(15, 45, day),
                                      market)[MOTORS]
        finally:
            engine.fit = real
    s = got[0.0]
    full = model.overall + model.sensitivity[0] * s.revisions["sales"]
    assert s.base_rate == model.overall and s.mean == pytest.approx(full)
    assert got[0.002].mean == pytest.approx(full - 0.002) and got[1.0].mean == 0          # priced in
    assert s.signal_class == "FEATURE_ONLY" and s.reasons in (["NO_MANIPULATION_GUARD_YET"], ["BELOW_COST"])


def test_no_price_no_number(priced):
    results(priced, "10%", ist(2026, 7, 30), "the quarter ended 30 June 2026")
    market = Market(priced.db, priced.config, last())
    assert market.moved_so_far("company:unknown", at(11)) is None
    assert market.moved_so_far(MOTORS, at(11)) == pytest.approx(0.05, abs=0.03)
