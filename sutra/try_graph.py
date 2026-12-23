"""Builds the map from twelve sample texts with your own model, in memory, and says what
it got right. Needs the examples folder and a key."""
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
from .graph.cards import card
from .graph.nodes import Nodes, Vocabulary, load_nodes
from .graph.run import run_graph
from .graph.show import names_of, sentence, show_card, show_links
from .graph.store import links
from .llm import Client, ModelError, load_model

EXAMPLES = Path(__file__).parents[1] / "examples"
DETAILS = "try-graph.txt"
START, END = datetime(2026, 1, 1, tzinfo=clock.IST), datetime(2026, 12, 22, 12, 0, tzinfo=clock.IST)
MOTORS, PARTS = "company:example-motors", "company:example-parts"


def prepare(db, vocabulary):
    """Loads and cleans the samples. Returns (intake settings, cleaning version)."""
    db.create_schema()
    intake = load_intake(EXAMPLES / "intake.yaml")
    intake["feeds"]["json"]["backfill_lag_hours"] = 0            # as if we had fetched each at once
    load_companies(db, EXAMPLES / "companies.yaml", now=lambda: START)
    load_nodes(db, vocabulary)
    TextIntake(db, intake, lambda: END).add_file(EXAMPLES / "graph" / "texts.json", "json", backfill=True)
    return intake, clean(db, intake, END)[0]


def judge(db, vocabulary, version):
    """[(what, right or not, what was found)]."""
    names, page = names_of(db), {d["doc_id"]: d["url"].partition("://")[2] for d in documents(db, version, END)}

    def known(when=END, **want):
        return [x for x in links(db, vocabulary, when) if x.status != "given" and all(getattr(x, k) == v for k, v in want.items())]

    def of(url):
        return [x for x in known() if any(page.get(p.doc_id) == url for p in x.proofs)]

    def told(found):
        return "; ".join(f"{sentence(x, names, vocabulary)} [{x.status}]" for x in found) or "no link"

    def check(what, good, found):
        return what, bool(good), told(found) if isinstance(found, list) else str(found)

    nodes = Nodes(db, vocabulary, END)
    thing = lambda name, kind: nodes.known(name, (kind,), f"{name} car SUV")
    mps = thing("members of parliament", "group")
    owned = known(src=mps, rel="OWNS")
    rates = [round(x.strength or 0, 3) for x in owned]
    yield check("24.5%, 13.2% and 12.1% of MPs own an Innova, a Fortuner and a Scorpio", rates == [0.245, 0.132, 0.121] and all(
        x.status == "measured" for x in owned), owned)
    fortuner = [x for x in owned if "fortuner" in x.dst]
    yield check("\"MPs\" and \"members of the Lok Sabha\" are one group", fortuner and len(
        {p.origin_id for p in fortuner[0].proofs}) == 2, fortuner)

    bought = [x for x in known(rel="BUYS") if "scorpio" in x.dst and x.src.startswith("body:")]
    money = [r["value"] for x in bought for r in db.query("SELECT value FROM edge_number WHERE edge_id = ANY(CAST(:i AS TEXT[])) "
                                                          "AND unit = 'INR'", i=x.edges)]
    yield check("Tamil Nadu bought 123 Scorpios for Rs 15.86 crore", bought and bought[0].strength == 123
                and any(abs(m - 1.586e8) < 1 for m in money), bought)
    given = [x for x in known(rel="SUPPLIED_WITH") if "scorpio" in x.dst and x.src.startswith("group:")]
    yield check("the state legislators were given them", given, given)
    early = [x for x in known(datetime(2026, 12, 2, 20, tzinfo=clock.IST)) if "scorpio" in x.dst]
    later = [x for x in known(datetime(2026, 12, 18, 20, tzinfo=clock.IST), rel="BUYS") if "scorpio" in x.dst]
    yield check("on 2 December nobody knew of the purchase, on 18 December we did", not early and later, early or later)

    c = card(db, vocabulary, MOTORS, END)
    share = {(x.rel, x.dst if x.src == MOTORS else x.src): (x.strength, next((c.pages.get(e) for e in x.edges if c.pages.get(e)), None))
             for x in c.links if x.strength is not None}
    wanted = {("MAKES", thing("SUVs", "product")): (0.62, 41), ("MAKES", thing("tractors", "product")): (0.24, 41),
              ("MAKES", thing("vehicle parts", "product")): (0.14, 41)}
    makes = [x for x in c.links if x.rel == "MAKES" and x.strength is not None]
    yield check("the card: SUVs 62%, tractors 24% and parts 14% of sales, on page 41", all(
        share.get(k) == v for k, v in wanted.items()), makes)
    inputs = [x for x in c.links if x.rel == "USES_INPUT"]
    yield check("the card: steel is 11% of cost, on page 88", share.get(("USES_INPUT", thing("steel", "input"))) == (0.11, 88), inputs)
    figures = {r["field"]: (r["value"], r["high"]) for r in c.others if r["value"] is not None}
    yield check("the card: a price of Rs 13.1 lakh and a margin of 14 to 22%", figures.get("price") == (1.31e6, 1.31e6)
                and figures.get("margin") == (0.14, 0.22), figures)
    yield check("dearer steel would hurt, cheaper steel would help", ("dearer steel", "line") in c.hurts
                and ("cheaper steel", "line") in c.helps, f"helps {c.helps[:6]}, hurts {c.hurts[:6]}")

    supply = known(src=PARTS, rel="SUPPLIES", dst=MOTORS)
    yield check("Example Parts supplies Example Motors: 40% of its sales, in two newspapers", supply and supply[0].strength == 0.4
                and supply[0].status == "supported", supply)
    rubber = lambda when: [x for x in known(when, src=MOTORS, rel="USES_INPUT") if "rubber" in x.dst]
    before, after = rubber(datetime(2026, 11, 1, tzinfo=clock.IST)), rubber(END)
    yield check("natural rubber was an input until the company said that it stopped", before and not after, after or before)
    rule = [x for x in of("ministry.example/airbags") if x.rel == "REQUIRES" and "airbag" in x.dst]
    yield check("the new norm makes airbags compulsory", rule, rule)
    hindi = [x for x in of("herald.example/hindi-steel") if thing("steel", "input") in (x.src, x.dst)]
    yield check("the Hindi text says that Example Motors needs steel", hindi, hindi)
    for what, url in (("a plan is not a link", "herald.example/plan"), ("a joke is not a link", "blog.example/state-bird"),
                      ("shares that move together are not a link", "daily.example/together")):
        yield check(what, not of(url), of(url))


def write_details(db, vocabulary, version, path):
    """The map, the card and every reply of the model. It holds only the sample texts,
    never a key."""
    titles = {d["doc_id"]: d["title"] for d in documents(db, version, END)}
    with Path(path).open("w", encoding="utf-8") as file, contextlib.redirect_stdout(file):
        show_links(db, vocabulary, END, limit=100)
        print()
        show_card(db, vocabulary, MOTORS, END)
        for row in db.query("SELECT status, detail, doc_id FROM graph_reading WHERE detail <> '' ORDER BY read_at, doc_id"):
            print(f"\n{row['status']} {titles[row['doc_id']]}: {row['detail']}")
        for row in db.query("SELECT doc_ids, model, prompt_name, reply, error FROM llm_call ORDER BY called_at, call_key, attempt"):
            about = [titles[d] for d in json.loads(row["doc_ids"]) if d in titles]
            print(f"\n=== {row['prompt_name']}, {row['model']}: {about[0] if about else ''}\n{row['reply']}")
            if row["error"]:
                print(f"REJECTED: {row['error']}")


def main(model=None, book=None, config=None, vocabulary=None, details=DETAILS):
    """Returns True when everything was right."""
    if not (EXAMPLES / "graph" / "texts.json").exists():
        print("the examples folder is missing. Run this from the repository")
        return False
    db, book, config, vocabulary = Database(), book or Book(), config or load_config(), vocabulary or Vocabulary()
    intake, version = prepare(db, vocabulary)
    try:
        model = model or load_model("reader")
    except ModelError as problem:
        print(f"it did not work: {problem}")
        return False
    client = Client(db, config)
    print(f"reading 12 sample texts with {model.model}. This takes a minute or two")
    result = run_graph(db, intake, book, vocabulary, version, client, model, END, now=lambda: END - timedelta(minutes=1))
    write_details(db, vocabulary, version, details)
    if result.stopped:
        print(f"it stopped early: {result.stopped}")
        return False
    right, checks = 0, list(judge(db, vocabulary, version))
    for what, good, found in checks:
        right += good
        print(f"  {'right' if good else 'WRONG'}  {what}")
        if not good:
            print(f"         found: {found}")
    print(f"{right} of {len(checks)} right. {result.links} links and {result.lines} lines of a card kept, {result.dropped} "
          f"dropped because the text does not show them. {client.tokens_today()} tokens used")
    if result.failed:
        print(f"{result.failed} replies did not have the right form, so those texts were not read")
    print(f"every reply is in {details}")
    return right == len(checks)
