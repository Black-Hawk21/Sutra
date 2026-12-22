"""Reproduces the worked example and test G6. Money is in Rs crore."""
import numpy as np
from sutra_core import (Tri, awareness, chain_probability, evidence_ok,
                        expected_return, hop_probability, materiality, route)

fixed = lambda x: Tri(x, x, x)
COST = 0.0040


def score(effect, hops, mentions, surprise=1.0, class_sd=0.0):
    """hops: list of (origin, source counts, support)."""
    probs = [hop_probability(*h) for h in hops]
    pi, kappa = chain_probability(probs), awareness(mentions)
    mean, var = expected_return(surprise, pi, effect[1], kappa, class_sd)
    cls, why = route(mean, np.percentile(effect[1], 95), kappa,
                     all(evidence_ok(h[1]) for h in hops),
                     tradable=True, sign_agreement=1.0, round_trip_cost=COST)
    return dict(probs=probs, pi=pi, kappa=kappa, mean=mean, sd=var ** 0.5,
                cls=cls, why=why)


SEATS = ("extracted", dict(official=1, news=1), 0.95)
later = dict(permanence=Tri(0, .1, .2), years_to_start=Tri(2.3, 2.5, 3.5),
             discount=0.12, tax=0.25)
toyota = dict(price=Tri(.33, .38, .45), margin=Tri(.12, .18, .25),
              ownership=0.89, annual_profit=3848e9 / 1.68 / 1e7,
              pe=Tri(9, 12, 15), **later)
fortuner_hops = [SEATS, ("imagined", dict(measured=1, news=1), 0.9),
                 ("imagined", dict(social=4, contradicting=1), 0.6)]
new_owners = (273 + 2065) * 71 / 538

A1_effect = materiality(units=Tri(3000, 4500, 6000), attributable=fixed(1),
                        **toyota)
A2_effect = materiality(units=Tri(273 * 71 / 538, new_owners, 1.5 * new_owners),
                        attributable=Tri(.3, .6, 1), **toyota)
A1 = score(A1_effect, fortuner_hops, mentions=4)
A2 = score(A2_effect, fortuner_hops, mentions=4)

mahindra = dict(price=fixed(15.86 / 123), ownership=1.0, annual_profit=17099)
B_effect = materiality(units=Tri(0, .3 * 2065, 2065), margin=Tri(.08, .14, .22),
                       attributable=Tri(.5, .8, 1), pe=Tri(20, 25, 32),
                       **mahindra, **later)
B = score(B_effect, [SEATS, ("imagined", dict(news=3), 0.7),
                     ("imagined", dict(news=3), 0.7)], mentions=4)
ceiling = materiality(units=fixed(6188), margin=fixed(.22),
                      attributable=fixed(1), pe=fixed(20), permanence=fixed(.2),
                      years_to_start=fixed(0), discount=0, tax=0.25, n=10,
                      **mahindra)

# G6: an INVENTED company with a yearly profit of Rs 900 crore
G6_effect = materiality(units=Tri(8000, 12000, 18000), price=Tri(.10, .12, .15),
                        margin=Tri(.20, .28, .35), attributable=Tri(.6, .8, 1),
                        ownership=1.0, tax=0.25, annual_profit=900,
                        pe=Tri(18, 22, 28), permanence=Tri(.2, .4, .6),
                        years_to_start=Tri(.2, .4, .8), discount=0.12)
G6 = score(G6_effect, [("extracted", dict(official=1, news=1), 0.9),
                       ("extracted", dict(measured=1), 0.8),
                       ("imagined", dict(measured=1, news=1), 0.8)],
           mentions=0, surprise=0.5, class_sd=0.03)

if __name__ == "__main__":
    assert A1["cls"] == A2["cls"] == B["cls"] == "REJECT"
    assert {"IMMATERIAL", "ALREADY_PUBLIC", "NO_EVIDENCE"} <= set(A1["why"])
    assert "NO_EVIDENCE" not in B["why"] and "IMMATERIAL" in B["why"]
    assert G6["cls"] == "FUNDAMENTAL"
    for name, s in (("A1", A1), ("A2", A2), ("B", B), ("G6", G6)):
        print(name, s["cls"], s["why"], f"mean {s['mean'] * 1e4:.4f} bp")
