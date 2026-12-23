"""The ladder of baselines (Section 20.6, rule TXT-10). Every method predicts the same
company-days in the same later periods. A step that does not beat the one before it
has not earned its place."""
from dataclasses import dataclass, field

import numpy as np
from scipy.stats import rankdata, spearmanr

from ..core.sutra_core import slope_test
from ..core.text_core import base_rates
from .baselines import Embedding

BASE = "event type base rates"
NEUTRAL_NEEDED = 20


@dataclass
class Rung:
    name: str
    ran: bool
    why_not: str = ""
    rank: float = float("nan")          # rank correlation with what followed
    slope: float = float("nan")         # equation 12: near 1 means the sizes are right
    p_value: float = float("nan")
    earned: float = float("nan")        # mean return of following the sign, before costs
    by_value: float = float("nan")      # the same, weighted by rupees traded
    by_size: dict = field(default_factory=dict)
    than: str = ""                      # what it has to beat
    better: str = ""                    # yes, unsure or no


@dataclass
class Report:
    horizon: int
    rows: int
    tested: int
    folds: int
    rungs: list
    base: dict                          # the base rates fitted on all rows
    cost: float
    before: float = 0.0                 # mean move in the direction of the news, by window
    on_the_day: float = 0.0
    after: float = 0.0
    neutral: int = 0
    beside: int = 0                     # days that rely on an expectation printed beside the result
    without: float = float("nan")       # rank of the last step on all other days
    warning: str = ""


def run_ladder(rows, horizon, lists, config):
    """rows: from `observations`. Trains on the past, leaves a gap, tests on the next
    period, and moves on. Dates are never shuffled."""
    limits = lists.body["ladder"]
    rows = [r for r in rows if horizon in r.outcomes]
    after = np.array([r.outcomes[horizon].after for r in rows])
    entry = np.array([r.entry for r in rows])
    gap = max(limits["gap_days"], horizon)
    folds = list(_folds(entry, limits, gap))
    k, cost = config["base_rates"]["shrink_k"], config["router"]["round_trip_cost"]
    way = np.array([r.direction for r in rows])
    report = Report(horizon, len(rows), sum(len(t) for _, t in folds), len(folds), [], {}, cost,
                    neutral=int((way == 0).sum()))
    if len(rows) and (way != 0).any():
        signed = lambda name: float(np.mean([getattr(r.outcomes[horizon], name) * r.direction
                                             for r in rows if r.direction]))
        report.before, report.on_the_day, report.after = map(signed, ("before", "on_the_day", "after"))
        report.base = base_by_kind(rows, after, np.arange(len(rows)), k)[0]
        apart = np.mean([abs(r.outcomes[horizon].after - r.outcomes[horizon].market_check) for r in rows])
        if apart > 0.5 * after.std():
            report.warning = "the basket and the market model disagree a lot. Look at single cases"
    steps = _steps(rows)
    if not folds:
        need = limits["min_train"] + limits["min_test"]
        report.rungs = [Rung(name, False, f"needs {need} company-days with prices over at least two "
                                          f"periods, has {len(rows)}") for name, _, _ in steps]
        return report
    tested = np.concatenate([t for _, t in folds])
    adjusted, size = after.copy(), np.array([r.size for r in rows])
    guesses = {name: np.zeros(len(rows)) for name, _, _ in steps}
    for train, test in folds:
        # Placebo: news coverage has a return pattern of its own. What followed neutral
        # news about companies of the same size is taken off.
        quiet = _quiet(after, way, size, train)
        adjusted[test] = after[test] - quiet[test]
        known = after - quiet
        rates, overall = base_by_kind(rows, known, train, k)
        base = np.array([rates.get(r.kind, overall) * r.direction for r in rows])
        for name, features, missing in steps:
            if missing:
                continue
            guesses[name][test] = base[test]
            if features:
                x = features(rows, train)
                guesses[name][test] += ridge(x[train], known[train] - base[train], x[test], k)
    before = None
    for name, _, missing in steps:
        if missing:
            report.rungs.append(Rung(name, False, missing))
            continue
        rung = _judge(name, guesses[name][tested], adjusted[tested], entry[tested], size[tested], cost)
        # The scores stand side by side. Each one is compared with the base rates, and
        # the steps of the real model with the step before.
        if before:
            rung.than = before
            rung.better = _better(guesses[name][tested], guesses[before][tested], adjusted[tested], entry[tested])
        before = name if before is None or name in REAL else before
        report.rungs.append(rung)
    beside = np.array([r.beside for r in rows])[tested]
    report.beside = int(beside.sum())
    if report.beside and (~beside).sum() >= limits["min_test"]:
        report.without = float(spearmanr(guesses[REAL[-1]][tested][~beside], adjusted[tested][~beside])[0])
    return report


REAL = ("claims", "+ expectations", "+ source records")


def _steps(rows):
    """(name, function that gives the features, why it cannot run)."""
    def single(key, hint):
        have = sum(key in r.scores for r in rows)
        missing = "" if rows and have == len(rows) else f"{have} of {len(rows)} days have this score. {hint}"
        return lambda rows, train: np.array([[r.scores[key]] for r in rows]), missing

    def aspects(field):
        def table(rows, train):
            names = sorted({a for i in train for a in getattr(rows[i], field)})
            return np.array([[getattr(r, field).get(a, 0.0) for a in names]
                             + [sum(getattr(r, field).values())] for r in rows])
        return table

    def points(rows, train):
        return Embedding([rows[i].text for i in train])([r.text for r in rows])
    return [(BASE, None, ""),
            ("word list", *single("word list", "")),
            ("FinBERT", *single("finbert", "Run: python -m sutra ladder --finbert")),
            ("one AI sentiment score", *single("ai", "Run: python -m sutra ladder --ask-ai 100")),
            ("article embeddings (word counts)", points, ""),
            ("claims", aspects("claims"), ""),
            ("+ expectations", _both(aspects("claims"), aspects("surprises")), ""),
            ("+ source records", _both(aspects("claims"), aspects("revisions")), "")]


def _both(first, second):
    return lambda rows, train: np.hstack([first(rows, train), second(rows, train)])


def _folds(entry, limits, gap):
    """(rows to learn from, rows to test on), in time order."""
    if not len(entry):
        return
    start, last = None, entry.max()
    for day in range(int(entry.min()), int(last) + 1):
        if (entry <= day - gap).sum() >= limits["min_train"]:
            start = day
            break
    while start is not None and start <= last:
        test = np.flatnonzero((entry >= start) & (entry < start + limits["test_days"]))
        if len(test) >= limits["min_test"]:
            yield np.flatnonzero(entry <= start - gap), test
        start += limits["test_days"]


def base_by_kind(rows, returns, chosen, k):
    """Rule TXT-10: the average return after each kind of event, in its direction."""
    chosen = [i for i in chosen if rows[i].direction]
    if not chosen:
        return {}, 0.0
    return base_rates([returns[i] * rows[i].direction for i in chosen], [rows[i].kind for i in chosen], k)


def _quiet(after, way, size, train):
    neutral = train[way[train] == 0]
    if len(neutral) < NEUTRAL_NEEDED:
        return np.zeros(len(after))
    out = np.full(len(after), after[neutral].mean())
    if np.isfinite(size[neutral]).all():
        cuts = np.quantile(size[neutral], [1 / 3, 2 / 3])
        group = np.searchsorted(cuts, np.nan_to_num(size, nan=np.median(size[neutral])))
        for g in range(3):
            same = neutral[group[neutral] == g]
            if len(same) >= NEUTRAL_NEEDED:
                out[group == g] = after[same].mean()
    return out


def ridge(x, y, wanted, k):
    """Coefficients pulled towards zero, as if k extra cases had shown nothing."""
    middle, spread = x.mean(axis=0), x.std(axis=0)
    spread = np.where(spread > 1e-12, spread, np.inf)         # a constant tells nothing
    z = (x - middle) / spread
    beta = np.linalg.solve(z.T @ z + k * np.eye(z.shape[1]), z.T @ (y - y.mean()))
    return (wanted - middle) / spread @ beta + y.mean()


def _judge(name, guess, real, day, size, cost):
    rung = Rung(name, True)
    if np.ptp(guess) < 1e-12:
        rung.why_not = "says the same about every day"
        rung.rank = 0.0
        return rung
    rung.rank = float(spearmanr(guess, real)[0])
    if len(np.unique(day)) > 2:
        rung.slope, _, _, rung.p_value = map(float, slope_test(guess, real, day))
    gain = np.sign(guess) * real
    rung.earned = float(gain.mean())
    if np.isfinite(size).all() and size.sum() > 0:
        rung.by_value = float((gain * size).sum() / size.sum())
        third = np.ceil(rankdata(size) / len(size) * 3)
        rung.by_size = {word: float(gain[third == n].mean()) for n, word in ((1, "small"), (2, "middle"), (3, "large"))
                        if (third == n).any()}
    return rung


def _better(new, old, real, day):
    """Is the rank correlation higher, by more than chance? Days are the unit, because
    shares move together."""
    z = lambda x: (rankdata(x) - (len(x) + 1) / 2) / max(rankdata(x).std(), 1e-12)
    gain = (z(new) - z(old)) * z(real)
    by_day = np.array([gain[day == d].sum() for d in np.unique(day)])
    if by_day.sum() <= 0:
        return "no"
    error = (len(by_day) * by_day.var(ddof=1)) ** 0.5 if len(by_day) > 1 else np.inf
    return "yes" if by_day.sum() > 2 * error else "unsure"


def show_ladder(report):
    print(f"\n{report.horizon} trading days after. {report.rows} company-days, {report.tested} of them tested in "
          f"{report.folds} later periods")
    if report.rows:
        print(f"average move in the direction of the news: {report.before:+.2%} before it, "
              f"{report.on_the_day:+.2%} on the day, {report.after:+.2%} after we could trade")
        rates = sorted(report.base.items(), key=lambda x: -x[1])
        print("base rates: " + (", ".join(f"{kind} {rate:+.2%}" for kind, rate in rates) or "none yet"))
    if report.warning:
        print(f"WARNING {report.warning}")
    if not report.folds:
        print("the ladder cannot run yet: " + report.rungs[0].why_not)
        return
    print(f"  {'method':<34}{'rank':>7}{'slope':>8}{'p':>7}{'earned':>9}{'after cost':>12}   better than")
    for r in report.rungs:
        if not r.ran:
            print(f"  {r.name:<34}not run: {r.why_not}")
            continue
        better = f"{r.than}: {r.better}" if r.than else ""
        print(f"  {r.name:<34}{r.rank:>+7.3f}{r.slope:>8.2f}{r.p_value:>7.2f}{r.earned:>+9.2%}"
              f"{r.earned - report.cost:>+12.2%}   {better}")
    if report.beside:
        print(f"  {report.beside} of {report.tested} days rely on an expectation printed beside the result (rule TXT-5). "
              + (f"Without them the last step ranks {report.without:+.3f}" if report.without == report.without
                 else "Too few other days to judge without them"))
    last = report.rungs[-1]
    if last.by_size:
        print("  the last step by size: " + ", ".join(f"{k} {v:+.2%}" for k, v in last.by_size.items())
              + f". Weighted by rupees traded: {last.by_value:+.2%}")
