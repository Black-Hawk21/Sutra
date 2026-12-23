"""The fixed lists of the claim reader. All numbers come from config/claims.yaml."""
import json
from pathlib import Path

import yaml

from ..schemas import validate

DEFAULT = Path(__file__).parents[1] / "config" / "claims.yaml"
LEVEL, GROWTH, POINTS, PERCENT = "level", "growth", "points", "percent"
OFFICIAL = ("official", "measured")
EXPECTS = ("guidance", "forecast", "opinion")        # these look ahead or judge


class Lists:
    def __init__(self, path=DEFAULT):
        # Through JSON, so that the levels -2..2 become text keys like the rest.
        self.body = json.loads(json.dumps(yaml.safe_load(Path(path).read_text(encoding="utf-8"))))
        validate("claims", self.body)
        self.aspects, self.measures = self.body["aspects"], self.body["measures"]
        self.reading, self.extra = self.body["reading"], self.body["extra_noise"]
        for name, about in self.measures.items():
            if about["aspect"] not in self.aspects:
                raise ValueError(f"claims.yaml: {name} has the unknown aspect {about['aspect']}")
        for group, records in self.body["start_records"].items():
            if any(right > total for right, total in records.values()):
                raise ValueError(f"claims.yaml: a start record in {group} is right more often than asked")

    def timeless(self, aspect):
        return not self.aspects[aspect].get("period", True)

    def believed(self, aspect):
        return self.aspects[aspect].get("belief", True)

    def start_record(self, kind, modality):
        """[right, out of] for a kind of speaker or publisher nobody has checked yet."""
        records = self.body["start_records"][group_of(modality)]
        return records.get(kind, records["person"])

    def spread(self, topic, name, mean, rubric_noise=1.0):
        """A standard deviation from the units table: start, noise or exact."""
        unit = unit_of(topic)
        if unit == LEVEL:
            return {"start": 1.0, "noise": rubric_noise ** 0.5, "exact": 0.5}[name]
        swing = self.about(topic).get("swing", 1.0) if name == "start" else 1.0
        if unit in self.body["units"] and unit != "size":
            return self.body["units"][unit][name] * swing
        return self.body["units"]["size"][name] * abs(mean) * swing

    def about(self, topic):
        """The settings of the measure a topic is about. Empty for a level."""
        return {} if unit_of(topic) == LEVEL else self.measures.get(topic.partition(",")[0], {})

    def good(self, topic):
        """+1 when more is better for the company, -1 when less is, 0 when neither."""
        return {"up": 1, "down": -1, "none": 0}[self.about(topic).get("good", "up")]

    # ---------- the lists as the prompt shows them ----------
    def aspect_list(self):
        return "\n".join(f"- {name}: {about['means']}" for name, about in self.aspects.items())

    def measure_list(self):
        return "\n".join(f"- {name} [{about['aspect']}]" for name, about in self.measures.items())

    def rubric(self):
        return "\n".join(f"{int(level):+d}: {means}" for level, means in self.body["levels"].items())


def unit_of(topic):
    """The unit in "revenue, growth on the period before / suv"."""
    return topic.partition(", ")[2].partition(" / ")[0].partition(" on the period")[0]


def group_of(modality):
    """Facts and predictions of one source are judged apart: a newspaper can report
    well and predict badly."""
    return "expects" if modality in EXPECTS else "says"
