"""Runs the event engine on the thirteen sample texts with your own model, in
memory, and says what it got right. Needs the examples folder and a key."""
import contextlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from . import clock
from .clean.companies import load_companies
from .clean.run import clean, documents
from .config import load_config, load_intake
from .connectors.text import TextIntake
from .db import Database
from .events.novelty import load_stories
from .events.run import run_events
from .events.show import show_stories, story_line
from .events.stage import Book
from .llm import Client, ModelError, load_model

EXAMPLES = Path(__file__).parents[1] / "examples"
DETAILS = "try-events.txt"
END = datetime(2026, 12, 22, 12, 0, tzinfo=clock.IST)


def prepare(db, now=lambda: END):
    """Loads and cleans the samples. Returns (intake settings, cleaning version)."""
    db.create_schema()
    intake = load_intake(EXAMPLES / "intake.yaml")
    # The samples are old texts, but each one is dated by its publication, as if
    # we had fetched it at once.
    intake["feeds"]["json"]["backfill_lag_hours"] = 0
    load_companies(db, EXAMPLES / "companies.yaml", now=lambda: END - timedelta(days=300))
    TextIntake(db, intake, now).add_file(EXAMPLES / "events" / "stories.json", "json", backfill=True)
    return intake, clean(db, intake, END)[0]


def judge(db, book, version, result):
    """[(what, right or not, what was found)]."""
    stories = load_stories(db, book, version, END).values()
    page = {d["doc_id"]: d["url"] for d in documents(db, version, END)}

    def about(url):
        """The stories that a text added a step to or supports."""
        return [s for s in stories for step in s.steps for e in step.evidence
                if page[e["doc_id"]].endswith(url)]

    seats = max((s for s in stories if s.kind == "policy.seats"), key=lambda s: len(s.steps),
                default=None)
    seen = [s.stage for s in seats.steps if "stage" in s.record["new"]] if seats else []
    wanted = ["failed", "introduced", "passed_one_house", "passed_both_houses", "notified"]
    yield ("the bill that failed and the bill that passed are one story, in order",
           seen == wanted, " > ".join(seen) or "no such story")
    evening = datetime(2026, 12, 1, 21, 0, tzinfo=clock.IST)
    then = [s.now.stage for s in load_stories(db, book, version, evening).values()
            if s.kind == "policy.seats"]
    yield ("on 1 December it had passed one house", then == ["passed_one_house"], ", ".join(then))

    order = about("daily.example/won")
    stages = [s.stage for s in order[0].steps if "stage" in s.record["new"]] if order else []
    yield ("a bid, then a win, in one story", stages == ["proposed", "agreed"], " > ".join(stages))
    yield ("two newspapers confirm the win", bool(order) and order[0].now.confirmed,
           story_line(order[0]) if order else "nothing found")
    money = [q["low"] for s in (order[0].steps if order else []) for q in s.record["quantities"]
             if q["unit"] == "INR"]
    yield ("Rs 155 crore is read as 1,550,000,000", 1.55e9 in money, str(money))

    plant = about("herald.example/plant")
    yield ("the order to the AI was cut out and logged", result.warnings == 1,
           f"{result.warnings} logged")
    yield ("the unnamed source alone confirms nothing",
           bool(plant) and not any(s.now.confirmed for s in plant),
           story_line(plant[0]) if plant else "nothing found")
    joke = about("blog.example/joke")
    yield ("the joke is not an event", not joke, story_line(joke[0]) if joke else "none")
    yield ("football was skipped without a request", result.skipped == 1, f"{result.skipped} skipped")
    hindi = [s for s in about("herald.example/hindi") if s.kind == "corporate.results"]
    yield ("the Hindi results were read", bool(hindi), story_line(hindi[0]) if hindi else "none")


def write_details(db, book, version, path):
    """The stories and every reply of the model, for finding out what went wrong.
    It holds only the sample texts, never a key."""
    titles = {d["doc_id"]: d["title"] for d in documents(db, version, END)}
    with Path(path).open("w", encoding="utf-8") as file, contextlib.redirect_stdout(file):
        show_stories(db, book, version, END)
        for row in db.query("SELECT prompt_name, model, doc_ids, request, reply, error FROM llm_call "
                            "ORDER BY called_at, call_key, attempt"):
            about = [titles[d] for d in json.loads(row["doc_ids"]) if d in titles]
            print(f"\n=== {row['prompt_name']}, {row['model']}: {about[0] if about else ''}")
            if row["prompt_name"] == "p12_story":
                print(json.loads(row["request"])["data"])
            print(row["reply"])
            if row["error"]:
                print(f"REJECTED: {row['error']}")


def main(model=None, book=None, config=None, details=DETAILS):
    """Returns True when everything was right."""
    if not (EXAMPLES / "events" / "stories.json").exists():
        print("the examples folder is missing. Run this from the repository")
        return False
    db, book, config = Database(), book or Book(), config or load_config()
    intake, version = prepare(db)
    try:
        model = model or load_model("reader")
    except ModelError as problem:
        print(f"it did not work: {problem}")
        return False
    client = Client(db, config)
    print(f"reading 13 sample texts with {model.model}. This takes a minute or two")
    result = run_events(db, intake, config, book, version, client, model, END)
    if result.stopped:
        print(f"it stopped early: {result.stopped}")
        return False
    right = 0
    checks = list(judge(db, book, version, result))
    for what, good, found in checks:
        right += good
        print(f"  {'right' if good else 'WRONG'}  {what}")
        if not good:
            print(f"         found: {found}")
    share = result.facts / max(1, result.facts + result.dropped)
    print(f"{right} of {len(checks)} right. {share:.0%} of {result.facts + result.dropped} facts "
          f"had a quote that is really in the text. {client.tokens_today()} tokens used")
    write_details(db, book, version, details)
    print(f"every reply is in {details}")
    return right == len(checks)
