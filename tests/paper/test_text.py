"""Unit tests for text_core.py. Run with: pytest test_text.py"""
import numpy as np
import pytest
from text_core import *


def test_reliability_and_noise():
    assert reliability(0, 0) == .5 and source_noise(1, .5) == np.inf
    assert reliability(90, 100) == pytest.approx(95 / 110)
    assert source_noise(1, .9) < source_noise(1, .7)
    assert shrunk_skill(-.02, 50) == pytest.approx(-.01)


def test_same_words_opposite_meaning():
    """'Sales grew 15%' is good news if 10% was expected, bad if 18% was."""
    up = revise(10, 9, [(1, "a", 15, 1)])["revision"]
    down = revise(18, 9, [(1, "a", 15, 1)])["revision"]
    assert up > 0 > down


def test_belief_update_matches_bayes():
    m, v, z = belief_update(0, 4, 2, 4)
    assert (m, v) == (1, 2) and z == pytest.approx(2 / 8 ** .5)
    assert belief_update(3, 4, 99, np.inf) == (3, 4, 0.0)


def test_copies_change_nothing():
    one = revise(0, 1, [(1, "pti", 2, 1)])
    ten = revise(0, 1, [(1 + i / 100, "pti", 2, 1) for i in range(10)])
    two = revise(0, 1, [(1, "pti", 2, 1), (1, "own reporter", 2, 1)])
    assert one["revision"] == ten["revision"] < two["revision"]


def test_base_rates_shrink_small_groups():
    r = np.r_[np.full(1000, .01), np.full(5, .50)]
    rates, overall = base_rates(r, ["big"] * 1000 + ["tiny"] * 5)
    assert overall < rates["tiny"] < .05
    assert rates["big"] == pytest.approx(.01, abs=.001)


def test_crowd_measures():
    assert effective_voices([100]) == 1 and effective_voices([1] * 40) == 40
    assert disagreement([1, 1, -1, -1]) == 1 and disagreement([1, 1, 0]) == 0
    usual = [10, 12, 9, 11, 10, 13, 8]
    assert abs(attention_z(10, usual)) < 1 and attention_z(300, usual) > 5


def test_coordination_separates_two_crowds():
    rng = np.random.default_rng(0)
    organic = [(f"u{i}", rng.uniform(0, 72), f"t{i}", rng.integers(100, 3000))
               for i in range(200)]
    pushed = [(f"b{i % 25}", rng.uniform(0, 6), f"t{i % 4}", rng.integers(1, 60))
              for i in range(200)]
    assert coordination(organic) < .1 and coordination(pushed) > .8


def simulate_hawkes(mu, n, decay, end, rng):
    todo = list(rng.uniform(0, end, rng.poisson(mu * end)))
    out = []
    while todo:
        t = todo.pop()
        out.append(t)
        kids = t + rng.exponential(1 / decay, rng.poisson(n))
        todo += [k for k in kids if k < end]
    return out


@pytest.mark.parametrize("n", [.1, .5, .8])
def test_hawkes_recovers_branching(n):
    rng = np.random.default_rng(5)
    t = simulate_hawkes(2, n, 1.5, 400, rng)
    assert hawkes_fit(t, 400)["branching"] == pytest.approx(n, abs=.12)


def test_text_return_and_routing():
    m, v = text_return([.01], [-2], [1], .002, -1, .5, .02)
    assert m == pytest.approx(.5 * (-.002 - .02)) and v > .02 ** 2
    r = lambda **k: route_text(**{**dict(
        mean=.02, coordination_score=.1, new_origins=2, attention=1, split=.2,
        round_trip_cost=.004), **k})
    assert r() == ("FUNDAMENTAL", [])
    assert r(coordination_score=.8) == ("REJECT", ["MANIPULATION_RISK"])
    assert r(new_origins=0) == ("REJECT", ["NOT_NEW"])
    assert r(new_origins=0, attention=6)[0] == "RISK_ALERT"
    assert r(attention=6, split=.9)[0] == "RISK_ALERT"
    assert r(mean=.001) == ("FEATURE_ONLY", ["BELOW_COST"])


def test_fusion():
    m, v = fuse_same_event(.01, 1e-4, .01, 1e-4)
    assert m == pytest.approx(.01) and 5e-5 < v < 1e-4      # not .02
    m, v = fuse_distinct_events([.01, .01], [1e-4, 1e-4])
    assert m == pytest.approx(.02) and v == pytest.approx(2.4e-4)
