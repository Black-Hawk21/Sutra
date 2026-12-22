"""Worked examples for the text channel. Companies and figures are INVENTED."""
import numpy as np
from sutra_core import priced_share
from text_core import (attention_z, coordination, effective_voices, reliability,
                       revise, route_text, source_noise, text_return)

COST = 0.0040

# T1: "Strong quarter: sales up 15%, margin improves, orders healthy"
# aspect: (expected, variance, [(day, origin, value, noise)], return per unit)
paper = source_noise(4.0, reliability(65, 90))       # a newspaper's track record
aspects = {
    "sales growth, %": (18.0, 4.0, [(0, "filing", 15.0, 0.25)], 0.0060),
    "margin, %":       (11.0, 0.36, [(0, "filing", 11.2, 0.01)], 0.0150),
    "order growth, %": (10.0, 25.0, [(0, "paper", 14.0, paper),
                                     (0.1, "paper", 14.0, paper)], 0.0010),
}
beliefs = {a: revise(m, v, claims) for a, (m, v, claims, _) in aspects.items()}
sens = [row[3] for row in aspects.values()]
revisions = [b["revision"] for b in beliefs.values()]
raw = float(np.dot(sens, revisions))
kappa = priced_share(pre_event_car=-0.002, full_effect=raw, mentions=0)
t1_mean, t1_var = text_return(sens, revisions, [b["var"] for b in beliefs.values()],
                              base_rate=0.0022, direction=np.sign(raw),
                              kappa=kappa, resid_sd=0.04)
t1 = route_text(t1_mean, coordination_score=0.05, new_origins=2, attention=1.2,
                split=0.4, round_trip_cost=COST)

# T2: 200 cheerful posts about a thinly traded company
rng = np.random.default_rng(0)
posts = [(f"b{i % 25}", rng.uniform(0, 6), f"text{i % 4}", int(rng.integers(1, 60)))
         for i in range(200)]
t2_coord = coordination(posts)
t2_voices = effective_voices([8] * 25)
t2_attention = attention_z(200, [3, 5, 2, 4, 6, 3, 4, 2, 5, 3])
t2 = route_text(0.05, t2_coord, new_origins=0, attention=t2_attention, split=0.0,
                round_trip_cost=COST)

if __name__ == "__main__":
    for name, b in beliefs.items():
        print(f"{name:16s} revision {b['revision']:+.2f}")
    print(f"T1 before discount {raw:+.4f}, priced share {kappa:.2f}, "
          f"mean {t1_mean:+.4f}, sd {t1_var ** 0.5:.4f}", t1)
    print(f"T2 coordination {t2_coord:.2f}, voices {t2_voices:.0f}, "
          f"attention {t2_attention:.1f}", t2)
    assert t1_mean < 0 and t1[0] == "FUNDAMENTAL"
    assert t2 == ("REJECT", ["MANIPULATION_RISK"])
