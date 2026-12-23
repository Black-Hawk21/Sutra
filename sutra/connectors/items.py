"""Turns anything that holds text into the same simple item: JSON of any shape,
a scraped page, a CSV table, or plain text. Nothing here is trusted or judged."""
import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from .. import clock
from .pdf import CannotRead, read_pdf

# Field names seen in news APIs, scrapers and exports, best first. Compared
# without case, spaces or underscores.
BODY = ["articlebody", "body", "bodytext", "fulltext", "maintext", "html", "content",
        "text", "article", "story", "selftext", "transcript"]
SHORT = ["description", "summary", "snippet", "abstract", "trailtext"]   # not the full text
TITLE = ["title", "headline", "webtitle", "heading", "subject"]
URL = ["url", "link", "weburl", "permalink", "articleurl", "sourceurl", "canonicalurl"]
PUBLISHED = ["publishedat", "published", "publisheddate", "publicationdate", "pubdate",
             "datepublished", "webpublicationdate", "createdat", "created", "createdutc",
             "seendate", "datetime", "timestamp", "date", "time"]
HEADINGS = ("url", "published", "title", "source", "lang")
PUBLISHER = ["publisher", "source", "sourcename", "domain", "site", "outlet"]
LANG = ["lang", "language", "languagecode"]
SUFFIXES = {".json", ".jsonl", ".ndjson", ".csv", ".html", ".htm", ".txt", ".md", ".pdf"}
ABOUT = ".about"       # "filing.pdf.about" says where filing.pdf came from


@dataclass(frozen=True)
class Item:
    body: str
    title: str | None = None
    url: str | None = None
    published: str | int | float | None = None     # as the source wrote it
    publisher: str | None = None
    lang: str | None = None
    partial: bool = False                           # only a summary was given
    scanned: bool = False                           # read from a picture


class NoText(ValueError):
    """There is nothing here to read."""


def read_file(path):
    """Yields an Item, or a NoText error, for each text in a file."""
    path = Path(path)
    if path.suffix.lower() not in SUFFIXES:
        yield NoText(f"{path.suffix or 'this'} files are not supported yet. "
                     "Send the text itself")
        return
    if path.suffix.lower() == ".pdf":
        yield _filing(path)
        return
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    yield from read_text(text, path.suffix.lower())


def _filing(path):
    """A PDF cannot say who published it. A small text file beside it can, with the
    same heading lines as a typed text."""
    beside = path.with_name(path.name + ABOUT)
    fields = {}
    if beside.exists():
        for line in beside.read_text(encoding="utf-8-sig", errors="replace").split("\n"):
            key, colon, value = line.partition(":")
            if colon and key.strip().lower() in HEADINGS:
                fields[key.strip().lower()] = value.strip()
    try:
        text, scanned, cut = read_pdf(path)
    except CannotRead as problem:
        return NoText(f"{path.name}: {problem}")
    return Item(text, fields.get("title"), fields.get("url"), fields.get("published"), fields.get("source"),
                fields.get("lang"), partial=cut, scanned=scanned)


def read_text(text, suffix=".txt"):
    try:
        if suffix == ".json":
            yield from from_json(json.loads(text))
        elif suffix in (".jsonl", ".ndjson"):
            for line in text.split("\n"):
                if line.strip():
                    yield from from_json(json.loads(line))
        elif suffix == ".csv":
            yield from from_json(list(csv.DictReader(io.StringIO(text))))
        elif suffix in (".html", ".htm"):
            # What the page says about its own address is NOT used to decide who
            # published it: any page can claim to be a government site.
            yield Item(text) if text.strip() else NoText("the page is empty")
        else:
            yield from_typed(text)
    except json.JSONDecodeError as problem:
        yield NoText(f"not valid JSON: {problem}")


def from_typed(text):
    """Plain text. It may start with lines such as "url: ..." or
    "published: ...", then an empty line."""
    head, _, rest = text.replace("\r\n", "\n").strip().partition("\n\n")
    fields = {}
    for line in head.split("\n"):
        key, colon, value = line.partition(":")
        if not colon or key.strip().lower() not in HEADINGS:
            fields, rest = {}, text
            break
        fields[key.strip().lower()] = value.strip()
    if not rest.strip():
        return NoText("there is no text under the heading lines")
    return Item(rest.strip(), fields.get("title"), fields.get("url"), fields.get("published"),
                fields.get("source"), fields.get("lang"))


def from_json(value):
    """Finds every record that holds text, however deep, and ignores the rest."""
    found = list(_walk(value, {}))
    if not found:
        keys = sorted({k for k in _keys(value)})[:15]
        found = [NoText(f"no text field found. Fields seen: {', '.join(keys) or 'none'}")]
    return found


def _walk(value, above):
    if isinstance(value, list):
        for part in value:
            yield from _walk(part, {})
        return
    if not isinstance(value, dict):
        return
    fields = {re.sub(r"[^a-z0-9]", "", str(k).lower()): v for k, v in value.items()}
    body, partial = _first(fields, BODY), False
    # A summary counts only with a headline. Otherwise user profiles in a social
    # export would be read as posts.
    short = _first(fields, SHORT) if _first(fields, TITLE) else None
    if short and len(short) > len(body or ""):
        # Some APIs cut "content" at 200 characters and give a longer summary.
        body, partial = short, True
    # A record may keep its text one level down (Guardian: fields.body) and its
    # title and address here. A list starts a new record, so nothing passes it.
    known = {**above, **{k: v for k, v in fields.items() if not isinstance(v, (list, dict))
                         or k in PUBLISHER}}
    if body:
        yield Item(body, _first(known, TITLE), _first(known, URL),
                   next((known[k] for k in PUBLISHED if known.get(k) not in (None, "")), None),
                   _publisher(known), _first(known, LANG), partial)
        return
    for part in value.values():
        yield from _walk(part, known)


def _first(fields, names):
    for name in names:
        text = _as_text(fields.get(name))
        if text:
            return text
    return None


def _as_text(value):
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):                       # WordPress: {"rendered": "<p>"}
        return next((v.strip() for k, v in value.items() if isinstance(v, str) and v.strip()
                     and k.lower() in ("rendered", "html", "text", "plain", "value")), None)
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        return "\n".join(value).strip() or None       # a list of paragraphs
    return None


def _publisher(fields):
    for name in PUBLISHER:
        value = fields.get(name)
        if isinstance(value, dict):                   # NewsAPI: {"id": ..., "name": ...}
            value = value.get("domain") or value.get("name") or value.get("title")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _keys(value):
    if isinstance(value, dict):
        for key, part in value.items():
            yield str(key)
            yield from _keys(part)
    elif isinstance(value, list):
        for part in value[:3]:
            yield from _keys(part)


FORMATS = ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d %b %Y %H:%M",
           "%d %B %Y %H:%M", "%b %d %Y %H:%M", "%B %d %Y %H:%M", "%d/%m/%Y %H:%M:%S",
           "%d/%m/%Y %H:%M", "%d %b %Y %I:%M %p", "%d %B %Y %I:%M %p", "%b %d %Y %I:%M %p",
           "%B %d %Y %I:%M %p", "%d-%b-%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%b %d %Y",
           "%B %d %Y", "%d/%m/%Y", "%Y/%m/%d")


def parse_time(value):
    """(time, only a day was given). Without a zone it is Indian time, and
    03/04/2026 is 3 April. (None, False) when it cannot be read."""
    if value in (None, ""):
        return None, False
    if isinstance(value, (int, float)) or re.fullmatch(r"\d{10}(\d{3})?(\.\d+)?", str(value)):
        number = float(value)
        if number > 1e11:                             # milliseconds
            number /= 1000
        if not 0 < number < 4e9:
            return None, False
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=number), False
    text = re.sub(r"\s+", " ", str(value)).strip()
    day_only = not re.search(r"\d[:T]\d", text)
    readers = [datetime.fromisoformat]
    # The e-mail reader drops "PM" without a word, so it only sees its own format.
    if re.match(r"[A-Za-z]{3}, \d", text) and not re.search(r"[AaPp]\.?[Mm]\b", text):
        readers.append(parsedate_to_datetime)
    for read in readers:
        try:
            moment = read(text)
        except (ValueError, TypeError):
            continue
        if moment.tzinfo is None and text.endswith("-0000"):    # e-mail style UTC
            moment = moment.replace(tzinfo=timezone.utc)
        return _zoned(moment), day_only
    plain = re.sub(r"\s*\(?\b(IST|hrs?)\b\)?\.?$", "", text).replace(",", "").replace(" | ", " ")
    plain = re.sub(r"\b([ap])\.?m\b\.?", r"\1m", plain, flags=re.IGNORECASE)
    for form in FORMATS:
        try:
            return _zoned(datetime.strptime(plain, form)), day_only
        except ValueError:
            pass
    return None, False


def _zoned(moment):
    if isinstance(moment, date) and not isinstance(moment, datetime):
        moment = datetime(moment.year, moment.month, moment.day)
    return moment if moment.tzinfo else moment.replace(tzinfo=clock.IST)
