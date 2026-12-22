"""The numbers printed in the paper, recomputed with the corrected code."""
import runpy

import numpy as np
import pytest
from golden_example import A1, A2, G6, A1_effect, A2_effect, B, B_effect, G6_effect, ceiling
from golden_text import (
    beliefs,
    kappa,
    raw,
    sens,
    t1,
    t1_mean,
    t1_var,
    t2,
    t2_attention,
    t2_coord,
    t2_voices,
)

from sutra.core.sutra_core import awareness, chain_probability, remaining_return, signals_needed


@pytest.mark.parametrize("script", ["golden_example", "golden_text"])
def test_the_papers_own_checks_pass(script):
    runpy.run_module(script, run_name="__main__")


def test_table_3_chain_probabilities():
    printed = {.6: (.60, .36, .22, .13), .7: (.70, .49, .34, .24),
               .8: (.80, .64, .51, .41), .9: (.90, .81, .73, .66)}
    for p, row in printed.items():
        assert [round(chain_probability([p] * n), 2) for n in (1, 2, 3, 4)] == list(row)


def test_table_17_vehicle_counts():
    new_seats = 273 + 2065
    for owners, rate, implied in ((132, 24.5, 574), (71, 13.2, 309), (65, 12.1, 282)):
        assert round(100 * owners / 538, 1) == rate
        assert round(new_seats * owners / 538) == implied


def test_table_19_and_G1_reject_the_fortuner_story():
    def summary(effect):
        return [round(float(x), n) for x, n in (
            (np.median(effect[0]) * 100, 3), (np.median(effect[1]) * 1e4, 2),
            (np.percentile(effect[1], 95) * 1e4, 2))]
    assert summary(A1_effect) == [.091, 1.16, 1.86]
    assert summary(A2_effect) == [.003, .04, .09]
    assert summary(B_effect) == [.052, .48, 1.27]
    assert ceiling[0].mean() * 100 == pytest.approx(.77, abs=.005)
    assert ceiling[1].mean() * 1e4 == pytest.approx(18.5, abs=.05)
    assert [round(x["pi"], 2) for x in (A1, A2, B)] == [.01, .01, .21]
    assert all(round(x["kappa"], 2) == .94 and abs(x["mean"]) * 1e4 < .01 for x in (A1, A2, B))
    everything = ["ALREADY_PUBLIC", "BELOW_COST", "IMMATERIAL", "NO_EVIDENCE"]
    assert (A1["cls"], A1["why"]) == (A2["cls"], A2["why"]) == ("REJECT", everything)
    assert (B["cls"], B["why"]) == ("REJECT", everything[:3])


def test_G6_the_accepted_chain():
    assert (G6["cls"], G6["why"]) == ("FUNDAMENTAL", [])
    assert np.median(G6_effect[0]) * 100 == pytest.approx(28.1, abs=.05)
    assert np.percentile(G6_effect[1], [5, 50, 95]) * 1e4 == pytest.approx(
        [665.6, 1122.1, 1814.8], abs=.05)
    assert round(G6["pi"], 2) == .79
    assert G6["mean"] * 1e4 == pytest.approx(459.6, abs=.05)
    assert G6["sd"] * 1e4 == pytest.approx(414.0, abs=.05)
    assert remaining_return(G6["mean"], 0, 20, 15) * 1e4 == pytest.approx(277, abs=.5)


def test_table_20_good_words_bad_news():
    assert [round(b["revision"], 2) for b in beliefs.values()] == [-2.82, .19, 2.00]
    effects = [s * b["revision"] * 1e4 for s, b in zip(sens, beliefs.values())]
    assert effects == pytest.approx([-169, 29, 20], abs=.6)
    assert raw * 1e4 == pytest.approx(-120, abs=.5) and round(kappa, 2) == .17
    assert t1_mean * 1e4 == pytest.approx(-118.6, abs=.05)
    assert t1_var ** .5 * 1e4 == pytest.approx(402, abs=.5)
    assert t1 == ("FUNDAMENTAL", [])


def test_G13_organised_posts():
    assert (round(t2_attention, 1), round(t2_voices), round(t2_coord, 2)) == (12.7, 25, .98)
    assert t2 == ("REJECT", ["MANIPULATION_RISK"])


def test_table_23_sample_sizes():
    printed = {.0025: (508, 2015, 4527), .005: (132, 508, 1136), .01: (37, 132, 289)}
    for spread, row in printed.items():
        assert tuple(signals_needed(spread, noise) for noise in (.02, .04, .06)) == row


def test_three_mentions_give_088():
    assert round(awareness(3), 2) == .88
