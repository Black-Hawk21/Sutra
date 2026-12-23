import importlib.util
import os
import sys
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from sutra import clock
from sutra.config import Config, load_config, load_intake
from sutra.core import sutra_core, text_core
from sutra.db import Database
from sutra.events.stage import Book
from sutra.graph.nodes import Vocabulary
from sutra.text.lists import Lists

# The paper's own tests import these names. Pointing them at the package lets
# the untouched test files check the corrected code.
sys.modules["sutra_core"], sys.modules["text_core"] = sutra_core, text_core

HERE = Path(__file__).parent
ORIGINAL = HERE / "paper" / "original"
# Tests use these copies. The files in sutra/config belong to the owner, and no
# edit there may break a test.
CONFIG = ORIGINAL / "default.yaml"
INTAKE = HERE / "fixtures" / "settings" / "intake.yaml"
COMPANIES = HERE / "fixtures" / "settings" / "companies.yaml"
EVENTS = HERE / "fixtures" / "settings" / "events.yaml"
CLAIMS = HERE / "fixtures" / "settings" / "claims.yaml"
GRAPH = HERE / "fixtures" / "settings" / "graph.yaml"
POSTGRES = os.environ.get("SUTRA_TEST_POSTGRES")     # for example postgresql://localhost/test


def ist(year, month, day, hour=15, minute=45):
    return datetime(year, month, day, hour, minute, tzinfo=clock.IST)


@pytest.fixture(scope="session")
def paper():
    """The paper's code exactly as printed, used to show each fault."""
    def load(name):
        spec = importlib.util.spec_from_file_location(f"paper_{name}", ORIGINAL / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    return type("Paper", (), {"core": load("sutra_core"), "text": load("text_core")})


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test must never spend your free requests, even when your key is here."""
    real = urllib.request.urlopen

    def only_local(request, *args, **kwargs):
        url = getattr(request, "full_url", request)
        assert url.startswith("http://127.0.0.1"), f"a test tried to reach {url}"
        return real(request, *args, **kwargs)
    monkeypatch.setattr(urllib.request, "urlopen", only_local)


@pytest.fixture
def book():
    return Book(EVENTS)


@pytest.fixture
def vocabulary():
    return Vocabulary(GRAPH)


@pytest.fixture
def lists():
    return Lists(CLAIMS)


@pytest.fixture
def config():
    return load_config(CONFIG)


@pytest.fixture(params=["duckdb", "postgres"])
def empty_db(request):
    if request.param == "duckdb":
        db = Database()
        yield db
        db.close()
        return
    if not POSTGRES:
        pytest.skip("set SUTRA_TEST_POSTGRES to run this on PostgreSQL")
    name = f"test_{uuid.uuid4().hex}"
    db = Database(POSTGRES)
    db.query(f"CREATE SCHEMA {name}")
    db.query(f"SET search_path TO {name}")
    yield db
    db.query(f"DROP SCHEMA {name} CASCADE")
    db.close()


@pytest.fixture
def db(empty_db):
    empty_db.create_schema()
    return empty_db


@pytest.fixture
def intake():
    """The settings as first shipped, with every feed switched on."""
    settings = load_intake(INTAKE)
    feeds = {name: {**feed, "licence": "test"} for name, feed in settings["feeds"].items()}
    return Config({**settings, "feeds": feeds})


@pytest.fixture
def desk(db, config, book, lists):
    from desk import Desk
    return Desk(db, config, book, lists)


@pytest.fixture
def map_desk(db, config, book, lists, vocabulary):
    from desk import MapDesk
    return MapDesk(db, config, book, lists, vocabulary)
