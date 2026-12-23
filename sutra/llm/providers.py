"""One class per AI company. Everything a company does in its own way sits here:
the address, the key, the shape of its request and the shape of its reply.

To add a company, write a class with `request` and `answer`, add it to PROVIDERS
and name it in config/models.yaml. Nothing else in the system changes."""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from ..config import MODELS
from ..schemas import validate
from .client import Completion

TRIES = 5


class ModelError(Exception):
    """The call failed for a reason a person has to fix."""


def secret(name, folder="."):
    """A key from the environment, else from the .env file, which git ignores."""
    if os.environ.get(name):
        return os.environ[name].strip()
    path = Path(folder) / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, equals, value = line.partition("=")
            if equals and key.strip().removeprefix("export ") == name:
                return value.strip().strip("\"'")
    raise ModelError(f"no key found. Make a file named .env in this folder with the line "
                     f"{name}=your-key")


def post(url, headers, body, timeout=120):
    """(status, text). Status 0 means that no answer came back."""
    request = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, reply.read().decode("utf-8")
    except urllib.error.HTTPError as problem:
        return problem.code, problem.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as problem:
        return 0, str(problem)


class HttpModel:
    """What every company's API has in common: speed limits, retries, errors."""
    family = ""

    def __init__(self, settings, send=post, sleep=time.sleep, clock=time.monotonic):
        self.model, self.thinking = settings["model"], settings["thinking"]
        self.thinking_room = settings["thinking_room"]
        self._gap = 60 / settings["requests_per_minute"]
        self._key_name, self._last = settings["key"], None
        self._send, self._sleep, self._clock = send, sleep, clock

    def request(self, key, instructions, data, schema, temperature, max_tokens):
        """(address, headers, body) in this company's format."""
        raise NotImplementedError

    def answer(self, reply):
        """A Completion from this company's reply."""
        raise NotImplementedError

    def complete(self, instructions, data, *, schema, temperature, max_tokens):
        key = secret(self._key_name)
        url, headers, body = self.request(key, instructions, data, schema, temperature,
                                          max_tokens + self.thinking_room)
        for attempt in range(TRIES):
            if self._last is not None:
                self._sleep(max(0.0, self._last + self._gap - self._clock()))
            self._last = self._clock()
            status, text = self._send(url, {"Content-Type": "application/json", **headers}, body)
            if status == 200:
                try:
                    return self.answer(json.loads(text))
                except (ValueError, KeyError, TypeError, AttributeError) as problem:
                    raise ModelError(f"{self.model} answered in a shape this code does not "
                                     f"know ({problem!r}): {text[:300]}") from problem
            text = text.replace(key, "(key)")            # never show a key in an error
            simpler = self.simplify(body, status, text)
            if simpler is not None:
                body = simpler
                continue
            if status not in (0, 408, 429, 500, 502, 503, 504) or "PerDay" in text:
                break
            if attempt < TRIES - 1:
                self._sleep(self.wait(text, attempt))
        raise ModelError(self.explain(status, text))

    def simplify(self, body, status, text):
        """A plainer request to try after this refusal, or None."""
        return None

    def wait(self, text, attempt):
        return 2.0 ** (attempt + 1)

    def explain(self, status, text):
        if status == 0:
            return f"no connection to {self.family}: {text[:200]}"
        return f"{self.model} refused the request ({status}): {text[:300]}"


class Gemini(HttpModel):
    """Google's Gemini API, with a key from AI Studio. The fields are those that
    Google's own Python library (google-genai 3.12) sends."""
    family = "gemini"
    ADDRESS = "https://generativelanguage.googleapis.com/v1/models/{}:generateContent"

    def request(self, key, instructions, data, schema, temperature, max_tokens):
        # No temperature: Gemini 3.6 and newer ignore it. A run is repeated from
        # its stored replies, not by asking again.
        settings = {"maxOutputTokens": max_tokens, "responseMimeType": "application/json",
                    "responseJsonSchema": _without_lengths(schema)}
        if self.thinking:
            settings["thinkingConfig"] = {"thinkingLevel": self.thinking.upper()}
        return self.ADDRESS.format(self.model), {"x-goog-api-key": key}, {
            "systemInstruction": {"role": "user", "parts": [{"text": instructions}]},
            "contents": [{"role": "user", "parts": [{"text": data}]}],
            "generationConfig": settings}

    def simplify(self, body, status, text):
        # Google refuses a reply format that is too rich for it. The format is also
        # in the instructions, and our client checks every reply, so it can go.
        settings = body["generationConfig"]
        if status == 400 and "responseJsonSchema" in settings and re.search(
                r"schema|too many states|constraint", text, re.IGNORECASE):
            return {**body, "generationConfig": {k: v for k, v in settings.items()
                                                 if k != "responseJsonSchema"}}
        return None

    def answer(self, reply):
        used = reply.get("usageMetadata", {})
        count = dict(tokens_in=used.get("promptTokenCount", 0),
                     tokens_out=used.get("candidatesTokenCount", 0)
                     + used.get("thoughtsTokenCount", 0))
        got = reply.get("modelVersion", self.model).removeprefix("models/")
        if not re.fullmatch(re.escape(self.model) + r"(-\d[\w-]*|-preview[\w-]*)?", got):
            # Google sends calls for a retired model to a newer one. Results from two
            # models must not be stored under one name.
            raise ModelError(f"asked for {self.model}, but {got} answered. Google has replaced "
                             f"the model: write {got} in config/models.yaml")
        if not reply.get("candidates"):
            reason = reply.get("promptFeedback", {}).get("blockReason", "no answer")
            return Completion("", **count, stopped=f"Google blocked the text ({reason})")
        first = reply["candidates"][0]
        text = "".join(part.get("text", "") for part in first.get("content", {}).get("parts", [])
                       if not part.get("thought"))
        reason = first.get("finishReason", "STOP")
        stopped = None
        if reason == "MAX_TOKENS":
            stopped = "the answer was cut off. Allow more output tokens"
        elif reason != "STOP":
            stopped = f"Google stopped the answer ({reason})"
        return Completion(text, **count, stopped=stopped)

    def wait(self, text, attempt):
        asked = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', text)
        return float(asked[1]) + 1 if asked else super().wait(text, attempt)

    def explain(self, status, text):
        try:
            said = json.loads(text)["error"]["message"].split("\n")[0]
        except (ValueError, KeyError, TypeError):
            said = text[:300]
        if "API_KEY_INVALID" in text or status in (401, 403):
            return f"Google did not accept the key in {self._key_name}: {said}"
        if status == 404:
            return (f"Google has no model named {self.model}. See the names in AI Studio and "
                    f"change config/models.yaml: {said}")
        if status == 429 and "PerDay" in text:
            return (f"today's free requests for {self.model} are used up. They come back at "
                    f"midnight in California: {said}")
        if status == 429:
            return (f"too many requests for {self.model}. Lower requests_per_minute in "
                    f"config/models.yaml: {said}")
        return super().explain(status, text)


def _without_lengths(schema):
    """Limits on the length of a list make a format much harder for Gemini."""
    if isinstance(schema, dict):
        return {k: _without_lengths(v) for k, v in schema.items() if k not in ("maxItems",
                                                                               "minItems")}
    return [_without_lengths(v) for v in schema] if isinstance(schema, list) else schema


PROVIDERS = {"gemini": Gemini}


def load_model(job="reader", path=MODELS, **options):
    """The model that config/models.yaml gives this job."""
    jobs = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    validate("models", jobs)
    if job not in jobs:
        raise ModelError(f"no job named {job} in models.yaml. Jobs: {', '.join(jobs)}")
    provider = jobs[job]["provider"]
    if provider not in PROVIDERS:
        raise ModelError(f"no code for {provider} yet. Known: {', '.join(PROVIDERS)}")
    return PROVIDERS[provider](jobs[job], **options)
