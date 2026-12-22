"""SUTRA reference core: the deterministic maths. No LLM calls live here.

This is Appendix D of the design paper with the corrections listed in
docs/PAPER_ISSUES.md. The untouched original is in tests/paper/original, and
tests/unit/test_core_fixes.py shows each fault on it. For valid inputs both
give the same numbers."""
from dataclasses import dataclass
from math import ceil, exp, log, log2, sqrt

import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm
from scipy.stats import t as student_t


def finite(**values):
    """Stops None, NaN and infinity. Every comparison with NaN is False, so a
    missing number would otherwise pass every gate in the router."""
    for name, value in values.items():
        if value is None or not np.all(np.isfinite(value)):
            raise ValueError(f"{name} is missing or not finite: {value!r}")


def between(low, high, **values):
    finite(**values)
    for name, value in values.items():
        if not low <= value <= high:
            raise ValueError(f"{name} must be in [{low}, {high}], got {value!r}")


# ---------- 1. Hop and chain confidence ----------
WEIGHTS = dict(official=2.5, measured=3.0, news=1.2, social=0.3,
               contradicting=-2.5)
BASE = dict(extracted=0.30, imagined=0.05)


def evidence_ok(counts):
    """A hop needs one official or measured source, or two news sources."""
    return (counts.get("official", 0) + counts.get("measured", 0) >= 1
            or counts.get("news", 0) >= 2)


def hop_probability(origin, counts, support, cap=0.97, weights=WEIGHTS,
                    base=BASE):
    """Starting rule, replaced by a fitted calibrator once labels exist.
    counts: INDEPENDENT sources per tier. support: share of LLM samples
    that proposed this hop (0 to 1)."""
    between(0, 1, support=support)
    if set(counts) - set(weights):
        raise ValueError(f"unknown source tier: {set(counts) - set(weights)}")
    x = log(base[origin] / (1 - base[origin])) + 2 * (support - 0.5)
    x += sum(w * log2(1 + counts.get(k, 0)) for k, w in weights.items())
    return min(cap, 1 / (1 + exp(-x)))


def chain_probability(hop_probs):
    """hop_probs[h] = P(hop h holds | earlier hops hold, evidence)."""
    p = np.asarray(hop_probs, float)
    if p.size == 0 or not np.all((p >= 0) & (p <= 1)):   # also stops NaN
        raise ValueError("hop probabilities must be in [0, 1]")
    return float(p.prod())


def combine_chains(chains):
    """chains: list of (probability, set_of_edge_ids) reaching the SAME
    target with the SAME sign. Chains that share an edge are not independent,
    so each connected group contributes only its best chain (noisy-OR across)."""
    groups = []
    for p, edges in chains:
        edges = set(edges)
        hit = [g for g in groups if g[1] & edges]
        for g in hit:
            groups.remove(g)
        groups.append((max([p] + [g[0] for g in hit]),
                       edges.union(*[g[1] for g in hit])))
    return float(1 - np.prod([1 - p for p, _ in groups])) if groups else 0.0


# ---------- 2. Materiality ----------
@dataclass(frozen=True)
class Tri:
    """Low / base / high range, sampled as a triangular distribution."""
    low: float
    base: float
    high: float

    def draw(self, rng, n):
        if not self.low <= self.base <= self.high:
            raise ValueError("need low <= base <= high")
        if self.low == self.high:
            return np.full(n, float(self.low))
        return rng.triangular(self.low, self.base, self.high, n)


def materiality(units, price, margin, attributable, ownership, tax,
                annual_profit, pe, permanence, years_to_start, discount,
                n=200_000, seed=7):
    """price and annual_profit share one currency. permanence: 0 = one-off
    sale, 1 = repeats every year for ever. Returns draws of earnings impact
    (share of one year's profit) and value impact (share of market value).
    A company without a profit cannot be scored this way (Section 12.2)."""
    finite(annual_profit=annual_profit, ownership=ownership, tax=tax,
           discount=discount)
    if annual_profit <= 0 or pe.low <= 0:
        raise ValueError("annual_profit and pe must be above zero: a loss "
                         "would flip the sign of the effect")
    rng = np.random.default_rng(seed)
    d = lambda x: x.draw(rng, n)
    profit = (d(units) * d(price) * d(margin) * d(attributable)
              * ownership * (1 - tax))
    earnings = profit / annual_profit
    phi = d(permanence)
    value = (earnings * (phi + (1 - phi) / d(pe))
             / (1 + discount) ** d(years_to_start))
    return earnings, value


def value_p95(value_draws):
    """The generous end of the value impact, for the IMMATERIAL gate. It uses
    sizes, because the 95th percentile of a LOSS is its smallest end."""
    finite(value_draws=value_draws)
    return float(np.percentile(np.abs(value_draws), 95))


# ---------- 3. Already-priced share and expected abnormal return ----------
def awareness(mentions, lam=0.7):
    """Share of the edge assumed gone because the LINK was already public.
    mentions: outlets or widely seen posts that stated the link. An unknown
    count is an error, not zero (AWR-3)."""
    finite(mentions=mentions, lam=lam)
    return 1 - exp(-lam * max(0.0, mentions))


def priced_share(pre_event_car, full_effect, mentions, lam=0.7):
    """full_effect: the whole move we would expect with nothing priced in. For
    a chain use chain_priced_share, which works it out."""
    finite(pre_event_car=pre_event_car, full_effect=full_effect)
    moved = 0.0 if full_effect == 0 else pre_event_car / full_effect
    return max(float(np.clip(moved, 0, 1)), awareness(mentions, lam))


def chain_priced_share(pre_event_car, surprise, chain_p, value_draws, mentions,
                       lam=0.7):
    """Equation (6) with the move measured against u * pi * E[MV], not E[MV].
    A fair market prices the EXPECTED effect. Dividing by the full effect says
    a 40%-likely chain is mostly unpriced after the price has moved all the
    way."""
    full = surprise * chain_p * float(np.mean(value_draws))
    return priced_share(pre_event_car, full, mentions, lam)


def expected_return(surprise, chain_p, value_draws, kappa, model_sd=0.0):
    """Mean and variance of the fundamental abnormal return."""
    between(0, 1, chain_p=chain_p, kappa=kappa)
    between(-1, 1, surprise=surprise)
    finite(value_draws=value_draws, model_sd=model_sd)
    m, v = float(np.mean(value_draws)), float(np.var(value_draws))
    k = surprise * (1 - kappa)
    mean = k * chain_p * m
    var = k ** 2 * (chain_p * (v + m ** 2) - (chain_p * m) ** 2) + model_sd ** 2
    return mean, var


def remaining_return(mu, age_days, horizon_days, half_life):
    """Part of mu still expected over the next horizon_days."""
    return mu * (2 ** (-age_days / half_life)
                 - 2 ** (-(age_days + horizon_days) / half_life))


# ---------- 4. Router ----------
def route(mean, value_p95, kappa, hops_supported, tradable, sign_agreement,
          round_trip_cost, attention_rising=False, attention_class_passed=False,
          hurdle_multiple=2.0, reject_above=0.8, min_sign_agreement=0.8):
    """Returns (signal class, reason codes). Every test runs, so a rejected
    chain records ALL of its faults. A missing number is an error: it must
    never look like a passed test. Thresholds come from the config (RTR-2)."""
    finite(mean=mean, value_p95=value_p95, kappa=kappa,
           sign_agreement=sign_agreement, round_trip_cost=round_trip_cost)
    hurdle = hurdle_multiple * round_trip_cost
    tests = [("UNTRADABLE", not tradable),
             ("NO_EVIDENCE", not hops_supported),
             ("IMMATERIAL", abs(value_p95) < hurdle),
             ("ALREADY_PUBLIC", kappa > reject_above),
             ("DIRECTION_UNCLEAR", sign_agreement < min_sign_agreement),
             ("BELOW_COST", abs(mean) < hurdle)]
    why = {code for code, failed in tests if failed}
    if not why:
        return "FUNDAMENTAL", []
    if why == {"BELOW_COST"}:
        out = "FEATURE_ONLY"
    elif why <= {"NO_EVIDENCE", "BELOW_COST"}:
        out = "WATCH"
    elif why <= {"DIRECTION_UNCLEAR", "BELOW_COST"}:
        out = "RISK_ALERT"
    elif (attention_rising and attention_class_passed
          and why <= {"IMMATERIAL", "BELOW_COST"}):
        out = "ATTENTION"
    else:
        out = "REJECT"
    return out, sorted(why)


# ---------- 5. Event study ----------
def synthetic_control(target_pre, donors_pre):
    """Non-negative weights summing to one that best track the target."""
    k = donors_pre.shape[1]
    scale = max(float(np.var(target_pre)), 1e-12)
    loss = lambda w: np.mean((target_pre - donors_pre @ w) ** 2) / scale
    grad = lambda w: (-2 * donors_pre.T @ (target_pre - donors_pre @ w)
                      / len(target_pre) / scale)
    r = minimize(loss, np.full(k, 1 / k), jac=grad, method="SLSQP",
                 bounds=[(0, 1)] * k,
                 constraints={"type": "eq", "fun": lambda w: w.sum() - 1})
    return r.x


def abnormal_return(target, donors, event_idx, horizon, est_len=200, gap=10):
    """Cumulative abnormal return over [event_idx, event_idx + horizon)."""
    a, b = event_idx - gap - est_len, event_idx - gap
    if a < 0 or event_idx + horizon > len(target):
        raise ValueError("window outside sample")
    w = synthetic_control(target[a:b], donors[a:b])
    post = slice(event_idx, event_idx + horizon)
    return float((target[post] - donors[post] @ w).sum()), w


def slope_test(predicted, realised, cluster):
    """Realised = a + b * predicted, errors clustered by event date.
    b > 0 means the scores rank outcomes; b near 1 means they are calibrated."""
    x = np.column_stack([np.ones(len(predicted)), predicted])
    y, cluster = np.asarray(realised, float), np.asarray(cluster)
    inv = np.linalg.inv(x.T @ x)
    beta = inv @ x.T @ y
    u, ids = y - x @ beta, np.unique(cluster)
    s = [x[cluster == g].T @ u[cluster == g] for g in ids]
    g, n = len(ids), len(y)
    adj = g / (g - 1) * (n - 1) / (n - 2)
    se = sqrt((adj * inv @ sum(np.outer(q, q) for q in s) @ inv)[1, 1])
    tstat = beta[1] / se
    return beta[1], se, tstat, 2 * student_t.sf(abs(tstat), g - 1)


def signals_needed(sd_predicted, sd_noise, power=0.8, size=0.05):
    """Independent scored signals needed to detect a true slope of one."""
    r = sd_predicted / sqrt(sd_predicted ** 2 + sd_noise ** 2)
    z = norm.ppf(1 - size / 2) + norm.ppf(power)
    return ceil((z / np.arctanh(r)) ** 2 + 3)


# ---------- 6. Handoff to an optimiser ----------
def black_litterman(prior, cov, P, q, omega, tau=0.05):
    """Posterior expected returns given views P r = q + noise(omega)."""
    ts = tau * cov
    gain = ts @ P.T @ np.linalg.inv(P @ ts @ P.T + np.diag(omega))
    return prior + gain @ (q - P @ prior)
