"""Loads the settings, and refuses a file with a typo or an unsafe value."""
import hashlib
import json
from pathlib import Path

import yaml

from ..schemas import validate

DEFAULT = Path(__file__).with_name("default.yaml")


class Config(dict):
    """The settings as plain nested dicts, plus a hash that names them."""

    @property
    def body(self):
        return json.dumps(self, sort_keys=True, separators=(",", ":"))

    @property
    def sha256(self):
        return hashlib.sha256(self.body.encode()).hexdigest()


def load_config(path=DEFAULT):
    config = Config(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    validate("config", config)
    return config
