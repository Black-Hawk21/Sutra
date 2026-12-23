"""An INVENTED market in which the truth is known, to see whether the ladder can tell
a good method from a poor one. It holds the very problems the text engine is built
for (results that were foreseen, loud and careless outlets), so it proves that the
machinery works. It says nothing about real returns."""
from datetime import date, timedelta

import numpy as np

from ..core.text_core import reliability, revise, source_noise
from ..validate.event_study import Outcome
from .baselines import BAD, GOOD, word_list
from .observations import Row

KINDS = {"corporate.results": 0.004, "corporate.capital": 0.006, "corporate.product": -0.003}
OUTLETS = {"careful paper": (0.4, 96, 100), "usual paper": (1.2, 80, 100), "loud site": (3.0, 52, 100)}


def pretend_rows(days=700, a_day=5, foreseen=1.0, seed=7):
    """One Row per company-day. foreseen: how much of a result people expected already.
    The spread of the true surprise is 1."""
    rng = np.random.default_rng(seed)
    good, bad = sorted(w for w in GOOD if w.isascii()), sorted(w for w in BAD if w.isascii())
    names, share = list(OUTLETS), np.array([0.2, 0.4, 0.4])
    rows = []
    for day in range(days):
        shared = rng.normal(0, 0.008)                       # moves every share on the day
        for company in rng.choice(60, a_day, replace=False):
            kind = str(rng.choice(list(KINDS)))
            expected, surprise = rng.normal(0, foreseen), rng.normal()
            result = expected + surprise
            told = [(name, result + rng.normal(0, OUTLETS[name][0]))
                    for name in rng.choice(names, rng.integers(1, 5), p=share)]
            belief = revise(expected, 1.0, [
                (0, i, value, source_noise(0.16, reliability(*OUTLETS[name][1:])))
                for i, (name, value) in enumerate(told)])
            tone = float(np.mean([value for _, value in told]))
            text = " ".join([*rng.choice(good, max(1, round(4 + 2 * tone))),
                             *rng.choice(bad, max(1, round(4 - 2 * tone))), "company", "said"])
            moment = date(2023, 1, 2) + timedelta(days=day)
            row = Row(f"company:{company}", day, moment, None, kind, int(np.sign(tone)), text)
            row.scores["word list"] = word_list(text)
            row.claims = {"sales": tone}
            row.surprises = {"sales": tone - expected}
            row.revisions = {"sales": belief["revision"]}
            row.variances = {"sales": belief["var"]}
            row.new, row.size = len(told), float(np.exp(rng.normal(18, 1)))
            size = 0.010 * surprise + KINDS[kind] * row.direction
            for horizon in (1, 5, 20):
                after = size + shared + rng.normal(0, 0.012 * horizon ** 0.5)
                row.outcomes[horizon] = Outcome(0.5 * size, 1.5 * size, after, after, moment)
            rows.append(row)
    return rows
