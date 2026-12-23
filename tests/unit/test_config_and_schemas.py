import copy
import json
from pathlib import Path

import pytest
import yaml
from conftest import CLAIMS, CONFIG

from sutra.clean.companies import read as read_companies
from sutra.config import Config, load_config, load_intake
from sutra.core import sutra_core as core
from sutra.events.stage import Book
from sutra.graph.nodes import Vocabulary
from sutra.schemas import validate
from sutra.text.lists import Lists

PAPER = Path(__file__).parents[1] / "paper"


def test_your_own_settings_are_valid():
    """The only test that reads the files you edit. If it fails, the message says
    which line to look at."""
    load_config()
    load_intake()
    read_companies()
    Book()
    Lists()
    Vocabulary()


@pytest.mark.parametrize("old, new, words", [
    ("masked_share: 0.10", "masked_share: 0.01", "masked_share"),                     # rule TXT-6
    ("gap_days: 20", "gap_days: 5", "gap_days"),                                      # Section 20.6
    ("revenue:           {aspect: sales", "revenue:           {aspect: slaes", "unknown aspect"),
    ("news: [18, 20]", "news: [21, 20]", "more often than asked"),
    ("good: up, as: [money]}", "good: higher, as: [money]}", "good"),
    ("opinion: 3.0", "opinion: 0.5", "opinion")])
def test_a_bad_claim_setting_is_refused(tmp_path, old, new, words):
    text = CLAIMS.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "claims.yaml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=words):
        Lists(path)


def test_config_and_code_defaults_agree(config):
    """The core has its own defaults. They must never drift from the file."""
    assert config["sources"] == core.WEIGHTS and config["base_rate"] == core.BASE


@pytest.mark.parametrize("section, key, value", [
    ("router", "round_trip_cots", .004),            # typo
    ("router", "round_trip_cost", 40),              # basis points where a fraction belongs
    ("awareness", "reject_above", 1.5),
    ("clock", "cutoff_ist", "25:00"),
    ("universe", "point_in_time", False),           # would let in survivors only
    ("gates", "live_trading", True),                # not before gate 4
])
def test_a_bad_setting_is_refused(tmp_path, config, section, key, value):
    changed = copy.deepcopy(dict(config))
    changed[section][key] = value
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(changed))
    with pytest.raises(ValueError, match=section):
        load_config(path)


def test_config_hash_follows_content_not_layout(tmp_path, config):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(dict(config), sort_keys=True))
    assert CONFIG.read_text() != path.read_text()
    assert load_config(path).sha256 == config.sha256
    changed = Config(copy.deepcopy(config))
    changed["router"]["round_trip_cost"] = .005
    assert changed.sha256 != config.sha256


@pytest.mark.parametrize("name", ["example_chain", "example_text"])
def test_the_papers_messages_are_valid(name):
    validate("handoff", json.loads((PAPER / f"{name}.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("change", [
    {"decided_at": "yesterday"}, {"decided_at": "2027-02-01T15:45:00"},     # no zone
    {"signal_class": "BUY"}, {"sd_bps": 0}, {"falsifiers": []}, {"chain": []}, {"extra": 1}])
def test_a_bad_message_is_refused(change):
    message = json.loads((PAPER / "example_chain.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        validate("handoff", {**message, **change})
