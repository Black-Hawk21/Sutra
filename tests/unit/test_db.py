from datetime import date, datetime
from pathlib import Path

import pytest
from conftest import ist

import sutra.db
from sutra.db import read_sql

ORIGINAL = Path(__file__).parents[1] / "paper" / "original"


@pytest.mark.parametrize("name", ["schema.sql", "schema_text.sql"])
def test_the_papers_schema_is_unchanged(name):
    assert read_sql(name) == (ORIGINAL / name).read_text(encoding="utf-8")


def test_schema_can_be_applied_twice(db):
    db.create_schema()
    applied = {r["name"] for r in db.query("SELECT name FROM schema_applied")}
    files = {p.name for p in Path(sutra.db.__file__).parent.glob("*.sql")}
    assert applied == {f for f in files if db.postgres or not f.startswith("postgres")}


def test_a_phase_1_database_can_be_upgraded(empty_db):
    """What a database made before phase 2 looks like."""
    first = ["schema.sql", "schema_text.sql", "schema_additions.sql"]
    empty_db.create_schema(first + ["postgres_guards.sql"] * empty_db.postgres)
    assert "clean_version" not in empty_db.columns("clean_document")
    empty_db.create_schema()
    assert "clean_version" in empty_db.columns("clean_document")
    assert "topic" in empty_db.columns("belief")
    if empty_db.postgres:                          # the new belief table is guarded as well
        with pytest.raises(Exception, match="insert-only"):
            empty_db.query("DELETE FROM belief")


def test_an_applied_schema_file_may_not_change(db, monkeypatch):
    monkeypatch.setattr(sutra.db, "read_sql", lambda name: read_sql(name) + "-- edited")
    with pytest.raises(RuntimeError, match="new file"):
        db.create_schema()


def test_a_time_without_a_zone_is_refused(db):
    with pytest.raises(ValueError, match="time zone"):
        db.query("SELECT :t AS t", t=datetime(2026, 12, 18))


def test_dates_are_indian_dates(db):
    """01:30 in India on the 18th is still the 17th in London."""
    rows = db.query("SELECT CAST(:t AS DATE) AS d", t=ist(2026, 12, 18, 1, 30))
    assert rows == [{"d": date(2026, 12, 18)}]


def test_a_failed_transaction_leaves_nothing(db):
    with pytest.raises(ZeroDivisionError):
        with db.transaction():
            db.insert("entity", entity_id="x", kind="company", canonical="X")
            1 / 0
    assert db.query("SELECT * FROM entity") == []


def test_checks_in_the_schema_are_enforced(db):
    for name in ("a", "b"):
        db.insert("entity", entity_id=name, kind="group", canonical=name)
    good = dict(edge_id="e", src="a", rel="OWNS", dst="b", sign=1, origin="extracted",
                valid_from=date(2026, 1, 1))
    for bad in ({"sign": 2}, {"origin": "guessed"}, {"dst": "nobody"}):
        with pytest.raises(Exception):
            db.insert("edge", **{**good, **bad})
    db.insert("edge", **good)


def test_postgres_refuses_to_change_insert_only_tables(db):
    if not db.postgres:
        pytest.skip("DuckDB has no triggers")
    for table in ("prediction", "belief", "edge_closure"):
        for statement in (f"DELETE FROM {table}", f"TRUNCATE {table} CASCADE"):
            with pytest.raises(Exception, match="insert-only"):
                db.query(statement)
    with pytest.raises(Exception, match="insert-only"):
        db.query("UPDATE prediction SET mean_bps = 0")
