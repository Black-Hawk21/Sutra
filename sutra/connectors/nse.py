"""Structured data from NSE (the only structured source). Reads files you have
the right to use; it never downloads anything.

The kind of file is recognised from its columns, not its name, and the date is
taken from inside. NSE has been seen to serve the last session's file for a
holiday, so a file name proves nothing."""
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .. import clock
from .text import check_feed

# Our name for a column, then the names used in NSE's files and JSON. A licensed
# feed with other names needs one more word here and nothing else.
COLUMNS = {
    "isin": ["ISIN", "ISIN NUMBER", "ISIN Code"],
    "symbol": ["TckrSymb", "SYMBOL"],
    "name": ["FinInstrmNm", "NAME OF COMPANY", "COMPANY NAME", "comp"],
    "series": ["SctySrs", "SERIES"],
    "day": ["TradDt", "DATE1", "TIMESTAMP"],
    "open": ["OpnPric", "OPEN_PRICE", "OPEN"],
    "high": ["HghPric", "HIGH_PRICE", "HIGH"],
    "low": ["LwPric", "LOW_PRICE", "LOW"],
    "close": ["ClsPric", "CLOSE_PRICE", "CLOSE"],
    "volume": ["TtlTradgVol", "TTL_TRD_QNTY", "TOTTRDQTY"],
    "value": ["TtlTrfVal", "TOTTRDVAL"],
    "value_lakh": ["TURNOVER_LACS"],
    "purpose": ["PURPOSE", "subject"],
    "ex_date": ["EX-DATE", "exDate"],
    "listed": ["DATE OF LISTING"],
    "industry": ["Industry"],
}
LOOKUP = {re.sub(r"[^a-z0-9]", "", name.lower()): ours
          for ours, names in COLUMNS.items() for name in names}
SHARE_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ"}      # shares, not bonds or funds
SUFFIXES = {".csv", ".json", ".zip"}


class BadFile(ValueError):
    pass


@dataclass(frozen=True)
class Action:
    kind: str
    share_factor: float          # price after = price before x this
    cash_inr: float


def read_rows(path):
    """(kind, rows with our column names)."""
    path, raw = Path(path), Path(path).read_bytes()
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            inside = [n for n in archive.namelist() if n.lower().endswith((".csv", ".json"))]
            if len(inside) != 1:
                raise BadFile(f"{path.name}: expected one file inside, found {len(inside)}")
            path, raw = Path(inside[0]), archive.read(inside[0])
    text = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".json":
        rows = json.loads(text)
        rows = rows.get("data", []) if isinstance(rows, dict) else rows
    else:
        rows = list(csv.DictReader(io.StringIO(text)))
    rows = [{LOOKUP[key]: str(v).strip() for k, v in row.items() if k and v is not None
             for key in [re.sub(r"[^a-z0-9]", "", k.lower())] if key in LOOKUP} for row in rows]
    if not rows:
        raise BadFile(f"{path.name}: no rows")
    has = set(rows[0])
    for kind, needs in (("prices", {"symbol", "series", "day", "open", "high", "low", "close",
                                    "volume"}),
                        ("actions", {"symbol", "purpose", "ex_date"}),
                        ("securities", {"symbol", "isin", "name", "listed"}),
                        ("index", {"symbol", "isin", "industry"})):
        if needs <= has:
            return kind, rows
    raise BadFile(f"{path.name}: not a known NSE file. Columns understood: {sorted(has)}")


def read_day(text):
    for form in ("%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            pass
    raise BadFile(f"cannot read the date {text!r}")


def read_action(purpose):
    """What a corporate action does to one share. "Bonus 3:1" gives three new
    shares for each one held, so the price becomes a quarter."""
    if re.search(r"preference|debenture|ncrps|\bncds?\b|warrant", purpose, re.IGNORECASE):
        return Action("other", 1.0, 0.0)         # a bonus of something other than shares
    rupees = r"\s+(?:rs|re|₹)?\.?\s*([\d.]+)"
    split = re.search(rf"(?:split|sub-?division|consolidation).*?from{rupees}.*?\bto{rupees}",
                      purpose, re.IGNORECASE)
    bonus = re.search(r"\bbonus\b\D*(\d+)\s*:\s*(\d+)", purpose, re.IGNORECASE)
    cash = sum(float(x) for x in re.findall(
        r"(?:rs|re|₹)\.?\s*([\d.]*\d)\s*(?:/-)?\s*per\s+(?:share|sh)", purpose, re.IGNORECASE)
        ) if re.search("dividend", purpose, re.IGNORECASE) and not split else 0.0
    factor = 1.0
    if split:
        factor *= float(split[2]) / float(split[1])
    if bonus:
        new, held = int(bonus[1]), int(bonus[2])
        factor *= held / (new + held)
    kind = "split" if split else "bonus" if bonus else "dividend" if cash else "other"
    if not 0 < factor:
        raise BadFile(f"cannot read {purpose!r}")
    return Action(kind, factor, cash)


class NseIntake:
    def __init__(self, db, intake, now=clock.now):
        self.db, self.intake, self.now = db, intake, now

    def add_folder(self, folder, backfill=False):
        """Reads each new file. Returns {file name: counts or problem}."""
        check_feed(self.intake, "nse")
        done = {}
        order = {"securities": 0, "index": 1, "actions": 2, "prices": 3}
        waiting = []
        for path in sorted(Path(folder).rglob("*")):
            if path.suffix.lower() in SUFFIXES and path.is_file():
                try:
                    waiting.append((order[read_rows(path)[0]], str(path), path))
                except (BadFile, ValueError) as problem:
                    done[path.name] = str(problem)
        for _, _, path in sorted(waiting):               # companies before their prices
            try:
                done[path.name] = self.add_file(path, backfill)
            except BadFile as problem:
                done[path.name] = str(problem)
        return done

    def add_file(self, path, backfill=False):
        """All rows of a file, or none. A file already read is skipped."""
        lag = check_feed(self.intake, "nse")["backfill_lag_hours"]
        path = Path(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if self.db.query("SELECT 1 AS x FROM nse_file WHERE sha256 = :h", h=digest):
            return Counter(seen_before=1)
        kind, rows = read_rows(path)
        moment, count = self.now(), Counter(rows=len(rows), new=0, unknown=0)
        days = {read_day(r["day"]) for r in rows} if kind == "prices" else set()
        if len(days) > 1:
            raise BadFile(f"{path.name}: holds more than one day")
        day = max(days) if days else self._name_day(path, moment)
        if days and day > clock.ist_day(moment):
            raise BadFile(f"{path.name}: holds prices from the future, {day}")

        def known(when, hours=lag):                       # when we could have had it
            return min(datetime.combine(when, time(), clock.IST) + timedelta(hours=hours),
                       moment) if backfill else moment

        index = re.sub(r"^ind_|_?list$", "", path.stem.lower())
        index = re.sub(r"[-_]?20\d\d-?[01]\d-?[0-3]\d[-_]?", "", index).removesuffix("list")
        if kind == "index" and self.db.query(
                "SELECT 1 AS x FROM index_member WHERE index_name = :i AND day = :d LIMIT 1",
                i=index, d=day):
            raise BadFile(f"{path.name}: a list of {index} for {day} is already stored")
        with self.db.transaction():
            for row in rows:
                if row.get("series", "EQ").upper() not in SHARE_SERIES:
                    count["not_shares"] += 1
                    continue
                row["index"] = index
                count[getattr(self, "_" + kind)(row, day, known, moment)] += 1
            self.db.insert("nse_file", sha256=digest, name=path.name, kind=kind, day=day,
                           rows_read=len(rows), rows_new=count["new"],
                           rows_unknown=count["unknown"], available_at=known(day))
        return count

    @staticmethod
    def _name_day(path, moment):
        """Lists carry no date inside, so the file name may give one."""
        found = re.search(r"(20\d\d)-?([01]\d)-?([0-3]\d)", path.name)
        return date(*map(int, found.groups())) if found else clock.ist_day(moment)

    def _security(self, row, day=None):
        """By ISIN. By ticker only when the file has no ISIN, or when a split
        gave the same share a new ISIN."""
        if row.get("isin"):
            found = self.db.query("SELECT security_id, issuer_id FROM security "
                                  "WHERE security_id = :id", id=row["isin"])
            if found:
                return found[0]["security_id"]
        same = self.db.query("SELECT security_id, issuer_id, listed_from FROM security "
                             "WHERE symbol = :s AND exchange = 'NSE' "
                             "ORDER BY listed_from DESC, security_id DESC", s=row["symbol"])
        if not same:
            return None
        if not row.get("isin"):
            return same[0]["security_id"]
        self.db.insert("security", security_id=row["isin"], issuer_id=same[0]["issuer_id"],
                       symbol=row["symbol"], exchange="NSE",
                       listed_from=day or same[0]["listed_from"], shortable=False)
        return row["isin"]

    def _prices(self, row, day, known, moment):
        security = self._security(row, day)
        if security is None:
            return "unknown"
        value = (float(row["value"]) if row.get("value") else
                 float(row["value_lakh"]) * 1e5 if row.get("value_lakh") else 0.0)
        new = dict(open=float(row["open"]), high=float(row["high"]), low=float(row["low"]),
                   close=float(row["close"]), volume=int(float(row["volume"])), value_inr=value)
        if not 0 < new["low"] <= min(new["open"], new["close"]) <= max(
                new["open"], new["close"]) <= new["high"]:
            item = f"{row['symbol']} {row['series']} {day} {new}"
            item_id = hashlib.sha256(item.encode()).hexdigest()
            if not self.db.query("SELECT 1 AS x FROM quarantine WHERE item_id = :i", i=item_id):
                self.db.insert("quarantine", item_id=item_id, feed="nse", received_at=moment,
                               reason="prices do not fit together", item=item)
            return "refused"
        old = self.db.query("SELECT open, high, low, close, volume, value_inr FROM price_day "
                            "WHERE security_id = :id AND day = :d AND series = :s "
                            "ORDER BY available_at DESC LIMIT 1", id=security, d=day,
                            s=row["series"])
        # One of NSE's files rounds the traded value to a thousand rupees.
        same = old and all(abs(old[0][k] - v) <= (1000 if k == "value_inr" else 1e-9)
                           for k, v in new.items())
        if same:
            return "same"
        # A corrected price is a new row, dated when we learned of it.
        self.db.insert("price_day", security_id=security, day=day, series=row["series"], **new,
                       available_at=moment if old else known(day))
        return "corrected" if old else "new"

    def _actions(self, row, day, known, moment):
        security = self._security(row)
        if security is None:
            return "unknown"
        if row["ex_date"] in ("", "-"):
            return "no_date"
        ex_date = read_day(row["ex_date"])
        if self.db.query("SELECT 1 AS x FROM corporate_action WHERE security_id = :id AND "
                         "ex_date = :d AND purpose = :p", id=security, d=ex_date,
                         p=row["purpose"]):
            return "same"
        action = read_action(row["purpose"])
        self.db.insert("corporate_action", security_id=security, ex_date=ex_date,
                       purpose=row["purpose"], kind=action.kind,
                       share_factor=action.share_factor, cash_inr=action.cash_inr,
                       # Old files do not say when it was announced. The ex-date is safe.
                       available_at=known(ex_date, hours=0))
        return "new"

    def _securities(self, row, day, known, moment):
        if self.db.query("SELECT 1 AS x FROM security WHERE security_id = :id",
                         id=row["isin"]):
            return "same"
        if self.db.query("SELECT 1 AS x FROM security WHERE symbol = :s AND exchange = 'NSE'",
                         s=row["symbol"]):
            self._security(row, day)                      # a new ISIN for a known share
            return "new"
        company = f"company:{row['isin'].lower()}"
        if not self.db.query("SELECT 1 AS x FROM entity WHERE entity_id = :id", id=company):
            self.db.insert("entity", entity_id=company, kind="company", canonical=row["name"])
        self.db.insert("security", security_id=row["isin"], issuer_id=company,
                       symbol=row["symbol"], exchange="NSE",
                       listed_from=read_day(row["listed"]), shortable=False)
        return "new"

    def _index(self, row, day, known, moment):
        security = self._security(row, day)
        if security is None:
            return "unknown"
        self.db.insert("index_member", index_name=row["index"], day=day,
                       security_id=security, available_at=known(day))
        return "new"
