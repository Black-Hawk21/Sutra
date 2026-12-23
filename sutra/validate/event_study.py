"""What a share did beyond the market after a text (Section 20.3). The basket it is
compared with is made of up to 20 others that moved like it BEFORE the event."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, time, timedelta

import numpy as np

from .. import clock
from ..clean.market import history, traded_value
from ..core.sutra_core import abnormal_return

LEAD = 5              # trading days in the "before" column
FEWEST = 3            # others needed for a basket
CLOSE = time(15, 30)  # the last trade of a normal day on NSE


@dataclass(frozen=True)
class Outcome:
    """Abnormal returns in three separate windows. Only "after" could be earned."""
    before: float              # the days up to the last close before the text
    on_the_day: float          # from that close to the first price we could trade at
    after: float               # from that price to the end of the horizon
    market_check: float        # "after" by an ordinary market model
    entry: date


class Market:
    """Daily returns of every company with prices, as known at one moment."""

    def __init__(self, db, config, as_of):
        self.config = config
        ids = [r["c"] for r in db.query(
            "SELECT DISTINCT s.issuer_id AS c FROM security s JOIN price_day p ON p.security_id = s.security_id "
            "WHERE s.exchange = 'NSE' AND p.available_at <= :t ORDER BY 1", t=clock.aware(as_of))]
        rows = {c: {d["day"]: d for d in history(db, c, as_of)} for c in ids}
        self.days = sorted({day for one in rows.values() for day in one})
        self.column = {c: i for i, c in enumerate(ids)}
        shape = (len(self.days), len(ids))
        self.daily, self.overnight, self.session, self.size = (np.full(shape, np.nan) for _ in range(4))
        for c, i in self.column.items():
            before, kept = None, []
            for n, day in enumerate(self.days):
                row = rows[c].get(day)
                if row is None:
                    before = None                       # a gap: the return over it is not one day's
                    continue
                kept.append(row)
                opened = row["open"] * row["adj_close"] / row["close"]
                self.session[n, i] = row["adj_close"] / opened - 1
                if before:
                    self.overnight[n, i] = opened / before - 1
                    self.daily[n, i] = row["adj_close"] / before - 1
                before = row["adj_close"]
                self.size[n, i] = traded_value(kept[-20:])

    def entry(self, available_at):
        """The index of the first trading day whose opening price we could have used:
        the texts of a day are frozen at the cut-off, and trades follow the next
        morning (Section 4.3)."""
        day = clock.ist_day(available_at)
        if available_at > clock.cutoff(day, self.config):
            day += timedelta(days=1)
        return self._first_after(day, True)

    def _first_after(self, day, strictly):
        """The index of the first trading day on or after a day, or strictly after it."""
        return (bisect_right if strictly else bisect_left)(self.days, day)

    def outcome(self, company_id, available_at, horizon, leave_out=()):
        """An Outcome, or None when prices are missing or the horizon is not over."""
        study, i = self.config["event_study"], self.column.get(company_id)
        start = self.entry(available_at)
        first = start - study["gap_days"] - study["estimation_days"]
        if i is None or first < 0 or start + horizon > len(self.days):
            return None
        # On the first day only the move after the opening price counts.
        returns = self.daily[first:start + horizon].copy()
        at = start - first
        returns[at] = self.session[start]
        whole = ~np.isnan(returns).any(axis=0) & ~np.isnan(self.overnight[start])
        others = [j for c, j in self.column.items() if j != i and whole[j] and c not in leave_out]
        if not whole[i] or len(others) < FEWEST:
            return None
        past = returns[:study["estimation_days"]]
        like = [np.corrcoef(past[:, i], past[:, j])[0, 1] if past[:, j].std() > 0 else -1 for j in others]
        donors = [others[k] for k in np.argsort(like)[::-1][:study["donors"]]]
        after, weights = abnormal_return(returns[:, i], returns[:, donors], at, horizon,
                                         study["estimation_days"], study["gap_days"])
        gap = lambda row: row[..., i] - row[..., donors] @ weights
        # The text appeared between the last close before it and the opening price.
        seen = self._first_after(clock.ist_day(available_at),
                                 available_at.astimezone(clock.IST).time() >= CLOSE)
        middle = [self.daily[n] for n in range(seen, start)] + [self.overnight[start]]
        lead = self.daily[max(first, seen - LEAD):seen]
        crowd = past[:, others].mean(axis=1)
        slope, base = np.polyfit(crowd, past[:, i], 1)
        check = (returns[at:, i] - base - slope * returns[at:, others].mean(axis=1)).sum()
        return Outcome(float(gap(lead).sum()), float(sum(gap(m) for m in middle)), after, float(check),
                       self.days[start])

    def moved_so_far(self, company_id, available_at, lead=LEAD):
        """The share against the average of the others, from some days before the text to
        the newest price before we can trade. None without prices."""
        i, start = self.column.get(company_id), self.entry(available_at)
        window = self.daily[max(0, start - lead):start]
        if i is None or not len(window) or np.isnan(window[:, i]).any():
            return None
        return float((window[:, i] - np.nanmean(np.delete(window, i, axis=1), axis=1)).sum()
                     if window.shape[1] > 1 else window[:, i].sum())

    def traded(self, company_id, available_at):
        """Rupees traded on a usual day before the text: large or small?"""
        i, n = self.column.get(company_id), self.entry(available_at) - 1
        return float(self.size[n, i]) if i is not None and n >= 0 else float("nan")
