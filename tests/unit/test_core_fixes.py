"""Each fault found in the paper's reference code: first shown on the original,
then shown to be gone. Numbers match docs/PAPER_ISSUES.md."""
import numpy as np
import pytest

from sutra.core import sutra_core as core
from sutra.core import text_core as text

NAN = float("nan")
GOOD = dict(mean=.02, value_p95=.05, kappa=.1, hops_supported=True, tradable=True,
            sign_agreement=1, round_trip_cost=.004)
GOOD_TEXT = dict(mean=.02, coordination_score=.1, new_origins=2, attention=1, split=.2,
                 round_trip_cost=.004)


def fixed(x):
    return core.Tri(x, x, x)


@pytest.mark.parametrize("name", ["mean", "value_p95", "kappa", "sign_agreement",
                                  "round_trip_cost"])
def test_issue_1_missing_number_cannot_pass_the_router(paper, name):
    assert paper.core.route(**{**GOOD, name: NAN}) == ("FUNDAMENTAL", [])       # the fault
    with pytest.raises(ValueError, match=name):
        core.route(**{**GOOD, name: NAN})


@pytest.mark.parametrize("name", ["mean", "coordination_score", "attention", "split"])
def test_issue_1_missing_number_cannot_pass_the_text_router(paper, name):
    assert paper.text.route_text(**{**GOOD_TEXT, name: NAN}) == ("FUNDAMENTAL", [])
    with pytest.raises(ValueError, match=name):
        text.route_text(**{**GOOD_TEXT, name: NAN})


def test_TXT_7_guard_answers_before_a_signal_exists():
    assert text.route_text(**{**GOOD_TEXT, "coordination_score": .9, "mean": None,
                              "split": None}) == ("REJECT", ["MANIPULATION_RISK"])


def test_issue_2_AWR_3_unknown_mentions_are_not_zero(paper):
    assert paper.core.awareness(NAN) == 0                    # "nobody knows about it"
    for unknown in (NAN, None):
        with pytest.raises(ValueError, match="mentions"):
            core.awareness(unknown)


def test_issue_3_CHN_4_losers_pass_the_same_gate_as_winners(paper):
    gain = np.random.default_rng(0).triangular(.002, .006, .020, 200_000)
    results = {}
    for sign in (1, -1):
        mean, _ = core.expected_return(1, .9, sign * gain, 0)
        args = {**GOOD, "mean": mean, "kappa": 0}
        results[sign] = (
            paper.core.route(**{**args, "value_p95": np.percentile(sign * gain, 95)})[0],
            core.route(**{**args, "value_p95": core.value_p95(sign * gain)})[0])
    assert results == {1: ("FUNDAMENTAL", "FUNDAMENTAL"), -1: ("REJECT", "FUNDAMENTAL")}


def test_issue_4_a_fully_priced_chain_is_not_traded(paper):
    from golden_example import G6, G6_effect
    value, pi, surprise = G6_effect[1], G6["pi"], .5
    already_moved = G6["mean"]                 # the price has moved by all we expected
    by_paper = paper.core.priced_share(already_moved, value.mean(), 0)
    left, _ = paper.core.expected_return(surprise, pi, value, by_paper)
    assert by_paper == pytest.approx(.39, abs=.01) and left * 1e4 == pytest.approx(278, abs=1)
    ours = core.chain_priced_share(already_moved, surprise, pi, value, 0)
    assert ours == pytest.approx(1)
    half = core.chain_priced_share(already_moved / 2, surprise, pi, value, 0)
    assert half == pytest.approx(.5)
    # Losers work the same way, and a move the other way prices nothing in.
    assert core.chain_priced_share(-already_moved, surprise, pi, -value, 0) == pytest.approx(1)
    assert core.chain_priced_share(-already_moved, surprise, pi, value, 0) == 0
    # An event that became LESS likely should push the price down.
    assert paper.core.priced_share(-already_moved, value.mean(), 0) == 0
    assert core.chain_priced_share(-already_moved, -surprise, pi, value, 0) == pytest.approx(1)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_issue_5_a_loss_does_not_flip_the_sign(paper):
    args = (fixed(1000), fixed(10.), fixed(.2), fixed(.5), 1, .25)
    rest = (fixed(20), fixed(0), fixed(0), .12)
    assert paper.core.materiality(*args, -10000., *rest, n=5)[1].mean() < 0   # good news, bad sign
    assert np.isinf(paper.core.materiality(*args, 0., *rest, n=5)[1].mean())
    for profit in (-10000., 0., NAN):
        with pytest.raises(ValueError, match="annual_profit"):
            core.materiality(*args, profit, *rest, n=5)
    with pytest.raises(ValueError, match="pe"):
        core.materiality(*args, 10000., core.Tri(-5, 10, 20), *rest[1:], n=5)


def test_issue_6_a_misspelt_tier_is_an_error(paper):
    assert (paper.core.hop_probability("imagined", {"offical": 3}, .5)
            == pytest.approx(.05))                           # evidence silently lost
    with pytest.raises(ValueError, match="offical"):
        core.hop_probability("imagined", {"offical": 3}, .5)


def test_issue_7_an_ignored_source_confirms_nothing(paper):
    claims = [(1, "unknown blog", 50, np.inf)]
    assert paper.text.revise(10, 4, claims)["origins"] == 1  # enough to escape NOT_NEW
    ours = text.revise(10, 4, claims)
    assert (ours["origins"], ours["revision"]) == (0, 0)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_issue_8_a_quiet_day_is_not_a_crash(paper):
    with pytest.raises(ZeroDivisionError):
        paper.text.coordination([])
    assert text.coordination([]) == 0


def test_other_bad_inputs_are_refused():
    with pytest.raises(ValueError):
        core.chain_probability([.5, NAN])
    with pytest.raises(ValueError):
        core.hop_probability("imagined", {}, 5)
    with pytest.raises(ValueError):
        core.expected_return(1, .5, [.1], 1.5)               # would turn a gain into a loss
    with pytest.raises(ValueError):
        text.revise(10, 4, [(1, "a", NAN, 1)])
    with pytest.raises(ValueError):
        text.revise(10, 4, [(1, "a", 12, NAN)])
    with pytest.raises(ValueError):
        text.revise(10, 4, [(1, "a", 12, 1)], last_day=10)


def test_RTR_2_router_thresholds_can_come_from_the_config():
    assert core.route(**{**GOOD, "mean": .01}, hurdle_multiple=3)[1] == ["BELOW_COST"]
    assert core.route(**{**GOOD, "kappa": .6}, reject_above=.5)[1] == ["ALREADY_PUBLIC"]
    assert core.route(**{**GOOD, "sign_agreement": .85},
                      min_sign_agreement=.9)[1] == ["DIRECTION_UNCLEAR"]
    assert text.route_text(**{**GOOD_TEXT, "mean": .01}, hurdle_multiple=3)[1] == ["BELOW_COST"]


def test_corrected_code_equals_the_paper_on_valid_inputs(paper):
    rng = np.random.default_rng(11)
    for _ in range(300):
        counts = {k: int(rng.integers(0, 4)) for k in core.WEIGHTS}
        origin, support = rng.choice(["extracted", "imagined"]), rng.random()
        assert (core.hop_probability(origin, counts, support)
                == paper.core.hop_probability(origin, counts, support))
        args = dict(mean=rng.normal(0, .02), value_p95=rng.random() * .03,
                    kappa=rng.random(), hops_supported=rng.random() < .7,
                    tradable=rng.random() < .8, sign_agreement=rng.uniform(.5, 1),
                    round_trip_cost=.004, attention_rising=rng.random() < .5,
                    attention_class_passed=rng.random() < .5)
        assert core.route(**args) == paper.core.route(**args)
        args = dict(mean=rng.normal(0, .02), coordination_score=rng.random(),
                    new_origins=int(rng.integers(0, 3)), attention=rng.uniform(0, 6),
                    split=rng.random(), round_trip_cost=.004)
        assert text.route_text(**args) == paper.text.route_text(**args)
        claims = [(rng.random() * 5, f"s{rng.integers(4)}", rng.normal(), rng.random() + .1)
                  for _ in range(6)]
        assert text.revise(0, 1, claims, .01) == paper.text.revise(0, 1, claims, .01)
    ranges = [core.Tri(*sorted(rng.uniform(.1, 1, 3))) for _ in range(7)]
    theirs = [paper.core.Tri(t.low, t.base, t.high) for t in ranges]
    call = lambda module, r: module.materiality(*r[:4], .9, .25, 50., *r[4:], .12, n=1000)
    assert np.array_equal(call(core, ranges), call(paper.core, theirs))
