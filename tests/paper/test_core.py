"""Unit tests for sutra_core.py. Run with: pytest test_core.py"""
import numpy as np
import pytest
from sutra_core import *

fixed = lambda x: Tri(x, x, x)


def test_chain_probability():
    assert chain_probability([.9, .8, .5]) == pytest.approx(.36)
    with pytest.raises(ValueError):
        chain_probability([1.2])


def test_chains_sharing_an_edge_do_not_add_up():
    assert combine_chains([(.5, {1, 2}), (.4, {2, 3})]) == pytest.approx(.5)
    assert combine_chains([(.5, {1}), (.4, {2})]) == pytest.approx(.7)
    assert combine_chains([(.5, {1}), (.4, {2}), (.3, {1, 2})]) == pytest.approx(.5)
    assert combine_chains([]) == 0


def test_evidence_rule_and_hop_probability():
    assert not evidence_ok({"social": 9, "news": 1})
    assert evidence_ok({"news": 2}) and evidence_ok({"measured": 1})
    assert hop_probability("imagined", {}, .5) == pytest.approx(.05)
    assert hop_probability("extracted", {"official": 1, "news": 3}, 1) == .97
    assert (hop_probability("imagined", {"news": 2, "contradicting": 1}, .5)
            < hop_probability("imagined", {"news": 2}, .5))


def test_materiality_by_hand():
    e, v = materiality(fixed(1000), fixed(10.), fixed(.2), fixed(.5), .89, .25,
                       10000., fixed(20), fixed(0), fixed(2), .12, n=10)
    assert np.allclose(e, 1000 * 10 * .2 * .5 * .89 * .75 / 10000)
    assert np.allclose(v, e / 20 / 1.12 ** 2)


def test_permanent_effect_is_worth_its_full_multiple():
    args = (fixed(1000), fixed(10.), fixed(.2), fixed(.5), 1, .25, 10000., fixed(20))
    e, v = materiality(*args, fixed(1), fixed(0), .12, n=5)
    assert np.allclose(e, v)


def test_priced_share():
    assert priced_share(.01, .02, 0) == .5
    assert priced_share(-.01, -.02, 0) == .5      # negative views work too
    assert priced_share(-.01, .02, 0) == 0        # moved the other way
    assert priced_share(.05, .02, 0) == 1
    assert awareness(3) == pytest.approx(.8775, abs=1e-3)


def test_expected_return_matches_simulation():
    rng = np.random.default_rng(0)
    m = rng.normal(.02, .005, 400_000)
    mean, var = expected_return(.6, .4, m, .25)
    x = .6 * .75 * (rng.random(400_000) < .4) * m
    assert abs(mean - x.mean()) < 3e-5 and abs(var / x.var() - 1) < .01


def test_decay():
    assert remaining_return(1, 0, 10, 10) == pytest.approx(.5)
    assert sum(remaining_return(1, d, 1, 10) for d in range(500)) == pytest.approx(1)


def test_router():
    ok = dict(mean=.02, value_p95=.05, kappa=.1, hops_supported=True,
              tradable=True, sign_agreement=1, round_trip_cost=.004)
    r = lambda **k: route(**{**ok, **k})
    tiny = dict(mean=1e-5, value_p95=1e-4)
    assert r() == ("FUNDAMENTAL", [])
    assert r(mean=.001) == ("FEATURE_ONLY", ["BELOW_COST"])
    assert r(hops_supported=False)[0] == "WATCH"
    assert r(sign_agreement=.5)[0] == "RISK_ALERT"
    assert r(kappa=.9) == ("REJECT", ["ALREADY_PUBLIC"])
    assert r(tradable=False)[0] == "REJECT"
    assert r(**tiny, attention_rising=True)[0] == "REJECT"   # off by default
    assert r(**tiny, attention_rising=True,
             attention_class_passed=True)[0] == "ATTENTION"


def test_synthetic_control_recovers_weights_and_effect():
    rng = np.random.default_rng(1)
    donors = rng.normal(0, .015, (300, 6))
    w = np.array([.5, .3, .2, 0, 0, 0])
    y = donors @ w + rng.normal(0, .001, 300)
    y[250:255] += .01
    car, est = abnormal_return(y, donors, 250, 5)
    assert abs(car - .05) < .008 and np.abs(est - w).max() < .03


def test_slope_test_on_known_slope():
    rng = np.random.default_rng(3)
    x = rng.normal(0, .005, 4000)
    b, se, _, _ = slope_test(x, x + rng.normal(0, .04, 4000), np.arange(4000))
    assert abs(b - 1) < 4 * se


def test_black_litterman_limits():
    cov, view = np.array([[.04, .01], [.01, .09]]), np.array([[1., 0]])
    f = lambda omega: black_litterman(np.zeros(2), cov, view, np.array([.05]),
                                      np.array([omega]))
    assert f(1e-10)[0] == pytest.approx(.05, abs=1e-6)       # certain view
    assert np.abs(f(1e6)).max() < 1e-6                       # empty view
