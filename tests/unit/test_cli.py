import subprocess
import sys

import pytest


def sutra(*args, cwd):
    return subprocess.run([sys.executable, "-m", "sutra", *args], cwd=cwd, text=True,
                          capture_output=True)


@pytest.fixture
def here(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parents[2]))
    return tmp_path


def test_demo_catches_the_change(here):
    done = sutra("demo", cwd=here)
    assert done.returncode == 0, done.stderr
    assert "read back" in done.stdout and "verified   1 row" in done.stdout
    assert "tampered   caught" in done.stdout


def test_the_ladder_runs_on_the_invented_market(here):
    done = sutra("ladder", "--demo", "--db", "test.duckdb", cwd=here)
    assert done.returncode == 0, done.stderr
    assert "INVENTED" in done.stdout and "base rates: corporate.capital" in done.stdout


def test_the_views_work_on_an_empty_database(here, tmp_path):
    for command, text in (("claims", "0 claims"), ("beliefs", "0 beliefs"), ("sources", "0 sources"),
                          ("ladder", "cannot run yet")):
        done = sutra(command, "--db", "test.duckdb", cwd=here)
        assert done.returncode == 0 and text in done.stdout, done.stderr


def test_the_map_and_the_cards(here):
    """The commands, on a new database. Nothing here depends on the files that you edit."""
    from sutra.db import Database
    db = Database(str(here / "test.duckdb"))
    db.create_schema()
    for node in ("input:test-ore", "input:test-iron", "group:test-buyer"):
        db.insert("entity", entity_id=node, kind=node.partition(":")[0], canonical=node)
    db.close()
    for args, text in ((("graph",), "links"), (("graph", "--about", "nonsense word"), "nothing on the map is called"),
                       (("graph", "--comove"), "0 pairs"), (("graph", "--export", "sheet.csv"), "0 quotes written"),
                       (("graph", "--labels", "sheet.csv"), "0 of 0 quotes"),
                       (("graph", "--merge", "input:test-ore", "input:test-iron"), "input:test-ore is read as input:test-iron")):
        done = sutra(*args, "--db", "test.duckdb", cwd=here)
        assert done.returncode == 0 and text in done.stdout, (args, done.stdout, done.stderr)
    for args, text in ((("card", "nobody"), "there is no company company:nobody"),
                       (("graph", "--merge", "input:test-iron", "group:test-buyer"), "cannot be one thing")):
        done = sutra(*args, "--db", "test.duckdb", cwd=here)
        assert done.returncode == 1 and text in done.stderr, (args, done.stdout, done.stderr)


def test_a_database_file_can_be_made_checked_and_anchored(here):
    for args, text in ((("init-db",), "ready"), (("init-db",), "ready"),
                       (("anchor", "--anchors", "a.jsonl"), "'rows': 0"),
                       (("verify-ledger", "--anchors", "a.jsonl"), "0 rows")):
        done = sutra(*args, "--db", "test.duckdb", cwd=here)
        assert done.returncode == 0 and text in done.stdout, done.stderr
