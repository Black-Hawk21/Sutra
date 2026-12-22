import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest
from conftest import POSTGRES, ist

from sutra.config import Config
from sutra.db import Database
from sutra.validate.ledger import (
    GENESIS,
    Ledger,
    LedgerBroken,
    LedgerConflict,
    Prediction,
    row_hash,
)

DECIDED = ist(2027, 2, 1)
WRITTEN = ist(2027, 2, 1, 20, 0)


def dummy(number=1, **changes):
    """A SYNTHETIC prediction."""
    return replace(Prediction(
        prediction_id=f"pred-{number:03}", decided_at=DECIDED, event_id="evt-1",
        security_id="INE000X00000", channel="CHAIN", signal_class="FUNDAMENTAL", reasons=(),
        mean_bps=459.6165, sd_bps=414.0, half_life_d=15, is_baseline=False,
        model_version="sutra-test", record={"chain": ["नीति", 0.1 + 0.2, None], "n": number}),
        **changes)


@pytest.fixture
def ledger(db, config):
    db.insert("entity", entity_id="company:synth", kind="company", canonical="SYNTHETIC")
    db.insert("security", security_id="INE000X00000", issuer_id="company:synth", symbol="SYNTH",
              exchange="NSE", listed_from=date(2020, 1, 1), shortable=False)
    db.insert("event", event_id="evt-1", thread_id="t", **{"class": "policy.mandate"},
              stage="notified", available_at=ist(2027, 2, 1, 11), prob_before=.48,
              prob_after=.98, record="{}")
    return Ledger(db, config, now=lambda: WRITTEN)


def tamper(ledger, statement):
    """What someone with full access to the database could do."""
    if ledger.db.postgres:
        ledger.db.query("ALTER TABLE prediction DISABLE TRIGGER insert_only")
    ledger.db.query(statement)


def test_phase_1_gate_write_hash_and_read_back(ledger):
    digest = ledger.append(dummy())
    row, = ledger.read(WRITTEN)
    assert row["row_hash"] == digest and row["prev_hash"] == GENESIS
    assert ledger.verify() == (1, digest)
    for name in ("prediction_id", "decided_at", "event_id", "security_id", "channel",
                 "signal_class", "mean_bps", "sd_bps", "half_life_d", "is_baseline",
                 "model_version"):
        assert row[name] == getattr(dummy(), name), name
    assert {k: v for k, v in row["record"].items() if k != "ledger"} == dummy().record


def test_rows_form_one_chain(ledger):
    hashes = ledger.append_all([dummy(1), dummy(2)]) + [ledger.append(dummy(3))]
    rows = {row["row_hash"]: row["prev_hash"] for row in ledger.read(WRITTEN)}
    assert rows == dict(zip(hashes, [GENESIS, *hashes]))
    assert ledger.verify() == (3, hashes[-1])


def test_any_double_survives_storage(ledger):
    """A number that came back changed would look like tampering."""
    values = np.random.default_rng(2).normal(size=100) * 10. ** np.arange(-50, 50)
    ledger.append_all([dummy(i, mean_bps=v, sd_bps=abs(v)) for i, v in enumerate(values)]
                      + [dummy(900, mean_bps=-0.0), dummy(901, mean_bps=5)])
    assert ledger.verify()[0] == 102


def test_RTR_2_the_settings_are_stored_with_the_prediction(ledger, config):
    ledger.append(dummy())
    stamp = ledger.read(WRITTEN)[0]["record"]["ledger"]
    assert stamp["thresholds"]["router"] == config["router"]
    assert stamp["recorded_at"] == "2027-02-01T14:30:00.000000+00:00"
    saved, = ledger.db.query("SELECT * FROM config_used")
    assert saved["config_sha256"] == stamp["config_sha256"] == config.sha256
    assert json.loads(saved["body"]) == config


def test_RTR_3_rejections_and_unscored_rows_are_kept(ledger):
    ledger.append(dummy(1, signal_class="REJECT", reasons=["IMMATERIAL"], security_id=None))
    ledger.append(dummy(2, signal_class="REJECT", reasons=["MANIPULATION_RISK"], channel="TEXT",
                        mean_bps=None, sd_bps=None))
    kept, unscored = ledger.read(WRITTEN)
    assert kept["mean_bps"] == dummy().mean_bps and kept["reasons"] == ["IMMATERIAL"]
    assert unscored["mean_bps"] is None and unscored["sd_bps"] is None       # not zero
    assert ledger.verify()[0] == 2


def test_ARC_1_a_read_does_not_see_later_predictions(ledger):
    ledger.append_all([dummy(1, decided_at=DECIDED - timedelta(days=1)), dummy(2)])
    seen = lambda when: [row["prediction_id"] for row in ledger.read(when)]
    assert seen(DECIDED - timedelta(days=2)) == []
    assert seen(DECIDED - timedelta(seconds=1)) == ["pred-001"]
    assert seen(DECIDED) == ["pred-001", "pred-002"]
    assert ledger.read(DECIDED - timedelta(seconds=1), "pred-002") == []


def test_ARC_2_a_rerun_changes_nothing(ledger, db, config):
    first = ledger.append_all([dummy(1), dummy(2)])
    later = Ledger(db, config, now=lambda: WRITTEN + timedelta(hours=1))
    assert later.append_all([dummy(1), dummy(2)]) == first
    assert later.verify()[0] == 2


def test_an_id_cannot_be_reused_for_something_else(ledger, db, config):
    ledger.append(dummy())
    with pytest.raises(LedgerConflict):
        ledger.append_all([dummy(2), dummy(1, mean_bps=460.)])
    assert ledger.verify()[0] == 1                                           # all or none
    other = Config({**config, "router": {**config["router"], "round_trip_cost": .005}})
    with pytest.raises(LedgerConflict):
        Ledger(db, other, now=lambda: WRITTEN).append(dummy())


@pytest.mark.parametrize("statement, message", [
    ("UPDATE prediction SET mean_bps = 500 WHERE prediction_id = 'pred-002'", "pred-002"),
    ("UPDATE prediction SET signal_class = 'REJECT' WHERE prediction_id = 'pred-003'", "pred-003"),
    ("UPDATE prediction SET decided_at = '2027-01-01 00:00:00+00' WHERE prediction_id = 'pred-001'",
     "pred-001"),
    ("DELETE FROM prediction WHERE prediction_id = 'pred-002'", "removed"),
    ("DELETE FROM prediction WHERE prediction_id = 'pred-001'", "removed")])
def test_a_change_is_caught(ledger, statement, message):
    ledger.append_all([dummy(n) for n in (1, 2, 3)])
    tamper(ledger, statement)
    with pytest.raises(LedgerBroken, match=message):
        ledger.verify()


def test_only_an_anchor_catches_a_cut_tail_or_a_rebuilt_chain(ledger, tmp_path):
    anchors = tmp_path / "anchors.jsonl"
    ledger.append_all([dummy(n) for n in (1, 2)])
    assert ledger.anchor(anchors)["rows"] == 2
    ledger.append(dummy(3))
    ledger.anchor(anchors)
    assert ledger.verify(anchors)[0] == 3

    tamper(ledger, "DELETE FROM prediction WHERE prediction_id = 'pred-003'")
    assert ledger.verify()[0] == 2                      # the hashes alone notice nothing
    with pytest.raises(LedgerBroken, match="anchor"):
        ledger.verify(anchors)
    with pytest.raises(LedgerBroken):
        ledger.anchor(anchors)                          # and a new anchor cannot hide it

    ledger.append(dummy(3, mean_bps=999.))              # a better-looking third row
    assert ledger.verify()[0] == 3
    with pytest.raises(LedgerBroken, match="anchor"):
        ledger.verify(anchors)


def test_the_chain_cannot_fork(ledger):
    ledger.append(dummy(1))
    row = ledger._to_row(dummy(2))
    with pytest.raises(Exception):
        ledger.db.insert("prediction", **row, prev_hash=GENESIS, row_hash=row_hash(GENESIS, row))


def test_two_writers_at_once_still_make_one_chain(ledger):
    if not ledger.db.postgres:
        pytest.skip("DuckDB allows one writing process")
    schema = ledger.db.query("SELECT current_schema() AS name")[0]["name"]

    def write(start):
        db = Database(POSTGRES)
        db.query(f"SET search_path TO {schema}")
        mine = Ledger(db, ledger.config, now=ledger.now)
        for n in range(start, start + 20):
            mine.append(dummy(n))
        db.close()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(write, (0, 100, 200, 300)))
    assert ledger.verify()[0] == 80


@pytest.mark.parametrize("change", [
    {"mean_bps": float("nan")}, {"sd_bps": float("inf")}, {"sd_bps": -1.}, {"sd_bps": None},
    {"mean_bps": None, "sd_bps": None},                            # unscored but not rejected
    {"signal_class": "BUY"}, {"signal_class": "REJECT"}, {"reasons": ["IMMATERIAL"]},
    {"signal_class": "REJECT", "reasons": ["BAD_VIBES"]}, {"channel": "RADIO"},
    {"half_life_d": 0}, {"record": {}}, {"record": {"ledger": 1}},
    {"decided_at": DECIDED.replace(tzinfo=None)}])
def test_a_malformed_prediction_is_refused(change):
    with pytest.raises(ValueError):
        dummy(**change)


def test_a_prediction_from_the_future_is_refused(ledger):
    with pytest.raises(ValueError, match="future"):
        ledger.append(dummy(decided_at=WRITTEN + timedelta(seconds=1)))
    with pytest.raises(ValueError):                                # NaN deep inside a record
        ledger.append(dummy(record={"x": [float("nan")]}))
    assert ledger.verify() == (0, GENESIS)
