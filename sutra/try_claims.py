"""Runs the claim reader on the fourteen sample texts with your own model, in memory,
and says what it got right. Needs the examples folder and a key."""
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
from .events.stage import Book
from .llm import Client, ModelError, load_model
from .text.claims import BESIDE
from .text.lists import Lists
from .text.run import run_claims
from .text.show import claims_of, show_beliefs, show_claims

EXAMPLES = Path(__file__).parents[1] / "examples"
DETAILS = "try-claims.txt"
END = datetime(2026, 12, 22, 12, 0, tzinfo=clock.IST)
MOTORS, PARTS = "company:example-motors", "company:example-parts"


def prepare(db):
    """Loads and cleans the samples. Returns (intake settings, cleaning version)."""
    db.create_schema()
    intake = load_intake(EXAMPLES / "intake.yaml")
    # Each text is dated by its publication, as if we had fetched it at once.
    intake["feeds"]["json"]["backfill_lag_hours"] = 0
    load_companies(db, EXAMPLES / "companies.yaml", now=lambda: END - timedelta(days=300))
    TextIntake(db, intake, lambda: END).add_file(EXAMPLES / "claims" / "texts.json", "json", backfill=True)
    return intake, clean(db, intake, END)[0]


def judge(db, version, result, lists):
    """[(what, right or not, what was found)]."""
    page = {d["doc_id"]: d["url"].partition("://")[2] for d in documents(db, version, END)}
    claims = claims_of(db, END)

    def about(url, company=None, **want):
        return [c for c in claims if page[c["doc_id"]] == url and (company in (None, c["company_id"]))
                and all(c[k] == v for k, v in want.items())]

    def told(found):
        return "; ".join(f"{c['topic']} {c['value']:g} ({c['period']}), {c['modality']} by "
                         f"{c['speaker'] or c['outlet']}, {c['effect']} {c['reason']}" for c in found) or "no claim"

    def check(what, good, found):
        return what, bool(good), told(found)

    growth = lambda url, company: about(url, company, topic="revenue, growth", value=15.0, period="FY2027-Q2")
    good, bad = growth("daily.example/motors-q2", MOTORS), growth("daily.example/parts-q2", PARTS)
    yield check("15% growth is good news where 10 to 12% was expected", good and (good[0]["revision"] or 0) > 0, good)
    yield check("15% growth is bad news where 18% was promised", bad and (bad[0]["revision"] or 0) < 0, bad)
    beside = [c for c in about("daily.example/motors-q2") if c["value"] == 12.0]
    before = good[0]["mean"] - good[0]["revision"] if good and good[0]["revision"] is not None else 0
    wanted = 12 if lists.body["use_expectations_quoted_beside_the_result"] else 10
    yield check("the result is measured against the 12% that analysts had expected",
                beside and all(BESIDE in c["marks"] for c in beside) and before == wanted, beside)
    margin = about("daily.example/motors-q2", MOTORS, aspect="margin")
    yield check("the margin of the September quarter is 12.2%, up 1.2 points", {("percent", 12.2), ("points", 1.2)}
                <= {(c["unit"], round(c["value"], 6)) for c in margin if c["period"] == "FY2027-Q2"}, margin)
    loss = about("daily.example/parts-q2", PARTS, unit="INR")
    yield check("a loss of Rs 40 crore is -400,000,000", any(c["value"] == -4e8 for c in loss), loss)
    last = about("daily.example/parts-q1", PARTS, unit="INR")
    yield check("Rs 640 crore is this year's figure and Rs 580 crore last year's",
                {("FY2027-Q1", 6.4e9), ("FY2026-Q1", 5.8e9)} == {(c["period"], c["value"]) for c in last}, last)
    debt = [c for c in claims if page[c["doc_id"]].endswith("/debt")]
    yield check("the debt is Rs 900 crore, and not the Rs 500 crore that was repaid",
                [c["value"] for c in debt if c["unit"] == "INR"] == [9e9], debt)
    yield check("the agency story in two papers was read once", debt and len({c["doc_id"] for c in debt}) == 1
                and result.copies == 1, debt)
    season = about("herald.example/season", MOTORS, aspect="margin")
    yield check("the bad forecast belongs to the analyst, not to the cheerful paper", season and all(
        c["speaker_kind"] == "house" and c["modality"] in ("forecast", "opinion") for c in season), season)
    november = about("exchange.example/motors-november", MOTORS, unit="growth")
    whole = [c["value"] for c in november if "/" not in c["topic"]]
    yield check("SUV sales (+30%) are kept apart from all sales (+6%)", whole == [6.0] and any(
        c["value"] == 30.0 and "suv" in c["topic"].lower() for c in november), november)
    talks = about("herald.example/talks")
    yield check("the rumour is held apart", talks and all(c["effect"] == "held" for c in talks), talks)
    price = about("daily.example/price")
    yield check("a text that only repeats a share price has no claim", not price, price)
    joke = about("blog.example/politicians")
    yield check("the joke changes no belief", all(c["modality"] == "joke" for c in joke), joke)
    hindi = about("herald.example/hindi-parts", PARTS, unit="growth")
    yield check("the Hindi text says that sales fell 12%", any(
        c["value"] == -12.0 and c["period"] == "2026-11" for c in hindi), hindi)
    mixed = about("blog.example/mast", MOTORS, aspect="margin")
    yield check("\"margin gira\" is a worse margin", mixed and all(c["lean"] < 0 for c in mixed), mixed)


def write_details(db, lists, config, version, path):
    """The claims, the beliefs and every reply of the model, for finding out what went
    wrong. It holds only the sample texts, never a key."""
    titles = {d["doc_id"]: d["title"] for d in documents(db, version, END)}
    with Path(path).open("w", encoding="utf-8") as file, contextlib.redirect_stdout(file):
        show_claims(db, END)
        show_beliefs(db, lists, config, END)
        for row in db.query("SELECT doc_ids, model, reply, error FROM llm_call ORDER BY called_at, call_key, attempt"):
            about = [titles[d] for d in json.loads(row["doc_ids"]) if d in titles]
            print(f"\n=== {row['model']}: {about[0] if about else ''}\n{row['reply']}")
            if row["error"]:
                print(f"REJECTED: {row['error']}")


def main(model=None, book=None, config=None, lists=None, details=DETAILS):
    """Returns True when everything was right."""
    if not (EXAMPLES / "claims" / "texts.json").exists():
        print("the examples folder is missing. Run this from the repository")
        return False
    db, book, config, lists = Database(), book or Book(), config or load_config(), lists or Lists()
    intake, version = prepare(db)
    try:
        model = model or load_model("reader")
    except ModelError as problem:
        print(f"it did not work: {problem}")
        return False
    client = Client(db, config)
    print(f"reading 14 sample texts with {model.model}. This takes a minute or two")
    result = run_claims(db, intake, config, book, lists, version, client, model, END)
    write_details(db, lists, config, version, details)
    if result.stopped:
        print(f"it stopped early: {result.stopped}")
        return False
    right, checks = 0, list(judge(db, version, result, lists))
    for what, good, found in checks:
        right += good
        print(f"  {'right' if good else 'WRONG'}  {what}")
        if not good:
            print(f"         found: {found}")
    print(f"{right} of {len(checks)} right. {result.claims} claims kept, {result.dropped} dropped because their words "
          f"are not in the text. {result.audited} texts read again with names hidden. "
          f"{client.tokens_today()} tokens used")
    if result.failed:
        print(f"{result.failed} replies did not have the right form, so those texts were not read")
    print(f"every reply is in {details}")
    return right == len(checks)
