"""The daily job of phase 2: read what is new, clean it, check it."""
from collections import Counter
from dataclasses import dataclass, field

from . import clock
from .clean.companies import DEFAULT as COMPANIES
from .clean.companies import load_companies
from .clean.entities import active_edges
from .clean.run import clean, documents, mentions
from .connectors.nse import NseIntake
from .connectors.text import FeedOff, TextIntake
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


def run_daily(db, intake, inbox=None, nse=None, backfill=False, as_of=None,
              companies=COMPANIES, now=clock.now):
    db.create_schema()
    load_companies(db, companies, now)
    report = Report()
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
    maker = {e["dst"]: e["src"] for e in active_edges(db, as_of, rels=("MAKES",))}
    seen = {(m["doc_id"], maker.get(m["entity_id"], m["entity_id"]))
            for m in mentions(db, version, as_of)}
    report.companies = Counter(company for _, company in sorted(seen))
    report.checks = run_checks(db, intake, version, as_of, now)
    return report


def show(report):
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
    for check in report.checks:
        print(f"{check['status']:<8}{check['name']}, {check['subject']}: {check['detail']}")
