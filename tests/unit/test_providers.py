"""Gemini's formats, without a network and without a key. The replies follow
Google's API reference. No real model was called."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from sutra import try_model
from sutra.config import load_config
from sutra.db import Database
from sutra.llm import Client, InvalidReply, ModelError, load_model
from sutra.llm.providers import Gemini, post, secret

KEY = "test-key-0123456789"
SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string"}}, "required": ["verdict"]}
SETTINGS = dict(provider="gemini", model="gemini-3.5-flash-lite", key="GEMINI_API_KEY",
                requests_per_minute=10, thinking=None, thinking_room=0)


def reply(text='{"verdict": "supports"}', finish="STOP", version="gemini-3.5-flash-lite", **more):
    return 200, json.dumps({
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]},
                        "finishReason": finish, "index": 0}],
        "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 9,
                          "thoughtsTokenCount": 3, "totalTokenCount": 62},
        "modelVersion": version, **more})


def error(code, message, status="", *details):
    return code, json.dumps({"error": {"code": code, "message": message, "status": status,
                                       "details": list(details)}})


class World:
    """A pretend network and a pretend clock."""

    def __init__(self, *replies, **settings):
        self.replies, self.sent, self.time, self.slept = list(replies), [], 0.0, []
        self.model = Gemini({**SETTINGS, **settings}, self.send, self.sleep, lambda: self.time)

    def send(self, url, headers, body):
        self.sent.append((url, headers, body))
        return self.replies.pop(0)

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.time += seconds

    def ask(self, **k):
        return self.model.complete("RULES", "DATA", **{**dict(schema=SCHEMA, temperature=0,
                                                              max_tokens=500), **k})


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)


# ---------- the format ----------
def test_the_request_is_the_one_googles_library_sends():
    world = World(reply(), thinking="low", thinking_room=1000)
    world.ask()
    (url, headers, body), = world.sent
    assert url == ("https://generativelanguage.googleapis.com/v1/models/"
                   "gemini-3.5-flash-lite:generateContent")
    assert headers["x-goog-api-key"] == KEY and KEY not in url
    assert body == {
        "systemInstruction": {"role": "user", "parts": [{"text": "RULES"}]},
        "contents": [{"role": "user", "parts": [{"text": "DATA"}]}],
        "generationConfig": {"maxOutputTokens": 1500, "responseMimeType": "application/json",
                             "responseJsonSchema": SCHEMA,
                             "thinkingConfig": {"thinkingLevel": "LOW"}}}


def test_the_reply_is_read():
    done = World(reply()).ask()
    assert (done.text, done.tokens_in, done.tokens_out, done.stopped) == (
        '{"verdict": "supports"}', 50, 12, None)


def test_thoughts_are_not_part_of_the_answer():
    status, text = reply()
    body = json.loads(text)
    body["candidates"][0]["content"]["parts"].insert(0, {"text": "Hmm...", "thought": True})
    assert World((200, json.dumps(body))).ask().text == '{"verdict": "supports"}'


def test_a_quietly_replaced_model_is_noticed():
    """In October 2026 Google began to answer gemini-3.5-flash with 3.6."""
    with pytest.raises(ModelError, match="write gemini-3.6-flash in"):
        World(reply(version="gemini-3.6-flash"), model="gemini-3.5-flash").ask()
    World(reply(version="models/gemini-3.5-flash-lite-001")).ask()        # the same model


@pytest.mark.parametrize("answer, words", [
    ((200, '{"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}'), "PROHIBITED_CONTENT"),
    (reply("", "SAFETY"), "SAFETY"), (reply('{"verd', "MAX_TOKENS"), "cut off")])
def test_an_answer_that_was_stopped_says_why_and_is_not_asked_again(answer, words):
    world, db = World(answer), Database()
    db.create_schema()
    question = dict(prompt="p4_judge", schema=SCHEMA, inputs={"claim": "c"},
                    documents={"doc_id": "d", "passage": "p"})
    for mode in ("record", "replay"):
        with pytest.raises(InvalidReply, match=words):
            Client(db, load_config(), mode=mode).ask(world.model, **question)
    assert len(world.sent) == 1


def test_a_strange_reply_is_reported_and_not_guessed_at():
    with pytest.raises(ModelError, match="shape"):
        World((200, '["new format"]')).ask()


# ---------- limits and errors ----------
def test_calls_are_spaced_out():
    world = World(reply(), reply(), requests_per_minute=10)
    world.ask()
    world.ask()
    assert world.slept == [6.0]


def test_a_busy_minute_is_waited_out_as_long_as_google_asks():
    busy = error(429, "Quota exceeded", "RESOURCE_EXHAUSTED",
                 {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"})
    world = World(busy, (503, "overloaded"), (0, "connection reset"), reply())
    assert world.ask().text
    assert 18.0 in world.slept and len(world.sent) == 4


def test_a_used_up_day_is_not_retried():
    day = error(429, "Quota exceeded", "RESOURCE_EXHAUSTED",
                {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]})
    world = World(day)
    with pytest.raises(ModelError, match="today's free requests"):
        world.ask()
    assert len(world.sent) == 1


@pytest.mark.parametrize("answer, words", [
    (error(400, "API key not valid.", "INVALID_ARGUMENT", {"reason": "API_KEY_INVALID"}),
     "did not accept the key in GEMINI_API_KEY"),
    (error(404, "models/x is not found", "NOT_FOUND"), "no model named"),
    (error(400, "Unknown field", "INVALID_ARGUMENT"), "Unknown field")])
def test_errors_say_what_to_do(answer, words):
    with pytest.raises(ModelError, match=words):
        World(answer).ask()


def test_a_format_too_rich_for_google_is_left_to_our_own_check():
    world = World(error(400, "The specified schema produces a constraint that has too many states"),
                  reply())
    rich = {"type": "array", "maxItems": 6, "items": SCHEMA}
    assert world.ask(schema=rich).text
    first, second = (body["generationConfig"] for _, _, body in world.sent)
    assert first["responseJsonSchema"] == {"type": "array", "items": SCHEMA}
    assert "responseJsonSchema" not in second and second["responseMimeType"] == "application/json"


def test_it_gives_up_after_five_tries():
    world = World(*[(500, "oops")] * 9)
    with pytest.raises(ModelError, match="500"):
        world.ask()
    assert len(world.sent) == 5


def test_the_key_never_shows_in_an_error():
    with pytest.raises(ModelError) as caught:
        World(error(400, f"bad request with {KEY}")).ask()
    assert KEY not in str(caught.value) and "(key)" in str(caught.value)


# ---------- the key ----------
def test_the_key_comes_from_the_environment_or_a_file(monkeypatch, tmp_path):
    assert secret("GEMINI_API_KEY", tmp_path) == KEY
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ModelError, match=".env"):
        secret("GEMINI_API_KEY", tmp_path)
    (tmp_path / ".env").write_text('# my keys\nOTHER=1\nGEMINI_API_KEY = "abc"\n')
    assert secret("GEMINI_API_KEY", tmp_path) == "abc"


def test_git_ignores_the_key_file():
    root = Path(__file__).parents[2]
    assert ".env" in (root / ".gitignore").read_text().split()


# ---------- settings ----------
def test_your_model_settings_are_valid():
    """Reads the file you edit. If it fails, the message says what to look at."""
    assert load_model("reader").model and load_model("checker").model


def test_another_company_needs_only_a_class(tmp_path, monkeypatch):
    from sutra.llm import providers

    class Other(providers.HttpModel):
        family = "other"

        def request(self, key, instructions, data, schema, temperature, max_tokens):
            return "https://other.example/chat", {"Authorization": f"Bearer {key}"}, {
                "messages": [instructions, data], "limit": max_tokens}

        def answer(self, reply):
            return providers.Completion(reply["say"], reply["in"], reply["out"])
    monkeypatch.setitem(providers.PROVIDERS, "other", Other)
    path = tmp_path / "models.yaml"
    line = json.dumps({**SETTINGS, "provider": "other", "model": "o-1"})
    path.write_text(f"reader: {line}\nchecker: {line}\n")
    model = load_model("checker", path, send=lambda url, headers, body: (
        200, json.dumps({"say": '{"verdict": "supports"}', "in": 5, "out": 2})))
    assert model.complete("R", "D", schema=SCHEMA, temperature=0, max_tokens=9).tokens_in == 5
    path.write_text(path.read_text().replace('"other"', '"nobody"'))
    with pytest.raises(ModelError, match="no code for nobody"):
        load_model("reader", path)


# ---------- end to end ----------
def test_try_model_counts_right_answers(capsys):
    def verdict(kind, text):
        return reply(json.dumps({"verdict": kind, "quote": text[:20]}))
    texts = [text for text, _ in try_model.CASES]
    for third in ("unrelated", "contradicts"):         # the second is what Gemini really said
        good = World(*map(verdict, ("supports", "contradicts", third), texts))
        assert try_model.main("reader", good.model)
    bad = World(*(verdict("supports", text) for text in texts))
    assert not try_model.main("reader", bad.model)
    lost = World(error(404, "not found"))
    assert not try_model.main("reader", lost.model)
    shown = capsys.readouterr().out
    assert "3 of 3 right" in shown and "1 of 3 right" in shown and "it did not work" in shown


def test_the_real_sender_against_a_local_server(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            code = 200 if self.headers["x-goog-api-key"] == "right" else 403
            text = json.dumps({"echo": body, "note": "बिक्री"}, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        status, text = post(url, {"x-goog-api-key": "right"}, {"a": 1})
        assert status == 200 and json.loads(text) == {"echo": {"a": 1}, "note": "बिक्री"}
        assert post(url, {"x-goog-api-key": "wrong"}, {})[0] == 403
    finally:
        server.shutdown()
        server.server_close()
    assert post(url, {}, {}, timeout=2)[0] == 0
