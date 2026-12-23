"""The whole job on the INVENTED data in examples/."""
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import COMPANIES, INTAKE, ist

from sutra.clean.market import history
from sutra.config import load_intake
from sutra.connectors.text import TextIntake
from sutra.daily import run_daily, show
from sutra.validate.quality import run_checks

EXAMPLES = Path(__file__).parents[2] / "examples"
NOW = ist(2026, 12, 22, 20, 0)


@pytest.fixture
def run(empty_db):
    settings = load_intake(EXAMPLES / "intake.yaml")
    return lambda now=NOW, **k: run_daily(
        empty_db, settings, EXAMPLES / "inbox", EXAMPLES / "nse",
        companies=EXAMPLES / "companies.yaml", now=lambda: now, model=None, **k)


def status(report):
    return {(c["name"], c["subject"]): c["status"] for c in report.checks}


def test_the_daily_job(run, empty_db, capsys):
    report = run()
    assert {f: c["new"] for f, c in report.text.items()} == {"json": 3, "scrapes": 1, "typed": 1}
    assert (report.documents, report.origins) == (5, 4)       # two papers, one agency story
    assert report.companies == {"company:example-motors": 4, "company:example-parts": 2}
    checks = status(report)
    # A split with a bonus explains one fall of 95%. Nothing explains the other.
    assert checks["price_move", "company:example-parts"] == "alert"
    assert ("price_move", "company:example-motors") not in checks
    assert history(empty_db, "company:example-motors", NOW)[-1]["change"] == pytest.approx(.02)
    show(report)
    assert "blog.example (1)" in capsys.readouterr().out


def test_the_daily_job_reads_events_and_claims(empty_db, capsys, book, lists, config):
    from scripted import ClaimReader, claim
    motors = {"Example Motors": [claim("Example Motors", "sales", 1)]}
    ask = lambda reader, now=NOW: run_daily(
        empty_db, load_intake(EXAMPLES / "intake.yaml"), EXAMPLES / "inbox", companies=EXAMPLES / "companies.yaml",
        now=lambda: now, model=reader, book=book, lists=lists, config=config)
    report = ask(ClaimReader(motors, answers={"": []}))
    assert report.claims.read + report.claims.copies + report.claims.skipped == report.documents == 5
    assert report.claims.claims >= 3
    show(report)
    out = capsys.readouterr().out
    assert f"claims  {report.claims.claims} claims from {report.claims.read} texts read" in out
    again = ask(ClaimReader(motors, answers={"": []}), NOW + timedelta(hours=1))
    assert (again.claims.read, again.claims.claims) == (0, 0)


def test_the_daily_job_fills_the_map(empty_db, capsys, book, lists, config, vocabulary):
    from scripted import GraphReader, link
    supplied = {"Example Motors": [link(("Example Motors", "company"), "SELLS_IN", ("India", "place"), "Example Motors")]}
    report = run_daily(
        empty_db, load_intake(EXAMPLES / "intake.yaml"), EXAMPLES / "inbox", companies=EXAMPLES / "companies.yaml",
        now=lambda: NOW, model=GraphReader(links=supplied, answers={"": []}), book=book, lists=lists, config=config,
        vocabulary=vocabulary)
    g = report.graph
    assert g.read + g.copies + g.skipped + g.cards == report.documents == 5 and g.read >= 1
    show(report)
    assert f"links   {g.new} new links from {g.read} texts read" in capsys.readouterr().out


def test_a_split_that_nobody_told_us_about_raises_an_alert(empty_db, tmp_path):
    """The share even has a new ISIN, so by ISIN there is nothing to compare."""
    for path in (EXAMPLES / "nse").glob("BhavCopy*"):
        (tmp_path / path.name).write_bytes(path.read_bytes())
    report = run_daily(empty_db, load_intake(EXAMPLES / "intake.yaml"), nse=tmp_path,
                       companies=EXAMPLES / "companies.yaml", now=lambda: NOW, model=None)
    assert status(report)["price_move", "company:example-motors"] == "alert"


def test_ARC_2_a_second_run_adds_nothing(run, empty_db):
    run()
    tables = ("raw_document", "clean_document", "passage", "price_day", "corporate_action",
              "edge", "entity_alias", "quarantine")
    before = {t: empty_db.query(f"SELECT COUNT(*) AS n FROM {t}") for t in tables}
    again = run(NOW + timedelta(hours=1))
    assert again.cleaned == 0
    assert {t: empty_db.query(f"SELECT COUNT(*) AS n FROM {t}") for t in tables} == before


def test_EXT_4_a_silent_feed_raises_an_alert(run, empty_db):
    run()
    settings = load_intake(EXAMPLES / "intake.yaml")

    def feed(hours):
        when = NOW + timedelta(hours=hours)
        return {c["subject"]: c["status"] for c in run_checks(empty_db, settings, "x", when)
                if c["name"] == "feed"}
    assert feed(47) == {"typed": "ok", "json": "ok", "scrapes": "ok", "nse": "ok"}
    assert feed(49) == {"typed": "ok", "json": "alert", "scrapes": "alert", "nse": "ok"}


def test_an_unusual_number_of_texts_raises_an_alert(db, intake):
    for day in range(1, 21):
        door = TextIntake(db, intake, now=lambda d=day: NOW - timedelta(days=d))
        for n in range(10):
            door.add(f"note {day} {n}")
    door = TextIntake(db, intake, now=lambda: NOW)

    def check():
        return next(c["status"] for c in run_checks(db, intake, "x", NOW, now=lambda: NOW)
                    if c["name"] == "document_count")
    results = []
    for n in range(25):
        if n in (3, 10, 24):
            results.append(check())
            db.query("DELETE FROM quality_check")
        door.add(f"today {n}")
    assert results == ["alert", "ok", "alert"]


@pytest.mark.parametrize("make, words", [(False, "does not exist"), (True, "is empty")])
def test_an_empty_inbox_says_so(empty_db, tmp_path, capsys, make, words):
    folder = tmp_path / "inbox"
    if make:
        (folder / "json").mkdir(parents=True)
    show(run_daily(empty_db, load_intake(INTAKE), folder, companies=COMPANIES, now=lambda: NOW,
                   model=None))
    assert f"inbox {words}" in capsys.readouterr().out


def test_a_feed_that_is_off_is_reported_and_the_rest_runs(empty_db):
    report = run_daily(empty_db, load_intake(INTAKE), EXAMPLES / "inbox", EXAMPLES / "nse",
                       companies=COMPANIES, now=lambda: NOW, model=None)
    assert set(report.off) == {"json", "scrapes", "nse"} and report.text["typed"]["new"] == 1
