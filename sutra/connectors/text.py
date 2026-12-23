"""The one door for all text (Stage 1). News, filings, posts, scrapes and typed
notes are stored the same way. What kind of source it is becomes a label, looked
up from the publisher's address, and never a separate path through the code."""
import hashlib
import json
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from .. import clock
from .items import ABOUT, NoText, from_json, from_typed, parse_time, read_file

UNKNOWN = "unknown"


class FeedOff(Exception):
    """The feed has no licence note, or is not in intake.yaml."""


def check_feed(intake, feed):
    settings = intake["feeds"].get(feed)
    if settings is None:
        raise FeedOff(f'"{feed}" is not a feed. Add it to intake.yaml. Feeds now: '
                      + ", ".join(intake["feeds"]))
    if not settings["licence"].strip():
        raise FeedOff(f'Feed "{feed}" is off. In intake.yaml, write one line after '
                      f'"licence:" saying why you may use this data (rule EXT-3).')
    return settings


class TextIntake:
    def __init__(self, db, intake, now=clock.now):
        self.db, self.intake, self.now = db, intake, now

    def add_folder(self, folder, backfill=False):
        """Each sub-folder is named after its feed. Files directly inside count
        as typed. Reading the same folder again adds nothing new. Returns
        ({feed: counts}, {feed: why it was not read})."""
        folder, counts, off = Path(folder), {}, {}
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            parts = path.relative_to(folder).parts
            if any(part.startswith(".") for part in parts) or path.name.endswith(ABOUT):
                continue
            feed = parts[0] if len(parts) > 1 else "typed"
            try:
                counts.setdefault(feed, Counter()).update(self.add_file(path, feed, backfill))
            except FeedOff as reason:
                off[feed] = str(reason)
                counts.pop(feed, None)
        return counts, off

    def add_file(self, path, feed, backfill=False, url=None, published=None, title=None):
        return self._add_items(_filled(read_file(path), url, published, title), feed, backfill)

    def add(self, content, feed="typed", backfill=False, url=None, published=None, title=None):
        """For your own scripts. content: plain text, a page, or anything that
        json.loads returns. url, published and title fill in what it lacks."""
        items = [from_typed(content)] if isinstance(content, str) else from_json(content)
        return self._add_items(_filled(items, url, published, title), feed, backfill)

    def _add_items(self, items, feed, backfill):
        settings = check_feed(self.intake, feed)
        count = Counter(new=0, seen=0, refused=0)
        with self.db.transaction():
            for item in items:
                count[self._add(item, feed, settings, backfill)] += 1
        return count

    def _add(self, item, feed, settings, backfill):
        fetched_at = self.now()
        if isinstance(item, NoText):
            return self._refuse(feed, str(item), "", fetched_at)
        published, day_only = parse_time(item.published)
        if item.published not in (None, "") and published is None:
            return self._refuse(feed, f"cannot read the time {item.published!r}", item, fetched_at)
        available_at = fetched_at
        if backfill:
            if published is None:
                return self._refuse(feed, "old data needs a publication time", item, fetched_at)
            lag = timedelta(hours=settings["backfill_lag_hours"] + (24 if day_only else 0))
            # We certainly have it now, so never later than now.
            available_at = min(published + lag, fetched_at)
        if published and published > available_at:
            return self._refuse(feed, "published in the future (rule EXT-2)", item, fetched_at)
        publisher = publisher_of(item)
        url = item.url or ""
        doc_id = hashlib.sha256("\0".join((publisher, url, item.body)).encode()).hexdigest()
        if self.db.query("SELECT 1 AS x FROM raw_document WHERE doc_id = :id", id=doc_id):
            return "seen"                       # the first arrival time stands
        self.db.insert("raw_document", doc_id=doc_id, source_id=publisher, url=item.url,
                       lang=item.lang, title=item.title, body=item.body,
                       published_at=published, available_at=available_at,
                       fetched_at=fetched_at,
                       licence_tag=feed)
        for flag in ("partial", "scanned"):
            if getattr(item, flag):
                self.db.insert("raw_flag", doc_id=doc_id, flag=flag)
        return "new"

    def _refuse(self, feed, reason, item, moment):
        start = (item if isinstance(item, str) else
                 json.dumps([item.title, item.url, item.body[:300]], ensure_ascii=False))
        item_id = hashlib.sha256("\0".join((feed, reason, start)).encode()).hexdigest()
        if not self.db.query("SELECT 1 AS x FROM quarantine WHERE item_id = :id", id=item_id):
            self.db.insert("quarantine", item_id=item_id, feed=feed, received_at=moment,
                           reason=reason, item=start)
        return "refused"


def _filled(items, url, published, title):
    """Adds what a text did not say about itself."""
    return [i if isinstance(i, NoText) else
            replace(i, title=i.title or title, url=i.url or url, published=i.published or published)
            for i in items]


def publisher_of(item):
    """The web domain the text was fetched from, else the name that was given."""
    host = (urlsplit(item.url).hostname or "") if item.url else ""
    if host:
        return host.lower().removeprefix("www.").removeprefix("m.")
    return (item.publisher or UNKNOWN).strip().lower()


def tier_of(publisher, publishers):
    """The label for a publisher. "news.gov.in" matches "gov.in", but
    "gov.in.example.com" and "notgov.in" do not. Longest match wins."""
    best = ("", "social")
    for tier, names in publishers.items():
        for name in names:
            if (publisher == name or publisher.endswith("." + name)) and len(name) > len(best[0]):
                best = (name, tier)
    return best[1]


def is_listed(publisher, publishers):
    return any(publisher == name or publisher.endswith("." + name)
               for names in publishers.values() for name in names)


def remove(db, doc_id, reason, now=clock.now):
    """A post deleted at its source must go here too (TXT-8). The row, its times
    and its counts stay, so totals and hashes still add up. The words do not."""
    with db.transaction():
        if not db.query("SELECT 1 AS x FROM raw_document WHERE doc_id = :id "
                        "AND licence_tag <> 'companies'", id=doc_id):
            raise KeyError(f"no text with the id {doc_id}")
        if db.query("SELECT 1 AS x FROM raw_removal WHERE doc_id = :id", id=doc_id):
            return
        db.insert("raw_removal", doc_id=doc_id, removed_at=now(), reason=reason)
        db.query("UPDATE raw_document SET body = '', title = NULL, url = NULL "
                 "WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE clean_document SET text = '', text_en = NULL WHERE doc_id = :id",
                 id=doc_id)
        for table in ("passage", "shingle"):
            db.query(f"DELETE FROM {table} WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE event_evidence SET quote = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE event_review SET item = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE text_warning SET words = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE claim SET quote = '', speaker = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE claim_reading SET detail = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE edge_evidence SET quote = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE card_line SET quote = '', item = '' WHERE doc_id = :id", id=doc_id)
        db.query("UPDATE graph_reading SET detail = '' WHERE doc_id = :id", id=doc_id)
        for row in db.query("SELECT event_id, CAST(record AS TEXT) AS record FROM event"):
            record = json.loads(row["record"])
            if record.get("doc_id") == doc_id:       # keep the step, drop its words
                record |= {"summary": "(removed)", "quote": "", "fields": {}, "parties": [], "places": [],
                           "quantities": []}
                db.query("UPDATE event SET record = :r WHERE event_id = :e",
                         r=json.dumps(record), e=row["event_id"])
        # Stored model calls hold the text as well.
        db.query("UPDATE llm_call SET request = '', reply = '' WHERE doc_ids LIKE :part",
                 part=f'%"{doc_id}"%')
