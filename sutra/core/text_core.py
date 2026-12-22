"""SUTRA text core: turns extracted claims and posts into numbers.
No LLM calls live here. Uses NumPy and SciPy only.

Appendix D of the design paper with the corrections listed in
docs/PAPER_ISSUES.md. The untouched original is in tests/paper/original."""
from math import exp, log

import numpy as np
from scipy.optimize import minimize

from .sutra_core import finite


# ---------- 1. Sources ----------
def reliability(hits, n, prior_hits=5, prior_n=10):
    """Share of a source's checkable claims that came true, pulled towards
    one half when there are few of them."""
    return (hits + prior_hits) / (n + prior_n)


def source_noise(base_var, r):
    """Noise in a claim. A source that is right half the time says nothing."""
    edge = 2 * r - 1
    return np.inf if edge <= 0 else base_var / edge ** 2


def shrunk_skill(mean_return, n, k=50):
    """Return that followed an author's calls, shrunk towards zero. Many
    popular accounts are negative, so the sign is kept."""
    return n / (n + k) * mean_return


# ---------- 2. Beliefs: what was expected, and what changed ----------
def belief_update(mean, var, claim, claim_var):
    """One step of a Kalman filter. Returns new mean, new variance and the
    surprise in standard deviations."""
    finite(mean=mean, var=var, claim=claim)
    if not claim_var >= 0:                      # infinity is allowed, NaN is not
        raise ValueError(f"claim_var must be zero or more, got {claim_var!r}")
    if np.isinf(claim_var):
        return mean, var, 0.0
    total = var + claim_var
    return (mean + var / total * (claim - mean), var * claim_var / total,
            (claim - mean) / total ** 0.5)


def revise(mean, var, claims, drift_per_day=0.0, last_day=0.0):
    """claims: list of (day, origin_id, value, claim_var). Each origin counts
    once, so copies of a story change nothing. "origins" counts only sources
    that could move the belief: one with infinite noise confirms nothing."""
    start, seen, heard = mean, set(), 0
    for day, origin, value, claim_var in sorted(claims):
        if origin in seen:
            continue
        seen.add(origin)
        if day < last_day:
            raise ValueError("a claim is older than the belief it would update")
        var += drift_per_day * (day - last_day)
        last_day = day
        mean, var, _ = belief_update(mean, var, value, claim_var)
        heard += not np.isinf(claim_var)
    return dict(mean=mean, var=var, revision=mean - start, origins=heard)


# ---------- 3. Event types ----------
def base_rates(returns, kinds, k=100):
    """Average abnormal return after each kind of event, signed by the
    direction of the news and shrunk towards the overall average."""
    returns, kinds = np.asarray(returns, float), np.asarray(kinds)
    overall = returns.mean()
    out = {}
    for kind in np.unique(kinds):
        r = returns[kinds == kind]
        out[str(kind)] = (len(r) * r.mean() + k * overall) / (len(r) + k)
    return out, overall


# ---------- 4. The crowd ----------
def attention_z(count, history):
    """Unusual volume of posts. history: counts on comparable past days."""
    h = np.log1p(np.asarray(history, float))
    med = np.median(h)
    spread = max(1.4826 * np.median(np.abs(h - med)), 0.1)
    return (np.log1p(count) - med) / spread


def effective_voices(posts_per_author):
    """100 posts by one person are one voice (inverse Herfindahl index)."""
    n = np.asarray(posts_per_author, float)
    return n.sum() ** 2 / (n ** 2).sum()


def disagreement(stances):
    """0 = everyone agrees, 1 = evenly split. stances: -1, 0 or +1."""
    s = np.asarray(stances, float)
    voiced = np.abs(s).sum()
    return 0.0 if voiced == 0 else 1 - abs(s.sum()) / voiced


def coordination(posts, min_authors=3, window_h=24, new_days=90):
    """posts: list of (author, hour, text_cluster, account_age_days).
    Score from 0 (organic) to 1 (looks organised). No posts, no promotion."""
    n = len(posts)
    if n == 0:
        return 0.0
    groups = {}
    for author, hour, cluster, _ in posts:
        groups.setdefault(cluster, []).append((hour, author))
    copied = 0
    for items in groups.values():
        items.sort()
        for hour, _ in items:
            near = {a for h, a in items if abs(h - hour) <= window_h}
            copied += len(near) >= min_authors
    per_author = {}
    for author, *_ in posts:
        per_author[author] = per_author.get(author, 0) + 1
    new = np.mean([age < new_days for *_, age in posts])
    loud = 1 - effective_voices(list(per_author.values())) / n
    return float(0.5 * copied / n + 0.3 * new + 0.2 * loud)


def hawkes_fit(times, end):
    """Fits a self-exciting process with an exponential kernel. The branching
    ratio is the share of posts caused by earlier posts: near 0 the crowd is
    reacting to outside news, near 1 the story is feeding itself."""
    t = np.sort(np.asarray(times, float))

    def loss(p):
        mu, n, decay = exp(p[0]), 1 / (1 + exp(-p[1])), exp(p[2])
        a, ll = 0.0, log(mu)
        for gap in np.diff(t):
            a = exp(-decay * gap) * (1 + a)
            ll += log(mu + n * decay * a)
        return -(ll - mu * end - n * np.sum(1 - np.exp(-decay * (end - t))))

    best = min((minimize(loss, [log(len(t) / end / 2), 0.0, log(d)],
                         method="Nelder-Mead", options=dict(maxiter=2000))
                for d in (0.3, 3.0)), key=lambda r: r.fun)
    mu, n, decay = best.x
    return dict(outside_rate=exp(mu), branching=1 / (1 + exp(-n)),
                decay=exp(decay))


# ---------- 5. Signal, routing and fusion ----------
def text_return(sensitivity, revisions, belief_vars, base_rate, direction,
                kappa, resid_sd):
    """Expected abnormal return from text about the company itself.
    sensitivity: return per unit of belief change, by aspect, fitted AFTER
    the event-type base rate has been removed."""
    finite(sensitivity=sensitivity, revisions=revisions, base_rate=base_rate,
           belief_vars=belief_vars, kappa=kappa, resid_sd=resid_sd)
    b, d = np.asarray(sensitivity, float), np.asarray(revisions, float)
    mean = (1 - kappa) * (base_rate * direction + float(b @ d))
    var = ((1 - kappa) ** 2 * float(b ** 2 @ np.asarray(belief_vars, float))
           + resid_sd ** 2)
    return mean, var


def route_text(mean, coordination_score, new_origins, attention, split,
               round_trip_cost, max_coordination=0.5, high_attention=3.0,
               high_split=0.7, hurdle_multiple=2.0):
    """Returns (signal class, reason codes) for the text channel."""
    finite(coordination_score=coordination_score)
    if coordination_score > max_coordination:
        return "REJECT", ["MANIPULATION_RISK"]
    finite(attention=attention, split=split, round_trip_cost=round_trip_cost)
    why = []
    if new_origins == 0:
        why.append("NOT_NEW")
    if attention > high_attention and (new_origins == 0 or split > high_split):
        return "RISK_ALERT", sorted(why + ["DIRECTION_UNCLEAR"])
    if why:
        return "REJECT", why
    finite(mean=mean)        # checked late: a guarded stock has no mean (TXT-7)
    if abs(mean) < hurdle_multiple * round_trip_cost:
        return "FEATURE_ONLY", ["BELOW_COST"]
    return "FUNDAMENTAL", []


def fuse_same_event(m1, v1, m2, v2, corr=0.5):
    """Two views of ONE effect: weighted average, never a sum."""
    c = corr * (v1 * v2) ** 0.5
    w = float(np.clip((v2 - c) / (v1 + v2 - 2 * c), 0, 1))
    return (w * m1 + (1 - w) * m2,
            w ** 2 * v1 + (1 - w) ** 2 * v2 + 2 * w * (1 - w) * c)


def fuse_distinct_events(means, variances, corr=0.2):
    """Effects of DIFFERENT events on one company add up."""
    s = np.sqrt(np.asarray(variances, float))
    cov = np.outer(s, s) * (corr + (1 - corr) * np.eye(len(s)))
    return float(np.sum(means)), float(cov.sum())
