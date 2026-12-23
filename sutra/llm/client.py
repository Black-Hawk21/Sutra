"""The only way to call a language model (Section 22.2).

It checks each reply against a schema, retries once, then fails loudly. It
stores every request and reply. In replay mode it answers from the store and
never touches the network, so a run can be repeated exactly (ARC-2)."""
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Protocol

from jsonschema import Draft202012Validator

from .. import clock
from ..schemas import first_error
from .prompts import render

# Principle P1: models propose links and read text. A schema that asks for one
# of these is refused before anything is sent.
FORBIDDEN = {"probability", "direction", "position_size", "weight", "alpha",
             "expected_return", "mean_bps", "sd_bps", "price_target", "signal_class"}


STOPPED = "stopped: "


class ReplayMiss(Exception):
    """Replay mode was asked for a reply that was never stored."""


class InvalidReply(Exception):
    """The model broke the schema twice."""


class BudgetExceeded(Exception):
    """The call could pass today's token limit."""


@dataclass(frozen=True)
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd: float | None = None
    stopped: str | None = None         # why the model gave no full answer


class Provider(Protocol):
    """One model of one vendor. `instructions` belongs in the system part of
    the request and `data` in the user part. Give it no tools (Section 22.4)."""
    model: str

    def complete(self, instructions: str, data: str, *, schema: dict, temperature: float,
                 max_tokens: int) -> Completion: ...


class Client:
    def __init__(self, db, config, mode="record", now=clock.now):
        """mode "record": use a stored reply if there is one, else call the
        model. mode "replay": stored replies only."""
        if mode not in ("record", "replay"):
            raise ValueError(f"unknown mode {mode!r}")
        self.db, self.mode, self.now = db, mode, now
        self.daily_limit = config["budget"]["max_llm_tokens_per_day"]

    def ask(self, provider, prompt, schema, inputs=None, documents=None, sample=0,
            temperature=0.0, max_tokens=2000, sources=()):
        """Returns the reply as checked data. sample: which of several tries
        with the same question this is; each is stored on its own. sources: more
        texts whose words are in the question, so that they can be removed later."""
        Draft202012Validator.check_schema(schema)
        asked = _property_names(schema) & FORBIDDEN
        if asked:
            raise ValueError(f"a model must not set {sorted(asked)} (principle P1)")
        r = render(prompt, inputs, documents)
        instructions = (r.instructions + "\n\nReply with one JSON value that matches this "
                        "JSON Schema, and nothing else:\n" + json.dumps(schema, sort_keys=True))
        request = {"prompt": prompt, "version": r.version, "model": provider.model,
                   "sample": sample, "temperature": float(temperature), "max_tokens": max_tokens,
                   "instructions": instructions, "data": r.data}
        text = json.dumps(request, sort_keys=True, ensure_ascii=False)
        # The key covers the question, not the error text of a retry. That text
        # comes from a library and would change with its version.
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        error = None
        for attempt in (1, 2):
            row = self._stored(key, attempt)
            if row is None:
                if self.mode == "replay":
                    raise ReplayMiss(f"{prompt} v{r.version}, model {provider.model}, "
                                     f"sample {sample}, attempt {attempt}")
                data = r.data or "Answer now."
                if error:
                    data += f"\n\nYour last reply was rejected: {error[:500]}\nReply again."
                row = self._call(provider, instructions, data, temperature, max_tokens,
                                   dict(call_key=key, attempt=attempt, prompt_name=prompt,
                                        prompt_version=r.version, model=provider.model,
                                        sample=sample, doc_ids=json.dumps([*r.doc_ids, *sources]),
                                        request=text), schema)
            if (row["error"] or "").startswith(STOPPED):    # asking again will not help
                raise InvalidReply(f"{prompt}, model {provider.model}: {row['error']}")
            value, error = _parse(row["reply"], schema)
            if error is None:
                return value
        raise InvalidReply(f"{prompt}, model {provider.model}: {error}")

    def tokens_today(self):
        """Tokens used since midnight, Indian time."""
        start = datetime.combine(clock.ist_day(self.now()), clock_time(), clock.IST)
        rows = self.db.query("SELECT COALESCE(SUM(tokens_in + tokens_out), 0) AS used "
                             "FROM llm_call WHERE called_at >= :a AND called_at < :b",
                             a=start, b=start + timedelta(days=1))
        return int(rows[0]["used"])

    def export_calls(self, path):
        """Writes the stored calls as JSON lines, to use as a test fixture."""
        with Path(path).open("w", encoding="utf-8", newline="\n") as file:
            for row in self.db.query("SELECT * FROM llm_call ORDER BY call_key, attempt"):
                row["called_at"] = clock.utc_text(row["called_at"])
                file.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")

    def import_calls(self, path):
        with self.db.transaction():
            for line in Path(path).read_text(encoding="utf-8").split("\n"):
                if line:
                    row = json.loads(line)
                    row["called_at"] = datetime.fromisoformat(row["called_at"])
                    self.db.insert("llm_call", **row)

    def _stored(self, key, attempt):
        rows = self.db.query("SELECT reply, error FROM llm_call WHERE call_key = :key "
                             "AND attempt = :attempt", key=key, attempt=attempt)
        return rows[0] if rows else None

    def _call(self, provider, instructions, data, temperature, max_tokens, row, schema):
        # Three characters per token is on the safe side for English.
        worst = ((len(instructions) + len(data)) // 3 + max_tokens
                 + getattr(provider, "thinking_room", 0))
        used = self.tokens_today()
        if used + worst > self.daily_limit:
            raise BudgetExceeded(f"{used} tokens used today, this call may need {worst}, "
                                 f"the limit is {self.daily_limit}")
        start = time.perf_counter()
        done = provider.complete(instructions, data, schema=schema, temperature=temperature,
                                 max_tokens=max_tokens)
        error = STOPPED + done.stopped if done.stopped else _parse(done.text, schema)[1]
        self.db.insert("llm_call", **row, reply=done.text, error=error, tokens_in=done.tokens_in,
                       tokens_out=done.tokens_out, cost_usd=done.cost_usd,
                       seconds=time.perf_counter() - start, called_at=self.now())
        return {"reply": done.text, "error": error}


def _parse(reply, schema):
    """(value, None), or (None, what is wrong)."""
    fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*)\n\s*```\s*", reply, re.DOTALL)
    try:
        value = json.loads(fenced[1] if fenced else reply, parse_constant=_no_constant)
    except ValueError as problem:
        return None, f"not valid JSON: {problem}"
    problem = first_error(schema, value, show_value=False)
    return (None, problem) if problem else (value, None)


def _no_constant(name):
    raise ValueError(f"{name} is not allowed")


def _property_names(schema):
    """Every property name anywhere in a schema."""
    names = set()
    if isinstance(schema, dict):
        if isinstance(schema.get("properties"), dict):
            names |= set(schema["properties"])
        for part in schema.values():
            names |= _property_names(part)
    elif isinstance(schema, list):
        for part in schema:
            names |= _property_names(part)
    return names
