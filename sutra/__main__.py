"""Command line: python -m sutra --help"""
import argparse
import os
import sys
from datetime import datetime

from . import clock, demo, try_claims, try_events, try_graph, try_model
from .clean.companies import DEFAULT as COMPANIES
from .clean.companies import load_companies
from .clean.entities import Names, makers_of
from .clean.run import clean
from .config import INTAKE, load_config, load_intake
from .connectors.items import parse_time
from .connectors.text import TextIntake, remove
from .daily import run_daily, show
from .db import Database
from .events.show import export_labels, import_labels, show_stories
from .events.stage import Book
from .graph.comovement import measure_comovement
from .graph.nodes import Vocabulary, load_nodes, merge
from .graph.run import imagine_cards
from .graph.show import export_quotes, import_quotes, show_card, show_links
from .llm import Client, ModelError, load_model
from .llm.client import BudgetExceeded
from .text import baselines
from .text.ladder import run_ladder, show_ladder
from .text.lists import Lists
from .text.observations import observations
from .text.pretend import pretend_rows
from .text.show import export_claims, import_claims, show_beliefs, show_claims, show_sources
from .validate.event_study import Market
from .validate.ledger import Ledger


def a_time(text) -> datetime:
    moment, day_only = parse_time(text)
    if moment is None or day_only:
        raise argparse.ArgumentTypeError(f"give a day and a time, such as 2026-12-23T15:45: {text}")
    return moment


def events(db, args):
    db.create_schema()
    if args.labels:
        right, judged = import_labels(db, args.labels)
        print(f"{right} of {judged} stages right" + (f" ({right / judged:.0%}). " if judged else ". ")
              + "Phase 3 needs 90% of 100")
        return
    book, as_of = Book(), args.as_of or clock.now()
    version, _ = clean(db, load_intake(args.settings), as_of)
    if args.export:
        count = export_labels(db, book, version, as_of, args.export)
        print(f"{count} events written to {args.export}. Write yes or no under stage_right, then run "
              f"this again with --labels {args.export}")
    else:
        show_stories(db, book, version, as_of)


def claims(db, args):
    db.create_schema()
    if args.labels:
        for what, (right, judged) in import_claims(db, args.labels).items():
            print(f"  {what:<14}{right} of {judged} right ({right / judged:.0%})")
        print("Phase 4 needs 90% of 300")
        return
    as_of = args.as_of or clock.now()
    if args.export:
        version, _ = clean(db, load_intake(args.settings), as_of)
        count = export_claims(db, version, as_of, args.export)
        print(f"{count} claims written to {args.export}. Under right, write yes or no. For a no, say what is wrong: "
              f"company, aspect, value, modality or speaker. Then run this again with --labels {args.export}")
    else:
        show_claims(db, as_of, args.company and f"company:{args.company}")


def the_map(db):
    """The lists of the map. Before the first daily run, the companies are loaded here."""
    db.create_schema()
    vocabulary = Vocabulary()
    if not db.query("SELECT 1 AS x FROM entity WHERE kind = 'company' LIMIT 1"):
        load_companies(db)
    load_nodes(db, vocabulary)
    return vocabulary


def graph(db, args):
    vocabulary, as_of = the_map(db), args.as_of or clock.now()
    if args.labels:
        right, judged = import_quotes(db, args.labels)
        print(f"{right} of {judged} quotes show their link" + (f" ({right / judged:.0%}). " if judged else ". ")
              + "Phase 5 needs 90% of 100")
    elif args.export:
        version, _ = clean(db, load_intake(args.settings), as_of)
        count = export_quotes(db, vocabulary, version, as_of, args.export)
        print(f"{count} quotes written to {args.export}. Under quote_supports_it, write yes or no, then run this again "
              f"with --labels {args.export}")
    elif args.merge:
        try:
            merge(db, *args.merge, "merged by the owner")
        except ValueError as problem:
            sys.exit(str(problem))
        print(f"from now on, {args.merge[0]} is read as {args.merge[1]}")
    elif args.imagine:
        try:
            model, config = load_model("reader"), load_config()
            for company, kept, dropped in imagine_cards(db, vocabulary, Client(db, config), model, as_of, args.imagine):
                print(f"  {company}: {kept} ideas" + (f", {dropped} left out" if dropped else ""))
        except (ModelError, BudgetExceeded) as problem:
            print(f"stopped: {problem}. Run it again later: companies that are done are not asked again")
        print("ideas have no proof yet, so nothing is scored with them")
    elif args.comove:
        count = measure_comovement(db, Market(db, load_config(), as_of), as_of)
        print(f"{count} pairs of shares move together. This is kept apart from the map")
    else:
        show_links(db, vocabulary, as_of, args.about)


def ladder(db, args):
    """Compares the methods on finished company-days."""
    if args.demo:
        print("INVENTED market. This shows that the comparison works, and nothing about real shares")
        return show_ladder(run_ladder(pretend_rows(), 1, Lists(), load_config()))
    db.create_schema()
    as_of, config, lists = args.as_of or clock.now(), load_config(), Lists()
    version, _ = clean(db, load_intake(args.settings), as_of)
    names, makers = Names(db, as_of), makers_of(db, as_of)

    def add(scorer, score, most):
        done, left = baselines.score_texts(db, version, as_of, scorer, score, most, makers, names)
        print(f"{scorer}: {done} texts scored, {left} still without a score")
    if args.finbert:
        score = baselines.finbert()
        if score is None:
            print("FinBERT is not installed. Run: pip install transformers torch")
        else:
            add("finbert", lambda doc, companies: dict.fromkeys(companies, score(doc["text"])), 10 ** 9)
    if args.ask_ai:
        try:
            model, client = load_model("reader"), Client(db, config)
            add(baselines.scorer_name(model), lambda doc, companies: baselines.ai_score(
                client, model, companies, doc["text"], doc["doc_id"]), args.ask_ai)
        except (ModelError, BudgetExceeded) as problem:
            print(f"the AI scores stopped: {problem}")
    rows = observations(db, lists, config, version, as_of, Market(db, config, as_of))
    print(f"{len(rows)} company-days with claims")
    for horizon in config["event_study"]["horizons"]:
        show_ladder(run_ladder(rows, horizon, lists, config))


def main():
    if hasattr(sys.stdout, "reconfigure"):          # Hindi must not stop a Windows console
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="sutra", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="score, store and check one invented prediction, in memory")
    trial = commands.add_parser("try-model", help="check your AI key with three invented sentences")
    trial.add_argument("job", nargs="?", default="reader", help="reader or checker")
    commands.add_parser("try-events", help="run the event engine on sample texts with your AI key")
    commands.add_parser("try-claims", help="run the claim reader on sample texts with your AI key")
    commands.add_parser("try-graph", help="build the map of links from sample texts with your AI key")
    parts = {}
    for name, text in (("init-db", "create or update the tables"),
                       ("daily", "read new files, clean them and run the quality checks"),
                       ("events", "show the stories found so far"),
                       ("claims", "show what texts said about each company, and what it changed"),
                       ("beliefs", "show what is expected of each company now"),
                       ("sources", "show how often each source was right"),
                       ("graph", "show what is linked to what, and how we know"),
                       ("card", "show what would change the profit of one company"),
                       ("ladder", "compare the text engine with simpler methods"),
                       ("add", "store one text you type or paste, or one file"),
                       ("remove", "blank a text that was deleted at its source"),
                       ("verify-ledger", "recompute every hash in the ledger"),
                       ("anchor", "verify, then add the newest hash to the anchor file")):
        parts[name] = commands.add_parser(name, help=text)
        parts[name].add_argument("--db", default=os.environ.get("SUTRA_DB", "sutra.duckdb"),
                                 help="DuckDB file or postgresql:// address (or set SUTRA_DB)")
        if name in ("daily", "add", "events", "claims", "ladder", "graph"):
            parts[name].add_argument("--settings", default=os.environ.get("SUTRA_INTAKE", INTAKE),
                                     help="intake settings (or set SUTRA_INTAKE)")
    parts["daily"].add_argument("--inbox", help="folder of texts, one sub-folder per feed")
    parts["daily"].add_argument("--nse", help="folder of NSE files")
    parts["daily"].add_argument("--companies", default=COMPANIES, help="list of companies")
    parts["daily"].add_argument("--as-of", type=a_time, help="ignore anything known later")
    parts["daily"].add_argument("--backfill", action="store_true",
                                help="old data: date it by publication plus a safety lag")
    parts["daily"].add_argument("--read", type=int, metavar="N", help="read at most N texts with the AI")
    parts["daily"].add_argument("--no-ai", action="store_true", help="leave the AI out")
    for name in ("events", "claims", "beliefs", "sources", "ladder", "graph", "card"):
        parts[name].add_argument("--as-of", type=a_time, help="what was known at that time")
    for name in ("claims", "beliefs"):
        parts[name].add_argument("--company", help="its id in companies.yaml, such as maruti")
    parts["claims"].add_argument("--export", metavar="FILE", help="write a sheet for judging 300 claims")
    parts["claims"].add_argument("--labels", metavar="FILE", help="read the filled sheet")
    parts["graph"].add_argument("--about", metavar="NAME", help="a company, product, group, input or rule")
    parts["graph"].add_argument("--imagine", type=int, metavar="N", help="ask the AI for ideas about N companies")
    parts["graph"].add_argument("--merge", nargs=2, metavar=("FROM", "INTO"), help="two names that are one thing")
    parts["graph"].add_argument("--comove", action="store_true", help="measure which shares move together")
    parts["graph"].add_argument("--export", metavar="FILE", help="write a sheet for judging 100 quotes")
    parts["graph"].add_argument("--labels", metavar="FILE", help="read the filled sheet")
    parts["card"].add_argument("company", help="its id in companies.yaml, such as maruti")
    parts["ladder"].add_argument("--ask-ai", type=int, metavar="N", help="first score N texts with the AI")
    parts["ladder"].add_argument("--demo", action="store_true", help="run it on an invented market")
    parts["ladder"].add_argument("--finbert", action="store_true", help="first score all texts with FinBERT")
    parts["events"].add_argument("--export", metavar="FILE", help="write a sheet for judging 100 events")
    parts["events"].add_argument("--labels", metavar="FILE", help="read the filled sheet")
    parts["add"].add_argument("text", nargs="?", default="-",
                              help='the text, or "-" to read it from standard input')
    parts["add"].add_argument("--file", help="a file instead, such as a PDF filing")
    for name in ("--url", "--published", "--title"):
        parts["add"].add_argument(name)
    parts["remove"].add_argument("doc_id")
    parts["remove"].add_argument("--reason", default="deleted at the source")
    parts["verify-ledger"].add_argument("--anchors", help="anchor file")
    parts["anchor"].add_argument("--anchors", required=True, help="anchor file")
    args = parser.parse_args()

    if args.command == "demo":
        return demo.main()
    if args.command == "try-model":
        sys.exit(0 if try_model.main(args.job) else 1)
    if args.command == "try-events":
        sys.exit(0 if try_events.main() else 1)
    if args.command == "try-graph":
        sys.exit(0 if try_graph.main() else 1)
    if args.command == "try-claims":
        sys.exit(0 if try_claims.main() else 1)
    db = Database(args.db)
    if args.command == "init-db":
        db.create_schema()
        print("tables are ready")
    elif args.command == "daily":
        show(run_daily(db, load_intake(args.settings), args.inbox, args.nse, args.backfill,
                       args.as_of, args.companies, model=None if args.no_ai else "reader",
                       read_limit=args.read))
    elif args.command == "events":
        events(db, args)
    elif args.command == "claims":
        claims(db, args)
    elif args.command == "beliefs":
        db.create_schema()
        show_beliefs(db, Lists(), load_config(), args.as_of or clock.now(),
                     args.company and f"company:{args.company}")
    elif args.command == "sources":
        db.create_schema()
        show_sources(db, args.as_of or clock.now())
    elif args.command == "graph":
        graph(db, args)
    elif args.command == "card":
        try:
            show_card(db, the_map(db), f"company:{args.company}", args.as_of or clock.now())
        except ValueError as problem:
            sys.exit(str(problem))
    elif args.command == "ladder":
        ladder(db, args)
    elif args.command == "add":
        db.create_schema()
        door, about = TextIntake(db, load_intake(args.settings)), dict(
            url=args.url, published=args.published, title=args.title)
        count = door.add_file(args.file, "typed", **about) if args.file else door.add(
            sys.stdin.read() if args.text == "-" else args.text, **about)
        print("stored" if count["new"] else "already stored" if count["seen"] else
              "refused: " + db.query("SELECT reason FROM quarantine ORDER BY received_at DESC "
                                     "LIMIT 1")[0]["reason"])
    elif args.command == "remove":
        remove(db, args.doc_id, args.reason)
        print("removed")
    elif args.command == "anchor":
        print(Ledger(db, load_config()).anchor(args.anchors))
    else:
        count, head = Ledger(db, load_config()).verify(args.anchors)
        print(f"{count} rows, all hashes match, newest {head}")


if __name__ == "__main__":
    main()
