"""Time rules shared by every module. All stored times carry a zone."""
from datetime import date, datetime, time, timedelta, timezone

# India has no daylight saving, so a fixed offset is exact and needs no
# time zone database.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def now():
    return datetime.now(timezone.utc)


def aware(moment):
    """Refuses a time without a zone. A 5.5 hour error is a look-ahead leak."""
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise ValueError(f"need a datetime with a time zone, got {moment!r}")
    return moment


def utc_text(moment):
    """One fixed spelling per instant, for hashing."""
    return aware(moment).astimezone(timezone.utc).isoformat(timespec="microseconds")


def ist_day(moment):
    return aware(moment).astimezone(IST).date()


def cutoff(day: date, config):
    """The moment the information set for `day` is frozen (Section 4.3)."""
    return datetime.combine(day, time.fromisoformat(config["clock"]["cutoff_ist"]), IST)
