"""Shows phase 1 end to end with the INVENTED company of Section 16.7: score a
chain, route it, write it to the ledger, read it back, then catch a change."""
from datetime import timedelta

import numpy as np

from . import __version__, clock
from .config import load_config
from .core.sutra_core import (
    Tri,
    chain_priced_share,
    chain_probability,
    evidence_ok,
    expected_return,
    hop_probability,
    materiality,
    route,
    value_p95,
)
from .db import Database
from .validate.ledger import Ledger, LedgerBroken, Prediction

HOPS = [("extracted", {"official": 1, "news": 1}, 0.9),
        ("extracted", {"measured": 1}, 0.8),
        ("imagined", {"measured": 1, "news": 1}, 0.8)]
INPUTS = dict(units=(8000, 12000, 18000), price=(.10, .12, .15), margin=(.20, .28, .35),
              attributable=(.6, .8, 1), pe=(18, 22, 28), permanence=(.2, .4, .6),
              years_to_start=(.2, .4, .8))
SURPRISE, CLASS_SD, PROFIT_CRORE = 0.5, 0.03, 900


def score(config, decided_at):
    money, router = config["materiality"], config["router"]
    earnings, value = materiality(**{k: Tri(*v) for k, v in INPUTS.items()}, ownership=1.0,
                                  tax=money["tax"], annual_profit=PROFIT_CRORE,
                                  discount=money["discount_rate"], n=money["draws"])
    probs = [hop_probability(*hop, cap=config["hop"]["probability_cap"],
                             weights=config["sources"], base=config["base_rate"])
             for hop in HOPS]
    pi = chain_probability(probs)
    kappa = chain_priced_share(0.0, SURPRISE, pi, value, mentions=0,
                               lam=config["awareness"]["lambda"])
    mean, variance = expected_return(SURPRISE, pi, value, kappa, CLASS_SD)
    signal_class, reasons = route(
        mean, value_p95(value), kappa, all(evidence_ok(h[1]) for h in HOPS), tradable=True,
        sign_agreement=1.0, round_trip_cost=router["round_trip_cost"],
        hurdle_multiple=router["hurdle_multiple"],
        reject_above=config["awareness"]["reject_above"],
        min_sign_agreement=router["min_sign_agreement"])
    return Prediction(
        prediction_id="pred-synthetic-0001", decided_at=decided_at,
        event_id="evt-synthetic-0001", security_id="INE000X00000", channel="CHAIN",
        signal_class=signal_class, reasons=reasons, mean_bps=mean * 1e4,
        sd_bps=variance ** 0.5 * 1e4,
        half_life_d=config["decay"]["half_life_days"]["fundamental"], is_baseline=False,
        model_version=f"sutra-{__version__}",
        record={"synthetic": True, "hops": HOPS, "hop_probabilities": probs,
                "inputs": INPUTS, "annual_profit_crore": PROFIT_CRORE,
                "surprise": SURPRISE, "class_sd": CLASS_SD, "chain_probability": pi,
                "priced_share": kappa, "value_p95_bps": value_p95(value) * 1e4,
                "earnings_median": float(np.median(earnings))})


def add_synthetic_rows(db, moment):
    """The event, company and security the prediction points to."""
    db.insert("entity", entity_id="company:synth", kind="company", canonical="SYNTHETIC LTD")
    db.insert("security", security_id="INE000X00000", issuer_id="company:synth",
              symbol="SYNTH", exchange="NSE", listed_from=moment.date(), listed_to=None,
              shortable=False)
    db.insert("event", event_id="evt-synthetic-0001", thread_id="thread-synthetic",
              **{"class": "policy.mandate"}, stage="notified", available_at=moment,
              prob_before=0.48, prob_after=0.98, record='{"synthetic": true}')


def main():
    config, db = load_config(), Database()
    db.create_schema()
    decided_at = clock.now() - timedelta(minutes=1)
    add_synthetic_rows(db, decided_at)
    ledger = Ledger(db, config)
    prediction = score(config, decided_at)
    digest = ledger.append(prediction)
    row = ledger.read(clock.now(), prediction.prediction_id)[0]
    print(f"written    {row['prediction_id']}  (an invented company)")
    print(f"hash       {digest}")
    print(f"read back  {row['signal_class']}  mean {row['mean_bps']:.1f} bp, "
          f"sd {row['sd_bps']:.1f} bp, chain probability "
          f"{row['record']['chain_probability']:.2f}")
    print(f"verified   {ledger.verify()[0]} row")
    db.query("UPDATE prediction SET mean_bps = 900")
    try:
        ledger.verify()
    except LedgerBroken as problem:
        print(f"tampered   caught: {problem}")
    else:
        raise SystemExit("the change was NOT caught")
