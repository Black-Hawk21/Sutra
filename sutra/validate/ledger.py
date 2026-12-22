"""The ledger (Section 20.1): every prediction, written before the outcome.

Each row holds the hash of the row before it, so changing or removing a row
breaks every later link. That alone cannot show that the LAST rows were cut
off, or that someone rebuilt the whole chain. For that, `anchor` writes the
newest hash to a file. Commit that file: git then vouches for the date."""
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .. import __version__, clock
from ..core.sutra_core import finite
from ..schemas import load_schema

GENESIS = "0" * 64
THRESHOLDS = ("router", "awareness", "crowd", "materiality", "gates")
_FIELDS = load_schema("handoff")["properties"]
CLASSES = set(_FIELDS["signal_class"]["enum"])
REASONS = set(_FIELDS["reasons"]["items"]["enum"])
CHANNELS = set(_FIELDS["channel"]["enum"])


class LedgerBroken(Exception):
    """The stored rows are not the rows that were written."""


class LedgerConflict(Exception):
    """A prediction id was used again with different content."""


@dataclass(frozen=True)
class Prediction:
    prediction_id: str
    decided_at: datetime
    event_id: str
    security_id: str | None        # None when nothing listed can be traded
    channel: str                   # CHAIN or TEXT
    signal_class: str
    reasons: tuple[str, ...]
    mean_bps: float | None         # None when no number could be computed, for
    sd_bps: float | None           # example when the manipulation guard fired
    half_life_d: float
    is_baseline: bool
    model_version: str
    record: dict                   # the full chain or claims, and all inputs

    def __post_init__(self):
        clock.aware(self.decided_at)
        object.__setattr__(self, "reasons", tuple(self.reasons))
        problems = []
        if self.signal_class not in CLASSES or self.channel not in CHANNELS:
            problems.append("unknown class or channel")
        if set(self.reasons) - REASONS:
            problems.append(f"unknown reasons {set(self.reasons) - REASONS}")
        if (self.signal_class == "FUNDAMENTAL") != (not self.reasons):
            problems.append("FUNDAMENTAL needs no reasons, every other class needs one")
        if (self.mean_bps is None) != (self.sd_bps is None):
            problems.append("give both mean_bps and sd_bps, or neither")
        if self.mean_bps is None and self.signal_class != "REJECT":
            problems.append("a prediction without a number must be REJECT")
        if not self.record or "ledger" in self.record:
            problems.append('record must hold the inputs, and "ledger" is reserved')
        if problems:
            raise ValueError(f"{self.prediction_id}: " + "; ".join(problems))
        if self.mean_bps is not None:
            finite(mean_bps=self.mean_bps, sd_bps=self.sd_bps)
            if self.sd_bps < 0:
                raise ValueError("sd_bps must not be negative")
        finite(half_life_d=self.half_life_d)
        if self.half_life_d <= 0:
            raise ValueError("half_life_d must be above zero")


def canonical(value):
    """One spelling per value. NaN is refused."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def row_hash(prev_hash, row):
    """sha256(prev_hash + row), over every column except the two hashes."""
    body = {k: v for k, v in row.items() if k not in ("prev_hash", "row_hash")}
    body["decided_at"] = clock.utc_text(body["decided_at"])
    return hashlib.sha256((prev_hash + canonical(body)).encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, db, config, now=clock.now):
        self.db, self.config, self.now = db, config, now

    def append(self, prediction):
        return self.append_all([prediction])[0]

    def append_all(self, predictions):
        """Writes the rows, all or none, and returns their hashes. Writing the
        same prediction again changes nothing, so a run can be repeated."""
        with self.db.transaction(lock="prediction"):
            head = self._head()
            known = self.db.query("SELECT 1 AS x FROM config_used "
                                  "WHERE config_sha256 = :sha", sha=self.config.sha256)
            if not known:
                self.db.insert("config_used", config_sha256=self.config.sha256,
                               body=self.config.body)
            hashes = []
            for p in predictions:
                row = self._to_row(p)
                old = self.db.query(self._SELECT + " WHERE prediction_id = :id",
                                    id=p.prediction_id)
                if old:
                    if _content(old[0]) != _content(row):
                        raise LedgerConflict(f"{p.prediction_id} is already in the "
                                             "ledger with different content")
                    hashes.append(old[0]["row_hash"])
                    continue
                row["prev_hash"], row["row_hash"] = head, row_hash(head, row)
                self.db.insert("prediction", **row)
                head = row["row_hash"]
                hashes.append(head)
        return hashes

    def read(self, as_of, prediction_id=None):
        """Predictions decided by as_of, oldest first."""
        sql = self._SELECT + " WHERE decided_at <= :as_of"
        params = {"as_of": clock.aware(as_of)}
        if prediction_id is not None:
            sql += " AND prediction_id = :id"
            params["id"] = prediction_id
        rows = self.db.query(sql + " ORDER BY decided_at, prediction_id", **params)
        return [self._from_row(row) for row in rows]

    def verify(self, anchors=None):
        """Recomputes every hash. Returns (number of rows, newest hash), or
        raises LedgerBroken. An integrity check, so it reads all rows."""
        rows = self.db.query(self._SELECT)
        after = {row["prev_hash"]: row for row in rows}
        head, count, seen = GENESIS, 0, {0: GENESIS}
        while head in after:
            row = after.pop(head)
            if row_hash(head, row) != row["row_hash"]:
                raise LedgerBroken(f"row {count + 1} ({row['prediction_id']}) was changed")
            head, count = row["row_hash"], count + 1
            seen[count] = head
        if count != len(rows):
            raise LedgerBroken(f"the chain stops after row {count}, but "
                               f"{len(rows)} rows exist: a row was removed or added")
        if anchors is not None:
            for line in Path(anchors).read_text(encoding="utf-8").splitlines():
                mark = json.loads(line)
                if seen.get(mark["rows"]) != mark["head"]:
                    raise LedgerBroken(f"the anchor of {mark['at']} does not match: rows "
                                       f"up to {mark['rows']} were cut off or rewritten")
        return count, head

    def anchor(self, path):
        """Checks the ledger, then adds its newest hash to an anchor file."""
        path = Path(path)
        count, head = self.verify(path if path.exists() else None)
        mark = {"rows": count, "head": head, "at": clock.utc_text(self.now())}
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(canonical(mark) + "\n")
        return mark

    # The cast returns the stored JSON text unchanged on both databases.
    _SELECT = ("SELECT prediction_id, decided_at, event_id, security_id, channel, "
               "signal_class, reasons, mean_bps, sd_bps, half_life_d, is_baseline, "
               "model_version, CAST(record AS TEXT) AS record, prev_hash, row_hash "
               "FROM prediction")

    def _head(self):
        rows = self.db.query("SELECT row_hash FROM prediction p WHERE NOT EXISTS "
                             "(SELECT 1 FROM prediction q WHERE q.prev_hash = p.row_hash)")
        if len(rows) > 1:
            raise LedgerBroken("the chain has more than one end")
        if not rows and self.db.query("SELECT 1 AS x FROM prediction LIMIT 1"):
            raise LedgerBroken("the chain has no end")
        return rows[0]["row_hash"] if rows else GENESIS

    def _to_row(self, p):
        recorded_at = self.now()
        if p.decided_at > recorded_at:
            raise ValueError(f"{p.prediction_id} is dated in the future")
        row = asdict(p)
        scored = p.mean_bps is not None
        # The columns are NOT NULL in the paper's design, so an unscored row
        # stores zeros and says so in its record. read() gives None back.
        row["mean_bps"] = float(p.mean_bps) if scored else 0.0
        row["sd_bps"] = float(p.sd_bps) if scored else 0.0
        row["half_life_d"] = float(p.half_life_d)
        row["reasons"] = canonical(list(p.reasons))
        row["record"] = canonical({**p.record, "ledger": {
            "recorded_at": clock.utc_text(recorded_at),
            "code_version": __version__,
            "config_sha256": self.config.sha256,
            "thresholds": {name: self.config[name] for name in THRESHOLDS},
            "scored": scored}})
        return row

    @staticmethod
    def _from_row(row):
        row = dict(row)
        row["record"] = json.loads(row["record"])
        row["reasons"] = json.loads(row["reasons"])
        row["decided_at"] = row["decided_at"].astimezone(clock.IST)
        if not row["record"]["ledger"]["scored"]:
            row["mean_bps"] = row["sd_bps"] = None
        return row


def _content(row):
    """What makes two rows the same prediction: all but the moment of writing
    and the place in the chain."""
    body = {k: v for k, v in row.items() if k not in ("prev_hash", "row_hash", "record")}
    body["decided_at"] = clock.utc_text(body["decided_at"])
    record = json.loads(row["record"])
    record["ledger"].pop("recorded_at")
    return canonical([body, record])
