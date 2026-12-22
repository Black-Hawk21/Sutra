"""Fills in a prompt, and keeps fetched text out of the instructions (EXT-5)."""
import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

HERE = Path(__file__).parents[1] / "prompts"
SLOT = re.compile(r"\{([a-z_]+)\}")          # {text}, but not {name, low, high}
TAG = re.compile(r"<(?=\s*/?\s*document\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Rendered:
    instructions: str      # ours: goes in the instruction part of the request
    data: str              # fetched text inside <document> tags, or empty
    version: int
    doc_ids: tuple[str, ...]


@cache
def template(name):
    versions = yaml.safe_load((HERE / "versions.yaml").read_text(encoding="utf-8"))
    text = (HERE / f"{name}.txt").read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != versions[name]["sha256"]:
        raise RuntimeError(f"prompt {name} changed: raise its version and update its "
                           "hash in versions.yaml")
    head, tag, tail = text.partition("<document ")
    return head.strip(), (tag + tail).strip(), versions[name]["version"]


def render(name, inputs=None, documents=None):
    """inputs: values we wrote ourselves. documents: anything that came from
    outside. Each goes only into its own part of the prompt."""
    inputs, documents = inputs or {}, documents or {}
    head, tail, version = template(name)
    for part, values, label in ((head, inputs, "inputs"), (tail, documents, "documents")):
        wanted = set(SLOT.findall(part))
        if wanted != set(values):
            raise ValueError(f"{name}: {label} must be exactly {sorted(wanted)}, "
                             f"got {sorted(values)}")
    # One pass each, so braces inside a document are never filled in.
    head = SLOT.sub(lambda m: str(inputs[m[1]]), head)
    tail = SLOT.sub(lambda m: _safe(m[1], documents[m[1]]), tail)
    ids = tuple(str(v) for k, v in documents.items() if k.endswith("_id"))
    return Rendered(head, tail, version, ids)


def _safe(slot, value):
    if slot.endswith("_id"):
        if not re.fullmatch(r"[\w.:\-]+", str(value)):
            raise ValueError(f"unsafe document id {value!r}")
        return str(value)
    # A document must not be able to close its own tag and start giving orders.
    return TAG.sub("&lt;", str(value))
