"""Command line: python -m sutra --help"""
import argparse
import os

from . import demo
from .config import load_config
from .db import Database
from .validate.ledger import Ledger


def main():
    parser = argparse.ArgumentParser(prog="sutra", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="score, store and check one invented prediction, in memory")
    for name, text in (("init-db", "create or update the tables"),
                       ("verify-ledger", "recompute every hash in the ledger"),
                       ("anchor", "verify, then add the newest hash to the anchor file")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--db", default=os.environ.get("SUTRA_DB", "sutra.duckdb"),
                             help="DuckDB file or postgresql:// address (or set SUTRA_DB)")
        if name != "init-db":
            command.add_argument("--anchors", required=name == "anchor", help="anchor file")
    args = parser.parse_args()
    if args.command == "demo":
        return demo.main()
    db = Database(args.db)
    if args.command == "init-db":
        db.create_schema()
        print("tables are ready")
        return
    ledger = Ledger(db, load_config())
    if args.command == "anchor":
        print(ledger.anchor(args.anchors))
    else:
        count, head = ledger.verify(args.anchors)
        print(f"{count} rows, all hashes match, newest {head}")


if __name__ == "__main__":
    main()
