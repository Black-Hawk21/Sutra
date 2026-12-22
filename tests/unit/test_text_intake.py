"""Everything here is SYNTHETIC."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import COMPANIES, INTAKE, ist

from sutra.config import load_intake
from sutra.connectors.items import NoText, parse_time, read_text
from sutra.connectors.text import FeedOff, TextIntake, publisher_of, remove, tier_of

NOW = ist(2026, 12, 23, 10, 0)
STORY = "Example Motors won an order for 1,200 vehicles."


@pytest.fixture
def door(db, intake):
    return TextIntake(db, intake, now=lambda: NOW)


def stored(db):
    return db.query("SELECT * FROM raw_document WHERE licence_tag <> 'companies' "
                    "ORDER BY available_at, doc_id")


def items(value, suffix=".json"):
    return list(read_text(value if isinstance(value, str) else json.dumps(value), suffix))


# ---------- one door for every shape ----------
@pytest.mark.parametrize("value, suffix", [
    ({"articles": [{"title": "T", "url": "https://a.example/1", "content": STORY}]}, ".json"),
    ([{"Headline": "T", "Web URL": "https://a.example/1", "Full_Text": STORY}], ".json"),
    ({"response": {"results": [{"webTitle": "T", "webUrl": "https://a.example/1",
                                "fields": {"body": STORY}}]}}, ".json"),
    ({"hits": {"hits": [{"_source": {"title": "T", "link": "https://a.example/1",
                                     "content": {"rendered": STORY}}}]}}, ".json"),
    ({"title": "T", "url": "https://a.example/1", "text": ["Example Motors won an order",
                                                           "for 1,200 vehicles."]}, ".json"),
    ('{"title": "T", "url": "https://a.example/1", "body": "' + STORY + '"}\n\n', ".jsonl"),
    (f'title,url,article\nT,https://a.example/1,"{STORY}"\n', ".csv"),
    (f"title: T\nurl: https://a.example/1\n\n{STORY}", ".txt")])
def test_the_text_is_found_in_any_shape(value, suffix):
    item, = items(value, suffix)
    assert " ".join(item.body.split()) == STORY
    assert (item.title, item.url) == ("T", "https://a.example/1")


def test_a_summary_is_used_but_marked():
    record = {"title": "T", "content": "Example Mot… [+900 chars]", "description": STORY}
    item, = items(record)
    assert item.body == STORY and item.partial
    assert not items({"title": "T", "content": STORY * 2, "description": STORY})[0].partial


def test_things_that_are_not_articles_are_not_read():
    posts = {"data": [{"text": STORY, "created_at": "2026-12-22T10:00:00Z"}],
             "includes": {"users": [{"name": "A", "description": "I like cars and buses."}]}}
    assert [i.body for i in items(posts)] == [STORY]
    error, = items({"status": "error", "message": "Your API key is invalid"})
    assert isinstance(error, NoText) and "message, status" in str(error)
    assert isinstance(items("{broken")[0], NoText)


def test_typed_text_with_a_colon_is_not_a_heading():
    item, = items("Note: Example Motors may gain.\n\nSecond part.", ".txt")
    assert item.body.startswith("Note:") and item.body.endswith("Second part.")


# ---------- times ----------
@pytest.mark.parametrize("text, expected", [
    ("2026-12-22T14:30:00Z", datetime(2026, 12, 22, 14, 30, tzinfo=timezone.utc)),
    ("20261222T143000Z", datetime(2026, 12, 22, 14, 30, tzinfo=timezone.utc)),
    ("Tue, 22 Dec 2026 14:30:00 GMT", datetime(2026, 12, 22, 14, 30, tzinfo=timezone.utc)),
    ("Tue, 22 Dec 2026 14:30:00 -0000", datetime(2026, 12, 22, 14, 30, tzinfo=timezone.utc)),
    ("2026-12-22 14:30", ist(2026, 12, 22, 14, 30)),
    ("22 Dec 2026, 14:30 IST", ist(2026, 12, 22, 14, 30)),
    ("December 22, 2026 02:30 PM IST", ist(2026, 12, 22, 14, 30)),
    ("Dec 22, 2026 2:30 p.m.", ist(2026, 12, 22, 14, 30)),
    ("Tue, 22 Dec 2026 02:30 PM", None),
    ("03/04/2026 10:00", ist(2026, 4, 3, 10, 0)),
    (1798019400, datetime(2026, 12, 23, 9, 50, tzinfo=timezone.utc)),
    ("1798019400000", datetime(2026, 12, 23, 9, 50, tzinfo=timezone.utc)),
    ("12/22/2026 10:00", None), ("yesterday", None)])
def test_times_are_read_or_refused_but_never_guessed(text, expected):
    assert parse_time(text) == (expected, False)


@pytest.mark.parametrize("text", ["2026-12-22", "20261222", "22 December 2026", "22/12/2026"])
def test_a_day_without_a_time_is_marked(text):
    assert parse_time(text) == (ist(2026, 12, 22, 0, 0), True)


# ---------- requirements ----------
def test_EXT_1_a_changed_page_is_a_new_document(door, db):
    for body in (STORY, STORY, STORY + " Corrected."):
        door.add({"url": "https://a.example/1", "body": body}, "json")
    assert sorted(len(r["body"]) for r in stored(db)) == [len(STORY), len(STORY) + 11]


def test_EXT_1_the_first_arrival_time_stands(db, intake):
    for hours in (0, 5):
        TextIntake(db, intake, now=lambda h=hours: NOW + timedelta(hours=h)).add(STORY)
    row, = stored(db)
    assert row["available_at"] == NOW


def test_EXT_2_available_not_before_published(door, db):
    soon = (NOW + timedelta(minutes=1)).isoformat()
    assert door.add(STORY, published=soon)["refused"] == 1
    assert stored(db) == []
    assert "EXT-2" in db.query("SELECT reason FROM quarantine")[0]["reason"]
    assert door.add(STORY, published=NOW.isoformat())["new"] == 1


def test_live_text_is_dated_by_arrival_not_by_its_own_claim(door, db):
    door.add(STORY, published="2019-01-01T10:00:00Z")
    assert stored(db)[0]["available_at"] == NOW


def test_old_data_is_dated_by_publication_plus_a_lag(door, db):
    door.add({"body": "one two", "date": "2026-12-01T10:00:00+05:30"}, "json", backfill=True)
    door.add({"body": "a day only", "date": "2026-12-02"}, "json", backfill=True)
    door.add({"body": "very new", "date": "2026-12-23T09:00:00+05:30"}, "json", backfill=True)
    assert [r["available_at"] for r in stored(db)] == [
        ist(2026, 12, 2, 10, 0), ist(2026, 12, 4, 0, 0), NOW]
    assert door.add({"body": "no time at all"}, "json", backfill=True)["refused"] == 1


def test_EXT_3_a_feed_without_a_licence_note_is_off(db):
    door = TextIntake(db, load_intake(INTAKE), now=lambda: NOW)    # as first shipped
    assert door.add(STORY)["new"] == 1                             # typing is allowed
    for feed in ("json", "scrapes", "nobody-knows"):
        with pytest.raises(FeedOff, match=feed):
            door.add({"body": STORY}, feed)
    assert len(stored(db)) == 1


def test_a_folder_is_read_feed_by_feed(door, db, tmp_path):
    for name, text in (("note.txt", STORY), ("json/a.json", json.dumps([{"body": "x y z"}])),
                       ("scrapes/page.html", "<html><body><p>Hello</p></body></html>"),
                       ("scrapes/report.pdf", "%PDF"), ("mystery/b.txt", "?"), (".hidden", "")):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    counts, off = door.add_folder(tmp_path)
    assert {f: dict(c) for f, c in counts.items()} == {
        "typed": {"new": 1, "seen": 0, "refused": 0}, "json": {"new": 1, "seen": 0, "refused": 0},
        "scrapes": {"new": 1, "seen": 0, "refused": 1}}
    assert list(off) == ["mystery"]
    assert door.add_folder(tmp_path)[0]["json"]["seen"] == 1


# ---------- labels ----------
@pytest.mark.parametrize("url, tier", [
    ("https://www.pib.gov.in/x", "official"), ("https://tn.gov.in/x", "official"),
    ("https://vahan.parivahan.gov.in/x", "measured"), ("https://m.thehindu.com/x", "news"),
    ("https://pib.gov.in.evil.example/x", "social"), ("https://notgov.in/x", "social"),
    ("https://evil.example/?u=pib.gov.in", "social"), ("https://x.com/a", "social"),
    ("https://pib.gov.in@evil.example/x", "social")])
def test_the_label_comes_from_the_address(intake, url, tier):
    item, = items({"url": url, "body": STORY})
    assert tier_of(publisher_of(item), intake["publishers"]) == tier


def test_a_page_cannot_say_that_it_is_official(door, db, intake):
    page = ('<html><head><link rel="canonical" href="https://pib.gov.in/x">'
            f'<meta property="og:site_name" content="PIB"></head><body><p>{STORY}</p></body></html>')
    door.add({"html": page}, "scrapes")
    publisher = stored(db)[0]["source_id"]
    assert publisher == "unknown" and tier_of(publisher, intake["publishers"]) == "social"


# ---------- deletion ----------
def test_TXT_8_a_removed_post_is_gone_but_counted(door, db, intake):
    from sutra.clean.companies import load_companies
    from sutra.clean.run import clean, documents, mentions
    load_companies(db, COMPANIES, now=lambda: NOW)
    secret = "Maruti will surely double, says my very own grandmother at the club."
    door.add({"url": "https://x.com/a/1", "text": secret}, "json")
    version, _ = clean(db, intake, NOW)
    doc_id = stored(db)[0]["doc_id"]
    db.insert("llm_call", call_key="k", attempt=1, prompt_name="p", prompt_version=1, model="m",
              sample=0, doc_ids=json.dumps([doc_id]), request=secret, reply=secret, tokens_in=1,
              tokens_out=1, seconds=0.0, called_at=NOW)
    remove(db, doc_id, "deleted at the source", now=lambda: NOW)
    remove(db, doc_id, "asked twice", now=lambda: NOW)
    for table in ("raw_document", "clean_document", "passage", "shingle", "llm_call", "quarantine"):
        assert "grandmother" not in repr(db.query(f"SELECT * FROM {table}")), table
    assert len(stored(db)) == 1 and documents(db, version, NOW) == []
    assert mentions(db, version, NOW)[0]["entity_id"] == "company:maruti"
    assert clean(db, intake, NOW)[1] == 0
    assert door.add({"url": "https://x.com/a/1", "text": secret}, "json")["seen"] == 1


def test_postgres_keeps_the_raw_store_append_only(door, db):
    if not db.postgres:
        pytest.skip("DuckDB has no triggers")
    door.add(STORY)
    for statement in ("UPDATE raw_document SET body = 'better news'", "DELETE FROM raw_document",
                      "UPDATE raw_document SET body = '', title = NULL, available_at = now()"):
        with pytest.raises(Exception, match="append-only"):
            db.query(statement)
