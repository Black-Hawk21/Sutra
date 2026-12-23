"""The belief ledger (Section 8.4): what a well informed reader expected yesterday,
and what a new claim changed. Rows are only added.

One belief is about one topic of one company in one period, such as "revenue,
growth" in FY2027-Q2. Different units and different parts never mix."""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .. import clock
from ..core.text_core import belief_update, source_noise
from .claims import ANY, BESIDE, TORN
from .lists import GROWTH, LEVEL, OFFICIAL, POINTS, unit_of
from .periods import ends, following, shift, starts
from .sources import record

TICK = timedelta(microseconds=1)
LOOK_AHEAD = {"FY-Q": 4, "-": 3, "FY": 2, "CY": 2}      # periods to expect: quarters, months, years


@dataclass(frozen=True)
class Belief:
    company_id: str
    topic: str
    period: str
    aspect: str
    as_of: datetime
    mean: float
    variance: float
    origin: str                     # of its newest row


@dataclass(frozen=True)
class Effect:
    kind: str                       # moved, opened, held, attention or none
    reason: str
    revision: float | None = None   # in the claim's own unit
    surprise: float | None = None


@dataclass
class Ledger:
    """Reads and writes the beliefs of one database."""
    db: object
    lists: object
    config: object
    now: object = clock.now
    limits: dict = field(init=False)
    _looked: dict = field(init=False, default_factory=dict)

    def __post_init__(self):
        self.limits = self.config["beliefs"]

    def current(self, company_id, topic, period, as_of):
        """The belief just before as_of, grown less sure since it was last touched,
        or None."""
        rows = self.db.query(
            "SELECT * FROM belief WHERE company_id = :c AND topic = :p AND period = :q "
            "AND as_of <= :t ORDER BY as_of DESC LIMIT 1", c=company_id, p=topic, q=period,
            t=clock.aware(as_of))
        if not rows:
            return None
        row = rows[0]
        days = max(0.0, (as_of - row["as_of"]).total_seconds() / 86400)
        start = self._spread(topic, "start", row["mean"]) ** 2
        # Old knowledge fades until it is worth no more than a fresh start.
        grown = row["variance"] + self.limits["drift_per_day"] * start * days
        variance = max(row["variance"], min(grown, start))
        if days > self.limits["max_age_days"]:
            variance = max(variance, start)
        return Belief(company_id, topic, period, row["aspect"], row["as_of"], row["mean"], variance,
                      row["origin"])

    def expect(self, company_id, as_of):
        """Rule TXT-5: writes down what the company's own history leads us to expect
        next, BEFORE a text about it is read. A new figure renews what the trend says,
        unless a claim about that period has already been used. Returns how many rows
        were added."""
        used = self.db.query("SELECT COUNT(*) AS n FROM belief WHERE company_id = :c AND as_of <= :t "
                             "AND cause_claim IS NOT NULL", c=company_id, t=clock.aware(as_of))[0]["n"]
        state = used, clock.ist_day(as_of)
        if self._looked.get(company_id) == state:         # nothing new since the last text
            return 0
        self._looked[company_id] = state
        added = 0
        for topic, aspect, shape, history in self._reported(company_id, as_of):
            period = max(history, key=ends)
            for step in range(1, LOOK_AHEAD.get(shape, 0) + 1):
                period = following(period)
                known = self.current(company_id, topic, period, as_of)
                if known and known.origin != "expected":
                    continue
                mean, sd, how = trend(history, period, unit_of(topic),
                                      lambda m, topic=topic: self._spread(topic, "start", m))
                if known and abs(known.mean - mean) <= self._spread(topic, "exact", mean):
                    continue
                self._write(company_id, topic, period, as_of, aspect, mean, step * sd ** 2, "expected", how)
                added += 1
        return added

    def apply(self, claim_id, claim, doc):
        """What one claim does to the belief it is about."""
        why_not = self._refused(claim, doc)
        if why_not:
            return why_not
        when, key = doc["available_at"], (claim.company_id, claim.topic, claim.period)
        used = self._used(claim, doc, key)
        if used:
            return Effect("none", used)
        noise = self.noise(claim, doc["publisher"], doc["source_tier"], when)
        if noise == float("inf"):
            return Effect("none", "SOURCE_UNPROVEN")
        before = self.current(*key, self._after(key, when))
        wide = min(noise, self._spread(claim.topic, "start", claim.value) ** 2)
        # Section 8.4 ranks what people expect: analysts' consensus, then the company's own
        # guidance, then past figures. The better kind replaces the poorer one. An average
        # of the two is what nobody expects.
        if claim.speaker_kind == "consensus" and claim.unit != LEVEL:
            self._write(*key, when, claim.aspect, claim.value, wide, "consensus", "", cause=claim_id)
            return Effect("opened", "SETS_EXPECTATION")
        if claim.modality == "guidance" and before and before.origin == "expected":
            moved = claim.value - before.mean
            surprise = moved / (before.variance + noise) ** 0.5
            self._write(*key, when, claim.aspect, claim.value, wide, "claim", "", moved, surprise, claim_id)
            return Effect("moved", "", moved, surprise)
        if before is None and claim.unit != LEVEL:
            # Nothing was expected, so nobody can say whether this is good or bad.
            self._write(*key, when, claim.aspect, claim.value, noise, "opened", "", cause=claim_id)
            return Effect("opened", "NO_EXPECTATION")
        mean, variance = (before.mean, before.variance) if before else (0.0, self._spread(claim.topic, "start", 0) ** 2)
        if abs(mean) < 0.1 * abs(claim.value):      # "from no debt to Rs 500 crore": a share of nothing is nothing
            variance = max(variance, self._spread(claim.topic, "start", claim.value) ** 2)
        after, left, surprise = belief_update(mean, variance, claim.value, noise)
        self._write(*key, when, claim.aspect, after, left, "claim", "", after - mean, surprise, claim_id)
        return Effect("moved", "", after - mean, surprise)

    def noise(self, claim, outlet, tier, as_of):
        """r in equation 10. An official document that states the figure itself is
        exact. Everything else is as good as the record of who says it, and of who
        prints it: two doubtful links in a row are worse than one."""
        marks = set(claim.marks)
        exact = claim.modality == "fact" and tier in OFFICIAL and "scanned" not in marks
        sd = self._spread(claim.topic, "exact" if exact else "noise", claim.value)
        said = record(self.db, self.lists, self.config, claim.speaker_key, claim.speaker_kind,
                      claim.modality, as_of)
        edge = max(0.0, 2 * said.reliability - 1)
        if claim.speaker_key != f"outlet:{outlet}":
            printed = record(self.db, self.lists, self.config, f"outlet:{outlet}", tier, "fact", as_of)
            edge *= max(0.0, 2 * printed.reliability - 1)
        extra = self.lists.extra
        more = (extra.get(claim.modality, 1.0) * (extra["interest"] if "interest" in marks else 1.0)
                * (extra["scanned"] if "scanned" in marks else 1.0))
        return source_noise(max(sd ** 2 * more, 1e-12), (1 + edge) / 2) + claim.half_range ** 2

    # ---------- the rules on what may move a belief ----------
    def _refused(self, claim, doc):
        if claim.modality == "joke":
            return Effect("attention", "JOKE")                              # TXT-3
        if not self.lists.believed(claim.aspect):
            return Effect("attention", "VIEW_OF_THE_SHARE")
        if doc["source_tier"] == "social" and claim.basis == "none":
            return Effect("attention", "NO_REASON_GIVEN")                   # TXT-3
        if claim.modality == "rumour":
            return Effect("held", "RUMOUR")
        if BESIDE in claim.marks and not self.lists.body["use_expectations_quoted_beside_the_result"]:
            return Effect("none", "EXPECTATION_QUOTED_WITH_THE_RESULT")     # TXT-5
        if claim.period is None:
            return Effect("none", "PERIOD_UNCLEAR")
        if TORN in claim.marks:
            return Effect("none", "TWO_FIGURES")
        return None

    def _used(self, claim, doc, key):
        """Rule TXT-4: each origin once. Two papers that quote the same analyst with
        the same figure are one origin as well."""
        rows = self.db.query(
            "SELECT c.origin_id, c.speaker_key, c.speaker_kind, c.value, c.modality, c.marks FROM claim c JOIN belief b ON b.cause_claim = c.claim_id "
            "WHERE b.company_id = :c AND b.topic = :p AND b.period = :q", c=key[0], p=key[1], q=key[2])
        if claim.modality != "fact" and claim.unit != LEVEL and claim.period != ANY and any(
                r["modality"] == "fact" for r in rows):
            return "RESULT_ALREADY_KNOWN"
        if BESIDE in claim.marks and any(r["speaker_kind"] == "consensus" for r in rows):
            return "EXPECTATION_KNOWN_EARLIER"
        # An expectation printed beside a result does not use up the result.
        rows = [r for r in rows if BESIDE not in r["marks"] or BESIDE in claim.marks]
        if any(r["origin_id"] == doc["origin_id"] for r in rows):
            return "ORIGIN_ALREADY_USED"
        near = self._spread(claim.topic, "exact", claim.value)
        if any(r["speaker_key"] == claim.speaker_key and abs(r["value"] - claim.value) <= near for r in rows):
            return "SAID_BEFORE"
        return ""

    # ---------- helpers ----------
    def _spread(self, topic, name, mean):
        return self.lists.spread(topic, name, mean, self.limits["rubric_noise"])

    def _after(self, key, when):
        """A text that was read late joins at the end. The order of updates hardly
        matters, but history must not be rewritten."""
        rows = self.db.query("SELECT MAX(as_of) AS t FROM belief WHERE company_id = :c AND topic = :p "
                             "AND period = :q", c=key[0], p=key[1], q=key[2])
        return max(when, rows[0]["t"] + TICK) if rows[0]["t"] else when

    def _write(self, company_id, topic, period, when, aspect, mean, variance, origin, detail,
               revision=None, surprise=None, cause=None):
        self.db.insert("belief", company_id=company_id, topic=topic, period=period,
                       as_of=self._after((company_id, topic, period), when), aspect=aspect, mean=mean,
                       variance=variance, origin=origin, revision=revision, surprise=surprise,
                       cause_claim=cause, detail=detail, stored_at=self.now())

    def _reported(self, company_id, as_of):
        """(topic, aspect, kind of period, {period: figure}) of everything that was reported as a fact
        for periods that are over, as believed at as_of."""
        rows = self.db.query(
            "SELECT b.topic, b.aspect, b.period, b.mean, b.as_of FROM belief b WHERE b.company_id = :c "
            "AND b.as_of <= :t AND b.period <> :any AND EXISTS (SELECT 1 FROM belief f JOIN claim k "
            "ON k.claim_id = f.cause_claim WHERE f.company_id = b.company_id AND f.topic = b.topic "
            "AND f.period = b.period AND f.as_of <= :t AND k.modality = 'fact') ORDER BY b.topic, b.as_of",
            c=company_id, t=clock.aware(as_of), any=ANY)
        topics, today = {}, clock.ist_day(as_of)
        for row in rows:
            if ends(row["period"]) <= today:
                shape = re.sub(r"\d", "", row["period"])           # quarters, months and years apart
                topics.setdefault((row["topic"], row["aspect"], shape), {})[row["period"]] = row["mean"]
        return [(*key, history) for key, history in topics.items()]


def trend(history, period, unit, start_sd):
    """The simple trend and season model on reported figures: the same period last
    year, moved by the average change over a year. Without last year's figure, the
    latest one. Returns (mean, standard deviation, how)."""
    sizes = unit not in (GROWTH, POINTS, LEVEL, "percent")

    def guess(known, wanted):
        """What the figures before a period lead to."""
        known = {p: v for p, v in known.items() if ends(p) <= starts(wanted)}
        if not known:
            return None
        base = known.get(shift(wanted, -1))
        latest = known[max(known, key=ends)]
        if base is None or unit in (GROWTH, POINTS):      # growth already compares with last year
            recent = [known[p] for p in sorted(known, key=ends)[-4:]]
            return sum(recent) / len(recent) if unit in (GROWTH, POINTS, LEVEL) else latest
        pairs = [(known[shift(p, -1)], v) for p, v in sorted(known.items(), key=lambda x: ends(x[0]))
                 if shift(p, -1) in known][-4:]
        if not pairs:
            return base
        if sizes and all(a > 0 and b > 0 for a, b in pairs) and base > 0:
            return base * sum(b / a for a, b in pairs) / len(pairs)
        return base + sum(b - a for a, b in pairs) / len(pairs)

    mean = guess(history, period)
    misses = [history[p] - g for p in history if (g := guess(history, p)) is not None]
    sd = start_sd(mean)
    if len(misses) >= 3:                                  # its own record, never below half the usual
        sd = max((sum(m * m for m in misses) / len(misses)) ** 0.5, sd / 2)
    return mean, max(sd, 1e-9), f"trend of {len(history)} reported figures"


