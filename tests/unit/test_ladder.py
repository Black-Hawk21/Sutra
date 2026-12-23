"""The ladder of baselines, on an INVENTED market in which the truth is known."""
import numpy as np
import pytest
from desk import MOTORS

from sutra.text import baselines
from sutra.text.baselines import Embedding, finbert, word_list
from sutra.text.ladder import _folds, _quiet, base_by_kind, run_ladder, show_ladder
from sutra.text.pretend import KINDS, pretend_rows


@pytest.fixture(scope="module")
def world():
    return pretend_rows()


@pytest.fixture(scope="module")
def report(world):
    from conftest import CLAIMS, CONFIG

    from sutra.config import load_config
    from sutra.text.lists import Lists
    return run_ladder(world, 1, Lists(CLAIMS), load_config(CONFIG))


def rung(report, name):
    return next(r for r in report.rungs if r.name == name)


def test_TXT_10_base_rates_come_first_in_every_report(report, lists, config):
    assert report.rungs[0].name == "event type base rates" and report.rungs[0].ran
    empty = run_ladder([], 5, lists, config)
    assert empty.rungs[0].name == "event type base rates" and "has 0" in empty.rungs[0].why_not


def test_the_ladder_has_the_papers_steps_in_order(report, capsys):
    assert [r.name for r in report.rungs] == [
        "event type base rates", "word list", "FinBERT", "one AI sentiment score", "article embeddings (word counts)",
        "claims", "+ expectations", "+ source records"]
    show_ladder(report)
    out = capsys.readouterr().out
    assert "FinBERT                           not run: 0 of 3500" in out and "claims: yes" in out


def test_expectations_and_records_each_help_when_they_should(report):
    assert rung(report, "event type base rates").rank > 0.3          # the direction of the news is in it
    claims, expected, records = (rung(report, n) for n in ("claims", "+ expectations", "+ source records"))
    assert claims.rank < expected.rank < records.rank
    assert (expected.better, records.better) == ("yes", "yes")
    assert records.slope == pytest.approx(1, abs=0.2) and records.p_value < 0.001


def test_the_report_shows_what_rests_on_expectations_beside_the_result(world, lists, config, capsys):
    from copy import copy
    from dataclasses import replace
    rng, rows = np.random.default_rng(0), [copy(r) for r in world]
    for row in rows[::4]:                            # on these days the method finds nothing
        row.beside = True
        row.outcomes = {1: replace(row.outcomes[1], after=float(rng.normal(0, 0.02)))}
    got = run_ladder(rows, 1, lists, config)
    assert 0.2 < got.beside / got.tested < 0.3
    assert got.without > got.rungs[-1].rank + 0.05
    show_ladder(got)
    assert "beside the result (rule TXT-5). Without them the last step ranks +0.4" in capsys.readouterr().out


def test_nothing_is_found_where_there_is_nothing(world, lists, config):
    """The same rows with returns that have nothing to do with the texts."""
    rng = np.random.default_rng(0)
    from copy import copy
    from dataclasses import replace
    rows = []
    for row in world:
        row = copy(row)
        row.outcomes = {1: replace(row.outcomes[1], after=float(rng.normal(0, 0.02)))}
        rows.append(row)
    got = run_ladder(rows, 1, lists, config)
    assert all(abs(r.rank) < 0.06 for r in got.rungs if r.ran)
    assert "yes" not in {r.better for r in got.rungs}


def test_training_never_touches_the_test_period_or_the_gap():
    entry = np.repeat(np.arange(400), 3)
    limits = dict(min_train=200, min_test=60, test_days=100)
    folds = list(_folds(entry, limits, 20))
    assert len(folds) == 3
    for train, test in folds:
        assert entry[test].min() - entry[train].max() >= 20
    seen = np.concatenate([t for _, t in folds])
    assert len(seen) == len(set(seen))
    assert [len(train) for train, _ in folds] == sorted(len(train) for train, _ in folds)     # it only grows


def test_a_long_horizon_widens_the_gap(world, lists, config):
    """A 60-day return of a training case would reach into the test period."""
    import sutra.text.ladder as ladder
    seen, real = [], ladder._folds
    ladder._folds = lambda entry, limits, gap: seen.append(gap) or real(entry, limits, gap)
    try:
        for row in world[:10]:
            row.outcomes[60] = row.outcomes[20]
        run_ladder(world, 60, lists, config)
        run_ladder(world, 1, lists, config)
    finally:
        ladder._folds = real
        for row in world[:10]:
            del row.outcomes[60]
    assert seen == [60, 20]


def test_later_returns_do_not_change_an_earlier_forecast(world, lists, config):
    """The past is fitted only on the past: spoiling the last period leaves the rest."""
    from copy import copy
    from dataclasses import replace
    limits = lists.body["ladder"]
    entry = np.array([r.entry for r in world])
    first = list(_folds(entry, limits, 20))[0][1]
    keep = []
    import sutra.text.ladder as ladder
    real = ladder._judge

    def spy(name, guess, *rest):
        keep.append((name, guess[:len(first)].copy()))
        return real(name, guess, *rest)
    ladder._judge = spy
    try:
        run_ladder(world, 1, lists, config)
        spoiled = []
        for row in world:
            row = copy(row)
            if row.entry > entry[first].max():
                row.outcomes = {1: replace(row.outcomes[1], after=9.9)}
                row.text = "loss " * 30
            spoiled.append(row)
        run_ladder(spoiled, 1, lists, config)
    finally:
        ladder._judge = real
    half = len(keep) // 2
    assert half == 6
    for (name, a), (_, b) in zip(keep[:half], keep[half:]):
        assert np.allclose(a, b), name


def test_base_rates_are_signed_by_the_news_and_shrunk(world):
    after = np.array([r.outcomes[1].after for r in world])
    rates, _ = base_by_kind(world, after, range(len(world)), 100)
    assert set(rates) == set(KINDS) and rates["corporate.capital"] > rates["corporate.results"] > rates["corporate.product"]
    few, overall = base_by_kind(world, after, range(6), 100)
    assert all(abs(v - overall) < 0.05 * 0.02 for v in few.values())


def test_placebo_what_follows_neutral_news_is_taken_off():
    after, way = np.concatenate([np.full(60, 0.01), np.full(60, 0.03)]), np.repeat([0, 1], 60)
    size = np.tile([1.0, 5.0, 9.0], 40)
    train = np.arange(120)
    assert np.allclose(_quiet(after, way, size, train), 0.01)
    after[(way == 0) & (size == 9.0)] = 0.05
    quiet = _quiet(after, way, size, train)
    assert np.allclose(quiet[size == 9.0], 0.05) and np.allclose(quiet[size == 1.0], 0.01)     # by size
    assert np.allclose(_quiet(after, np.ones(120), size, train), 0)                            # nothing neutral


# ---------- the simple scores ----------
@pytest.mark.parametrize("text, sign", [("Profit rose to a record", 1), ("A loss, and sales fell", -1),
                                        ("The company met", 0), ("मुनाफा बढ़ा", 1), ("Profit fell", 0)])
def test_the_word_list(text, sign):
    assert np.sign(word_list(text)) == sign


def test_the_embedding_learns_from_training_texts_only():
    train = ["steel is dear", "steel is cheap", "cars are cheap", "cars are dear"] * 3
    points = Embedding(train, size=2)
    assert points(["steel", "cars", "unknown words"]).shape == (3, 2)
    assert "unknown" not in points.place
    assert not np.allclose(points(["steel"]), points(["cars"]))


def test_finbert_is_optional_and_gives_good_minus_bad():
    def pipeline(task, model, top_k, truncation):
        assert (task, model, top_k, truncation) == ("text-classification", "ProsusAI/finbert", None, True)
        return lambda texts: [[{"label": "positive", "score": 0.7}, {"label": "negative", "score": 0.1},
                               {"label": "neutral", "score": 0.2}]]
    assert finbert(load=pipeline)("text") == pytest.approx(0.6)


def test_ai_scores_are_asked_once_and_used_only_in_the_ladder(desk):
    import json

    from conftest import ist
    from scripted import claim

    from sutra.clean.entities import Names
    from sutra.llm import Client, Completion
    from sutra.text.observations import observations
    when = ist(2026, 10, 28)
    desk.tell("Demand for Example Motors is strong.", when, [claim("Demand for Example Motors is strong", "sales", 1)])
    asked = []

    class Judge:
        model, thinking_room = "judge", 0

        def complete(self, instructions, data, **more):
            asked.append(data)
            return Completion(json.dumps({"scores": [{"company": MOTORS, "score": 0.8}]}), 10, 5)
    client, judge = Client(desk.db, desk.config, now=lambda: when), Judge()
    names = Names(desk.db, when)
    add = lambda: baselines.score_texts(
        desk.db, desk.version, when, baselines.scorer_name(judge),
        lambda doc, companies: baselines.ai_score(client, judge, companies, doc["text"], doc["doc_id"]), 10, {}, names)
    assert add() == (1, 0) and add() == (0, 0) and len(asked) == 1
    row, = observations(desk.db, desk.lists, desk.config, desk.version, when)
    assert row.scores["ai"] == 0.8
    assert desk.db.query("SELECT COUNT(*) AS n FROM belief WHERE cause_claim IS NOT NULL") == [{"n": 1}]
