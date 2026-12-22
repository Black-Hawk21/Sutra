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


def test_a_database_file_can_be_made_checked_and_anchored(here):
    for args, text in ((("init-db",), "ready"), (("init-db",), "ready"),
                       (("anchor", "--anchors", "a.jsonl"), "'rows': 0"),
                       (("verify-ledger", "--anchors", "a.jsonl"), "0 rows")):
        done = sutra(*args, "--db", "test.duckdb", cwd=here)
        assert done.returncode == 0 and text in done.stdout, done.stderr
