"""The fixed lists of event classes and stages, and what each stage is worth
(Section 7.2). All numbers come from config/events.yaml."""
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..schemas import validate

DEFAULT = Path(__file__).parents[1] / "config" / "events.yaml"
FAILED, UNKNOWN = "failed", "unknown"


@dataclass(frozen=True)
class Stage:
    name: str
    rank: int                  # place on its ladder. "failed" has none: -1
    probability: float
    before: float
    needs: str                 # official, or any


class Book:
    def __init__(self, path=DEFAULT):
        self.body = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        validate("events", self.body)
        self.classes, self.reading = self.body["classes"], self.body["reading"]
        self._stages = {}
        for name, rungs in self.body["ladders"].items():
            chances = [r["probability"] for r in rungs]
            if chances != sorted(chances) or any(r["before"] > r["probability"] for r in rungs):
                raise ValueError(f"events.yaml: chances on the ladder {name} must rise")
            self._stages[name] = {r["stage"]: Stage(r["stage"], i, r["probability"], r["before"],
                                                    r["needs"]) for i, r in enumerate(rungs)}
            self._stages[name][FAILED] = Stage(FAILED, -1, self.body["failed"]["probability"], 0.0,
                                               self.body["failed"]["needs"][name])
        for kind, about in self.classes.items():
            if about["ladder"] not in self._stages or family(kind) not in self.body["story_days"]:
                raise ValueError(f"events.yaml: {kind} has no ladder or no story_days")

    def ladder(self, kind):
        return self.classes[kind]["ladder"]

    def stage(self, kind, name):
        """The stage, or None when this class cannot reach it."""
        return self._stages[self.ladder(kind)].get(name)

    def stage_names(self):
        return list(dict.fromkeys(s for stages in self._stages.values() for s in stages))

    def before_failing(self, kind):
        """The chance before a failure when we saw no earlier step: that of the
        last stage that can still go either way."""
        return max(s.probability for s in self._stages[self.ladder(kind)].values()
                   if s.probability <= 0.5)

    def story_days(self, kind):
        return self.body["story_days"][family(kind)]

    # ---------- the lists as the prompt shows them ----------
    def class_list(self):
        return "\n".join(f"- {kind} [{about['ladder']}]: {about['means'].lstrip('* ')}"
                         for kind, about in self.classes.items())

    def stage_list(self):
        lines = [f"- [{name}] {r['stage']}: {r['means']}"
                 for name, rungs in self.body["ladders"].items() for r in rungs]
        return "\n".join([*lines, f"- [any] failed: {self.body['failed']['means']}"])


def family(kind):
    return kind.partition(".")[0]


def enough(needs, sources):
    """Does the evidence show that this stage was reached? sources: {(tier,
    origin)} of texts that may be used as evidence. Copies share one origin."""
    if any(tier == "official" for tier, _ in sources):
        return True
    if needs == "official":
        return False
    return (any(tier == "measured" for tier, _ in sources)
            or len({origin for tier, origin in sources if tier == "news"}) >= 2)
