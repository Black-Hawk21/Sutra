"""The daily job: read what is new, clean it, find the events and the claims, check it."""
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import clock
from .clean.companies import DEFAULT as COMPANIES
from .clean.companies import load_companies
from .clean.entities import makers_of
from .clean.run import clean, documents, mentions
from .config import load_config
from .connectors.nse import NseIntake
from .connectors.text import FeedOff, TextIntake
from .events.run import Result, run_events
from .events.stage import Book
from .graph.nodes import Vocabulary
from .graph.run import Result as GraphResult
from .graph.run import run_graph
from .llm import Client, ModelError, load_model
from .text.lists import Lists
from .text.run import Result as TextResult
from .text.run import run_claims
from .validate.quality import run_checks


@dataclass
class Report:
    text: dict = field(default_factory=dict)          # feed: counts
    off: dict = field(default_factory=dict)           # feed: why it was not read
    nse: dict = field(default_factory=dict)           # file: counts or problem
    cleaned: int = 0
    documents: int = 0
    origins: int = 0
    companies: Counter = field(default_factory=Counter)
    checks: list = field(default_factory=list)
    events: Result = field(default_factory=Result)
    claims: TextResult = field(default_factory=TextResult)
    graph: GraphResult = field(default_factory=GraphResult)
    notes: list = field(default_factory=list)


def run_daily(db, intake, inbox=None, nse=None, backfill=False, as_of=None,
              companies=COMPANIES, now=clock.now, model="reader", read_limit=None, config=None,
              book=None, lists=None, vocabulary=None):
    """model: a job in models.yaml, a model object, or None to leave the AI out."""
    db.create_schema()
    load_companies(db, companies, now)
    report = Report()
    for folder, holds in ((inbox, "Put news files in {0}/json and typed notes in {0}/typed"),
                          (nse, "Put NSE's price and action files there")):
        if folder and not any(p.is_file() for p in Path(folder).rglob("*")):
            state = "is empty" if Path(folder).is_dir() else "does not exist"
            report.notes.append(f"the folder {folder} {state}, so there is nothing to read. "
                                + holds.format(folder))
    if inbox:
        report.text, report.off = TextIntake(db, intake, now).add_folder(inbox, backfill)
    if nse:
        try:
            report.nse = NseIntake(db, intake, now).add_folder(nse, backfill)
        except FeedOff as reason:
            report.off["nse"] = str(reason)
    as_of = as_of or now()
    version, report.cleaned = clean(db, intake, as_of)
    docs = documents(db, version, as_of)
    report.documents, report.origins = len(docs), len({d["origin_id"] for d in docs})
    maker = makers_of(db, as_of)
    seen = {(m["doc_id"], maker.get(m["entity_id"], m["entity_id"]))
            for m in mentions(db, version, as_of)}
    report.companies = Counter(company for _, company in sorted(seen))
    config = config or load_config()
    problem = ""
    if isinstance(model, str):
        try:
            model = load_model(model)
        except ModelError as reason:
            model, problem = None, str(reason)
    client, book, lists = Client(db, config, now=now), book or Book(), lists or Lists()
    report.events = run_events(db, intake, config, book, version, client, model, as_of, read_limit, now)
    report.events.stopped = report.events.stopped or problem
    report.claims = run_claims(db, intake, config, book, lists, version, client, model, as_of, read_limit, now)
    report.graph = run_graph(db, intake, book, vocabulary or Vocabulary(), version, client, model, as_of, read_limit, now)
    report.checks = run_checks(db, intake, version, as_of, now)
    return report


def show(report):
    for note in report.notes:
        print(f"NOTE    {note}")
    for feed, count in report.text.items():
        print(f"text    {feed}: {count['new']} new, {count['seen']} seen before, "
              f"{count['refused']} refused")
    for name, result in report.nse.items():
        words = result if isinstance(result, str) else ", ".join(
            f"{n} {k.replace('_', ' ')}" for k, n in result.items() if n)
        print(f"nse     {name}: {words}")
    for reason in report.off.values():
        print(f"OFF     {reason}")
    print(f"clean   {report.cleaned} cleaned now. In all, {report.documents} texts from "
          f"{report.origins} independent origins")
    if report.companies:
        print("about   " + ", ".join(f"{c.partition(':')[2]} ({n})"
                                    for c, n in report.companies.most_common(8)))
    e = report.events
    print(f"events  {len(e.new_steps)} new steps from {e.read} texts read. {e.copies} copies and "
          f"{e.skipped} texts on other subjects cost no request")
    for amount, words in (
            (e.failed, "texts could not be read"), (e.review, "readings wait for a person to look at"),
            (e.warnings, "sentences aimed at the AI were cut out"),
            (e.not_allowed, "texts are from feeds with send_to_ai: false"),
            (e.waiting, "texts wait for the next run")):
        if amount:
            print(f"        {amount} {words}")
    if e.stopped:
        print(f"        reading stopped: {e.stopped}")
    c = report.claims
    moved = ", ".join(f"{c.effects[k]} {words}" for k, words in (
        ("moved", "changed a belief"), ("opened", "set a first belief"), ("held", "rumours held apart"),
        ("attention", "count as attention only"), ("none", "had no effect")) if c.effects[k])
    print(f"claims  {c.claims} claims from {c.read} texts read" + (f": {moved}" if moved else ""))
    for amount, words in (
            (c.dropped, "claims were dropped: their words are not in the text"),
            (c.failed, "texts could not be read"),
            (c.settled, "earlier claims turned out right or wrong"),
            (c.audited, "texts were read a second time with names hidden"),
            (c.waiting, "texts wait for the next run")):
        if amount:
            print(f"        {amount} {words}")
    if c.stopped and c.stopped != e.stopped:
        print(f"        reading stopped: {c.stopped}")
    g = report.graph
    print(f"links   {g.new} new links from {g.read} texts read" + (
        f", and {g.lines} lines from {g.cards} company reports" if g.cards else ""))
    for amount, words in ((g.dropped, "links were dropped: the text does not show them"), (g.failed, "texts could not be read"),
                          (g.waiting, "texts wait for the next run")):
        if amount:
            print(f"        {amount} {words}")
    if g.stopped and g.stopped not in (e.stopped, c.stopped):
        print(f"        reading stopped: {g.stopped}")
    for check in report.checks:
        print(f"{check['status']:<8}{check['name']}, {check['subject']}: {check['detail']}")
