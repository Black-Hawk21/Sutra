"""Which shares move together (rule KG-3). This is a layer of its own, with the days it
was estimated on. It says nothing about WHY, so it never becomes a link on the map."""
import numpy as np

from .. import clock

DAYS, FEWEST_DAYS, SHOWN = 250, 120, 0.3


def measure_comovement(db, market, as_of, now=clock.now):
    """Correlations of daily returns, after the average move of all shares is taken off.
    Stores the pairs above 0.3 in size. Returns how many."""
    clock.aware(as_of)
    returns, days = market.daily[-DAYS:], market.days[-DAYS:]
    if len(days) < FEWEST_DAYS or returns.shape[1] < 3:
        return 0
    companies = list(market.column)
    # The market of a share is everybody else, or a big share would look unlike itself.
    total, count = np.nansum(returns, axis=1, keepdims=True), (~np.isnan(returns)).sum(axis=1, keepdims=True)
    others = (total - np.nan_to_num(returns)) / np.maximum(1, count - ~np.isnan(returns))
    beyond, stored = returns - others, 0
    with db.transaction():
        for i in range(len(companies)):
            for j in range(i + 1, len(companies)):
                both = ~np.isnan(beyond[:, i]) & ~np.isnan(beyond[:, j])
                if both.sum() < FEWEST_DAYS or min(beyond[both, i].std(), beyond[both, j].std()) == 0:
                    continue
                value = float(np.corrcoef(beyond[both, i], beyond[both, j])[0, 1])
                if abs(value) >= SHOWN and not db.query(
                        "SELECT 1 AS x FROM comovement WHERE company_a = :a AND company_b = :b AND window_to = :d",
                        a=companies[i], b=companies[j], d=days[-1]):
                    db.insert("comovement", company_a=companies[i], company_b=companies[j], window_from=days[0],
                              window_to=days[-1], days=int(both.sum()), correlation=value, known_from=as_of)
                    stored += 1
    return stored


def moves_with(db, company_id, as_of):
    """[(other company, correlation, first day, last day)] of the newest estimate known at as_of."""
    rows = db.query(
        "SELECT * FROM comovement c WHERE (company_a = :c OR company_b = :c) AND known_from <= :t AND window_to = "
        "(SELECT MAX(window_to) FROM comovement x WHERE (x.company_a = :c OR x.company_b = :c) AND x.known_from <= :t) "
        "ORDER BY correlation DESC, company_a, company_b", c=company_id, t=clock.aware(as_of))
    return [(r["company_b"] if r["company_a"] == company_id else r["company_a"], r["correlation"], r["window_from"],
             r["window_to"]) for r in rows]
