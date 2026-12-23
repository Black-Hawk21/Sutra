"""What the text says about each company on one day (Sections 8.2 and 8.12). Beliefs,
attention and uncertainty stay apart. There is no overall sentiment (rule TXT-1)."""
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np

from .. import clock
from ..clean.entities import active_edges
from ..clean.run import documents, mentions
from ..core.sutra_core import awareness, priced_share
from ..core.text_core import attention_z, disagreement, route_text, text_return
from .ladder import base_by_kind, ridge
from .observations import observations

ENOUGH_DAYS = 10


@dataclass
class TextSignal:
    company_id: str
    kind: str                       # event class of the day's largest event
    direction: int
    # 1. beliefs, by aspect, in units of the usual uncertainty. + is good for the business
    revisions: dict = field(default_factory=dict)
    # 2. attention
    texts: int = 0
    attention: float | None = None  # robust standard deviations. None: too little history
    awareness: float = 0.0          # share of a link assumed known, from separate origins
    # 3. uncertainty
    variances: dict = field(default_factory=dict)
    split: float = 0.0              # 0 all agree, 1 evenly split
    # what it could be worth, once enough prices are there to fit it
    base_rate: float | None = None
    mean: float | None = None
    sd: float | None = None
    signal_class: str = "FEATURE_ONLY"
    reasons: list = field(default_factory=list)


@dataclass(frozen=True)
class ReturnModel:
    """Equation 11, fitted on finished company-days only."""
    rates: dict
    overall: float
    aspects: tuple
    sensitivity: np.ndarray
    resid_sd: float
    cases: int


def fit(rows, horizon, lists, config):
    """The base rates first. Then what is left is explained by the belief changes, so
    nothing is counted twice. None with too few cases."""
    rows = [r for r in rows if horizon in r.outcomes]
    if len(rows) < lists.body["ladder"]["min_train"]:
        return None
    y, k = np.array([r.outcomes[horizon].after for r in rows]), config["base_rates"]["shrink_k"]
    every = np.arange(len(rows))
    rates, overall = base_by_kind(rows, y, every, k)
    left = y - np.array([rates.get(r.kind, overall) * r.direction for r in rows])
    aspects = tuple(sorted({a for r in rows for a in r.revisions}))
    if not aspects:
        return ReturnModel(rates, overall, (), np.zeros(0), float(left.std()), len(rows))
    x = np.array([[r.revisions.get(a, 0.0) for a in aspects] for r in rows])
    # The slope of a straight line: what one more unit adds.
    steps = np.vstack([np.zeros(len(aspects)), np.eye(len(aspects))])
    fitted = ridge(x, left, steps, k)
    beta = fitted[1:] - fitted[0]
    return ReturnModel(rates, overall, aspects, beta, float((left - x @ beta).std()), len(rows))


def text_signals(db, lists, config, version, as_of, market=None, horizon=5):
    """One TextSignal per company with news in the information set of the day of
    as_of. market: with it, an expected return is given when there is enough history."""
    clock.aware(as_of)
    rows = observations(db, lists, config, version, as_of, market)
    model = fit(rows, horizon, lists, config) if market else None
    end = min(as_of, clock.cutoff(clock.ist_day(as_of), config))
    start = clock.cutoff(clock.ist_day(as_of) - timedelta(days=1), config)
    counts, origins = _counts(db, version, as_of)
    stances = _stances(db, start, end)
    found = {}
    for company in sorted({r.company_id for r in rows if start < r.available_at <= end}
                          | {c for c, day in origins if day == clock.ist_day(as_of)}):
        todays = [r for r in rows if r.company_id == company and start < r.available_at <= end]
        row = max(todays, key=lambda r: r.available_at) if todays else None
        s = TextSignal(company, row.kind if row else "none", row.direction if row else 0)
        if row:
            s.revisions, s.variances = row.revisions, row.variances
        s.texts = counts.get(company, {}).get(clock.ist_day(as_of), 0)
        s.attention = _unusual(counts.get(company, {}), clock.ist_day(as_of), config["crowd"]["history_days"])
        s.awareness = awareness(len(origins.get((company, clock.ist_day(as_of)), ())),
                                config["awareness"]["lambda"])
        s.split = disagreement(stances.get(company, [0]))
        _value(s, row, model, market, config)
        found[company] = s
    return found


def _value(s, row, model, market, config):
    """The expected return of equation 11 and the class. No prices, no number."""
    if not row or not row.new:
        s.reasons = ["NOT_NEW"]
        return
    if model is None:
        s.reasons = ["NO_RETURN_MODEL"]
        return
    s.base_rate = model.rates.get(row.kind, model.overall)
    beta = dict(zip(model.aspects, model.sensitivity))
    names = [a for a in row.revisions if a in beta]
    sensitivity = [beta[a] for a in names]
    change, unsure = [row.revisions[a] for a in names], [row.variances[a] for a in names]
    full = s.base_rate * row.direction + float(np.dot(sensitivity, change))
    # News about the company itself is public by definition. What matters is how far
    # the price moved before the first moment we could trade.
    moved = market.moved_so_far(row.company_id, row.available_at)
    if moved is None:
        s.reasons = ["NO_PRICE"]
        return
    kappa = priced_share(moved, full, mentions=0)
    s.mean, variance = text_return(sensitivity, change, unsure, s.base_rate, row.direction, kappa, model.resid_sd)
    s.sd = variance ** 0.5
    # The manipulation guard comes in phase 8. Until then nothing here may be traded,
    # so the best class is a feature for other models.
    kind, s.reasons = route_text(s.mean, 0.0, row.new, s.attention or 0.0, s.split, config["router"]["round_trip_cost"],
                                 high_attention=config["crowd"]["high_attention_z"],
                                 high_split=config["crowd"]["high_split"],
                                 hurdle_multiple=config["router"]["hurdle_multiple"])
    s.signal_class = "FEATURE_ONLY" if kind == "FUNDAMENTAL" else kind
    if kind == "FUNDAMENTAL":
        s.reasons = ["NO_MANIPULATION_GUARD_YET"]


def _counts(db, version, as_of):
    """({company: {day: texts}}, {(company, day): origins})."""
    makers = {e["dst"]: e["src"] for e in active_edges(db, as_of, rels=("MAKES",))}
    docs = {d["doc_id"]: d for d in documents(db, version, as_of)}
    counts, origins = {}, {}
    for doc_id, company in {(m["doc_id"], makers.get(m["entity_id"], m["entity_id"]))
                            for m in mentions(db, version, as_of)}:
        if doc_id in docs and company.startswith("company:"):
            day = clock.ist_day(docs[doc_id]["available_at"])
            counts.setdefault(company, {})
            counts[company][day] = counts[company].get(day, 0) + 1
            origins.setdefault((company, day), set()).add(docs[doc_id]["origin_id"])
    return counts, origins


def _unusual(counts, today, history_days):
    if not counts or (today - min(counts)).days < ENOUGH_DAYS:
        return None
    span = min(history_days, (today - min(counts)).days)
    return float(attention_z(counts.get(today, 0), [counts.get(today - timedelta(days=d), 0)
                                                    for d in range(1, span + 1)]))


def _stances(db, start, end):
    """{company: the lean of each independent origin}, without jokes."""
    found = {}
    for r in db.query("SELECT company_id, origin_id, SUM(lean) AS lean FROM claim WHERE available_at > :a "
                      "AND available_at <= :b AND modality <> 'joke' GROUP BY 1, 2", a=start, b=end):
        found.setdefault(r["company_id"], []).append((r["lean"] > 0) - (r["lean"] < 0))
    return found

