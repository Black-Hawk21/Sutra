"""Prices as they were known at one moment, adjusted for splits, bonuses and
dividends (Section 6.4). The stored prices are never changed."""
from .. import clock


def history(db, company_id, as_of):
    """One row per trading day for a company, oldest first: the prices as printed,
    and adj_close, which can be compared across the whole period.

    A split can give a share a new ISIN, so the rows are joined by company. When
    two of its securities traded on one day, the more traded one is used."""
    clock.aware(as_of)
    rows = db.query(
        "SELECT p.* FROM price_day p JOIN security s ON s.security_id = p.security_id "
        "WHERE s.issuer_id = :c AND s.exchange = 'NSE' AND p.available_at <= :t "
        "AND p.day <= CAST(:t AS DATE) "
        "ORDER BY p.day, p.security_id, p.series, p.available_at", c=company_id, t=as_of)
    latest = {(r["day"], r["security_id"], r["series"]): r for r in rows}     # last correction
    days = {}
    for row in latest.values():
        if row["day"] not in days or row["value_inr"] > days[row["day"]]["value_inr"]:
            days[row["day"]] = row
    days = [days[d] for d in sorted(days)]
    price, shares, waiting = 1.0, 1.0, _actions(db, company_id, as_of)
    for i in range(len(days) - 1, -1, -1):
        row = days[i]
        while waiting and waiting[-1]["ex_date"] > row["day"]:
            action = waiting.pop()
            cash = action["cash_inr"] / row["close"] if action["cash_inr"] else 0.0
            price *= action["share_factor"] * max(1 - cash, 1e-9)
            shares *= action["share_factor"]
        row["adj_close"] = row["close"] * price
        row["adj_volume"] = row["volume"] / shares
    for before, row in zip([None, *days], days):
        row["change"] = row["adj_close"] / before["adj_close"] - 1 if before else None
        # The paper asks for circuit days. NSE's price bands are not in this file,
        # so this marks days that opened and closed at one price near a band.
        row["one_price"] = row["high"] == row["low"] and before is not None and any(
            abs(abs(row["change"]) - band) < 0.0015 for band in (.02, .05, .10, .20))
    return days


def _actions(db, company_id, as_of):
    """Known actions, by ex-date. The same action can be listed under the old and
    the new ISIN of a share, and must count once."""
    rows = db.query(
        "SELECT a.ex_date, a.purpose, a.share_factor, a.cash_inr FROM corporate_action a "
        "JOIN security s ON s.security_id = a.security_id WHERE s.issuer_id = :c "
        "AND a.available_at <= :t GROUP BY a.ex_date, a.purpose, a.share_factor, a.cash_inr "
        "ORDER BY a.ex_date, a.share_factor DESC, a.purpose", c=company_id, t=as_of)
    return [r for r in rows if r["ex_date"] <= clock.ist_day(as_of)]


def members(db, index_name, as_of):
    """Securities in an index, from the newest list known at as_of. Companies
    that were removed later, or delisted, are still there for old dates."""
    return [r["security_id"] for r in db.query(
        "SELECT security_id FROM index_member WHERE index_name = :i AND available_at <= :t "
        "AND day = (SELECT MAX(day) FROM index_member WHERE index_name = :i "
        "AND available_at <= :t AND day <= CAST(:t AS DATE)) ORDER BY security_id",
        i=index_name, t=clock.aware(as_of))]


def traded_value(days, window=20):
    """Median rupees traded a day over the last days: is it liquid enough?"""
    values = sorted(d["value_inr"] for d in days[-window:])
    return values[len(values) // 2] if values else 0.0
