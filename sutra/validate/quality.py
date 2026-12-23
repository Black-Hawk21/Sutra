"""The daily quality checks (Table 8, rule EXT-4). Each gives ok, alert or
waiting, with one line on what to do. Silence looks like calm, so a feed that
stops is as important as one that sends rubbish."""
from collections import Counter
from datetime import timedelta
from statistics import median

from .. import clock
from ..clean.market import history
from ..clean.run import documents
from ..connectors.text import UNKNOWN, is_listed

ENOUGH_DAYS = 10         # days of history before a daily count can be judged
ENOUGH_AUDITS = 20       # texts read twice before the masking audit can be judged


def run_checks(db, intake, version, as_of, now=clock.now):
    """Runs every check, stores the results and returns them."""
    clock.aware(as_of)
    results = [*_feeds(db, intake, as_of), _count(db, intake, as_of),
               *_text(db, intake, version, as_of), _refused(db, as_of), *_reading(db, as_of),
               *_masking(db, as_of),
               *_prices(db, intake, as_of)]
    moment = now()
    with db.transaction():
        for name, subject, status, detail in results:
            db.insert("quality_check", checked_at=moment, as_of=as_of, name=name,
                      subject=subject, status=status, detail=detail)
    return [dict(zip(("name", "subject", "status", "detail"), r)) for r in results]


def _feeds(db, intake, as_of):
    for feed, settings in intake["feeds"].items():
        gap = settings["max_gap_hours"]
        if not settings["licence"].strip():
            yield "feed", feed, "waiting", "off: no licence note in intake.yaml"
            continue
        if feed == "nse":
            last = db.query("SELECT MAX(available_at) AS t FROM nse_file "
                            "WHERE available_at <= :t", t=as_of)[0]["t"]
        else:
            last = db.query("SELECT MAX(fetched_at) AS t FROM raw_document "
                            "WHERE licence_tag = :f AND fetched_at <= :t", f=feed, t=as_of)[0]["t"]
        if last is None:
            yield "feed", feed, "waiting", "nothing received yet"
        elif gap and as_of - last > timedelta(hours=2 * gap):
            hours = (as_of - last).total_seconds() / 3600
            yield "feed", feed, "alert", f"silent for {hours:.0f} hours, expected every {gap:g}"
        else:
            yield "feed", feed, "ok", f"last new item {last.astimezone(clock.IST):%d %b %H:%M}"


def _count(db, intake, as_of):
    today = clock.ist_day(as_of)
    rows = db.query("SELECT CAST(available_at AS DATE) AS day, COUNT(*) AS n FROM raw_document "
                    "WHERE available_at <= :t AND available_at > :since "
                    "AND licence_tag <> 'companies' GROUP BY 1",
                    t=as_of, since=as_of - timedelta(days=31))
    counts = {r["day"]: r["n"] for r in rows}
    before = [counts.get(today - timedelta(days=d), 0) for d in range(1, 31)]
    n = counts.get(today, 0)
    if sum(c > 0 for c in before) < ENOUGH_DAYS:
        return "document_count", "all text", "waiting", f"{n} today, too little history to judge"
    usual = median(before)
    low, high = intake["quality"]["document_count"]
    status = "ok" if low * usual <= n <= high * usual else "alert"
    return "document_count", "all text", status, f"{n} today, {usual:g} on a usual day"


def _text(db, intake, version, as_of):
    docs = documents(db, version, as_of)
    waiting = sum("needs_translation" in d["quality_flags"] for d in docs)
    yield ("translation", "all text", "waiting" if waiting else "ok",
           f"{waiting} documents wait for a translator (none is connected yet)" if waiting
           else "nothing waits")
    unlisted = Counter(d["publisher"] for d in docs
                       if not is_listed(d["publisher"], intake["publishers"]))
    names = ", ".join(f"{name} ({n})" for name, n in unlisted.most_common(8) if name != UNKNOWN)
    parts = ([f"cannot prove anything until listed in intake.yaml: {names}"] if names else []) + (
        [f"{unlisted[UNKNOWN]} without a web address"] if unlisted[UNKNOWN] else [])
    yield ("publishers", "all text", "waiting" if parts else "ok",
           "; ".join(parts) or "all are listed")


def _refused(db, as_of):
    rows = db.query("SELECT reason, COUNT(*) AS n FROM quarantine WHERE received_at <= :t "
                    "AND received_at > :since GROUP BY reason ORDER BY n DESC, reason",
                    t=as_of, since=as_of - timedelta(days=1))
    detail = "; ".join(f"{r['n']} x {r['reason']}" for r in rows[:5])
    return ("refused", "last 24 hours", "alert" if rows else "ok", detail or "nothing refused")


def _reading(db, as_of):
    """Is the AI still quoting what is really there? A sudden change usually means
    that the model behind the name has changed."""
    row = db.query("SELECT COALESCE(SUM(facts), 0) AS good, COALESCE(SUM(facts_dropped), 0) AS bad "
                   "FROM (SELECT read_at, facts, facts_dropped FROM event_reading UNION ALL "
                   "SELECT read_at, claims, dropped FROM claim_reading UNION ALL "
                   "SELECT read_at, found, dropped FROM graph_reading) r "
                   "WHERE read_at <= :t AND read_at > :since", t=as_of, since=as_of - timedelta(days=7))[0]
    total = row["good"] + row["bad"]
    if total:
        share = row["bad"] / total
        yield ("quotes", "last 7 days", "alert" if share > 0.10 else "ok",
               f"{share:.0%} of {total} facts were dropped: their quote is not in the text")


def _masking(db, as_of):
    """Rule TXT-6: does the model read a text differently when it knows the company?"""
    rows = db.query("SELECT claims_plain, claims_same, lean_shift FROM mask_audit WHERE read_at <= :t "
                    "AND read_at > :since AND claims_plain > 0", t=as_of, since=as_of - timedelta(days=90))
    if not rows:
        return
    same = sum(r["claims_same"] for r in rows) / sum(r["claims_plain"] for r in rows)
    shift = sum(r["lean_shift"] for r in rows) / len(rows)
    detail = (f"{len(rows)} texts read twice. {same:.0%} of claims were found again with names, dates and "
              f"prices hidden, and the tone moved by {shift:+.2f} on a scale of -2 to 2")
    if len(rows) < ENOUGH_AUDITS:
        yield "masking", "last 90 days", "waiting", detail + ". Too few to judge"
    else:
        yield "masking", "last 90 days", "alert" if same < 0.6 or abs(shift) > 0.3 else "ok", detail


def _prices(db, intake, as_of):
    last = db.query("SELECT MAX(day) AS day FROM price_day WHERE available_at <= :t",
                    t=as_of)[0]["day"]
    if last is None:
        return
    limit = intake["quality"]["price_move"]
    # A quick look at the printed prices finds the few that need a closer one. By
    # company, because a split can give the share a new ISIN.
    jumps = db.query(
        "SELECT DISTINCT p.issuer_id FROM (SELECT s.issuer_id, q.day, q.close, "
        "LAG(q.close) OVER (PARTITION BY s.issuer_id ORDER BY q.day, q.available_at) AS before "
        "FROM price_day q JOIN security s ON s.security_id = q.security_id "
        "WHERE q.available_at <= :t AND q.day > :since) p "
        "WHERE p.day = :d AND ABS(p.close / p.before - 1) > :limit ORDER BY p.issuer_id",
        t=as_of, since=last - timedelta(days=30), d=last, limit=limit)
    bad = 0
    for row in jumps:
        days = history(db, row["issuer_id"], as_of)
        change = days[-1]["change"]
        if days[-1]["day"] == last and change is not None and abs(change) > limit:
            bad += 1
            yield ("price_move", row["issuer_id"], "alert", f"{change:+.0%} on {last} and no "
                   "corporate action explains it. Check before use")
    if not bad:
        yield "price_move", "all shares", "ok", f"no unexplained move above {limit:.0%} on {last}"
    missing = db.query(
        "SELECT s.symbol FROM security s WHERE s.exchange = 'NSE' AND s.issuer_id IN "
        "(SELECT entity_id FROM entity_alias WHERE known_from <= :t) "
        "AND NOT EXISTS (SELECT 1 FROM price_day p JOIN security q "
        "ON q.security_id = p.security_id WHERE q.issuer_id = s.issuer_id AND p.day = :d "
        "AND p.available_at <= :t) GROUP BY s.symbol ORDER BY s.symbol", t=as_of, d=last)
    names = [r["symbol"] for r in missing]
    yield ("missing_price", "our companies", "alert" if names else "ok",
           f"no price on {last}: {', '.join(names[:10])}{' ...' if len(names) > 10 else ''}"
           if names else f"all have a price on {last}")
