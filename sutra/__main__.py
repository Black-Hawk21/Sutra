"""Command line: python -m sutra --help"""
import argparse
import os
import sys
from datetime import datetime

from . import demo, try_model
from .clean.companies import DEFAULT as COMPANIES
from .config import INTAKE, load_config, load_intake
from .connectors.items import parse_time
from .connectors.text import TextIntake, remove
from .daily import run_daily, show
from .db import Database
from .validate.ledger import Ledger


def a_time(text) -> datetime:
    moment, day_only = parse_time(text)
    if moment is None or day_only:
        raise argparse.ArgumentTypeError(f"give a day and a time, such as 2026-12-23T15:45: {text}")
    return moment


def main():
    parser = argparse.ArgumentParser(prog="sutra", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="score, store and check one invented prediction, in memory")
    trial = commands.add_parser("try-model", help="check your AI key with three invented sentences")
    trial.add_argument("job", nargs="?", default="reader", help="reader or checker")
    parts = {}
    for name, text in (("init-db", "create or update the tables"),
                       ("daily", "read new files, clean them and run the quality checks"),
                       ("add", "store one text you type or paste"),
                       ("remove", "blank a text that was deleted at its source"),
                       ("verify-ledger", "recompute every hash in the ledger"),
                       ("anchor", "verify, then add the newest hash to the anchor file")):
        parts[name] = commands.add_parser(name, help=text)
        parts[name].add_argument("--db", default=os.environ.get("SUTRA_DB", "sutra.duckdb"),
                                 help="DuckDB file or postgresql:// address (or set SUTRA_DB)")
        if name in ("daily", "add"):
            parts[name].add_argument("--settings", default=os.environ.get("SUTRA_INTAKE", INTAKE),
                                     help="intake settings (or set SUTRA_INTAKE)")
    parts["daily"].add_argument("--inbox", help="folder of texts, one sub-folder per feed")
    parts["daily"].add_argument("--nse", help="folder of NSE files")
    parts["daily"].add_argument("--companies", default=COMPANIES, help="list of companies")
    parts["daily"].add_argument("--as-of", type=a_time, help="ignore anything known later")
    parts["daily"].add_argument("--backfill", action="store_true",
                                help="old data: date it by publication plus a safety lag")
    parts["add"].add_argument("text", help='the text, or "-" to read it from standard input')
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
    db = Database(args.db)
    if args.command == "init-db":
        db.create_schema()
        print("tables are ready")
    elif args.command == "daily":
        show(run_daily(db, load_intake(args.settings), args.inbox, args.nse, args.backfill,
                       args.as_of, args.companies))
    elif args.command == "add":
        db.create_schema()
        text = sys.stdin.read() if args.text == "-" else args.text
        count = TextIntake(db, load_intake(args.settings)).add(
            text, url=args.url, published=args.published, title=args.title)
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
