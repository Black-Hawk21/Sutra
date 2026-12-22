"""JSON Schemas, and one function that checks an object against them."""
import json
from datetime import datetime
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

_formats = FormatChecker()


@_formats.checks("date-time", raises=ValueError)
def _date_time(value):
    # Without this, jsonschema accepts any text where the schema says date-time.
    return not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is not None


@cache
def load_schema(name):
    path = Path(__file__).with_name(f"{name}.schema.json")
    return json.loads(path.read_text(encoding="utf-8"))


def first_error(schema, value, show_value=True):
    """The first problem as text, or None when the value is valid. With
    show_value=False the text holds only the rule that was broken, so it can
    go back to a model without repeating words that came from outside."""
    errors = sorted(Draft202012Validator(schema, format_checker=_formats)
                    .iter_errors(value), key=lambda e: [str(p) for p in e.path])
    if not errors:
        return None
    error = errors[0]
    where = "/".join(str(p) for p in error.path) or "(top level)"
    if show_value:
        return f"{where}: {error.message}"
    return f"{where}: must satisfy {error.validator} {json.dumps(error.validator_value)}"


def validate(name, value):
    problem = first_error(load_schema(name), value)
    if problem:
        raise ValueError(f"not a valid {name}: {problem}")
