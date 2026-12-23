"""A small news desk for tests: give it texts one at a time and see what they change.
Both companies are INVENTED."""
from datetime import timedelta
from pathlib import Path

from conftest import COMPANIES, ist
from scripted import ClaimReader, GraphReader

from sutra.clean.companies import load_companies
from sutra.clean.run import clean
from sutra.config import load_intake
from sutra.connectors.text import TextIntake
from sutra.graph.nodes import Nodes, load_nodes
from sutra.graph.run import run_graph
from sutra.graph.store import links
from sutra.llm import Client
from sutra.text.beliefs import Ledger
from sutra.text.run import run_claims
from sutra.text.show import claims_of

EXAMPLES = Path(__file__).parents[1] / "examples"
MOTORS, PARTS = "company:example-motors", "company:example-parts"


class Desk:
    def __init__(self, db, config, book, lists, companies=EXAMPLES / "companies.yaml"):
        self.db, self.config, self.book, self.lists = db, config, book, lists
        db.create_schema()
        self.intake = load_intake(EXAMPLES / "intake.yaml")
        load_companies(db, companies, now=lambda: ist(2025, 1, 1))
        self.count, self.when, self.answers, self.asked, self.hidden = 0, None, {}, [], []
        self.masked = None

    def file(self, body, when, claims=(), site="daily.example", published=None):
        """Stores a text without reading it. claims: what the model will answer."""
        self.count, body = self.count + 1, body.strip()
        self.when = max(when, self.when or when)
        self.answers[body[:60]] = list(claims)
        done = TextIntake(self.db, self.intake, lambda: when).add(
            {"body": body, "url": f"https://{site}/{self.count}", "published": (published or when).isoformat()}, feed="json")
        assert done["new"] == 1, "the text was refused"

    def read(self, when=None, **more):
        when = when or self.when
        reader = ClaimReader(self.answers, self.masked)
        self.version, _ = clean(self.db, self.intake, when)
        result = run_claims(self.db, self.intake, self.config, self.book, self.lists, self.version,
                            Client(self.db, self.config, now=lambda: when), reader, when, now=lambda: when, **more)
        self.asked += reader.asked
        self.hidden += reader.hidden
        return result

    def tell(self, body, when, claims=(), site="daily.example", published=None):
        self.file(body, when, claims, site, published)
        return self.read()

    def ledger(self):
        return Ledger(self.db, self.lists, self.config, lambda: self.when)

    def belief(self, topic, period, company=MOTORS, when=None):
        return self.ledger().current(company, topic, period, when or self.when + timedelta(seconds=1))

    def claims(self, **want):
        return [c for c in claims_of(self.db, self.when) if all(c[k] == v for k, v in want.items())]


class MapDesk(Desk):
    """The same desk for the map of links. By default with the real company names, as
    frozen for the tests."""

    def __init__(self, db, config, book, lists, vocabulary, companies=COMPANIES):
        super().__init__(db, config, book, lists, companies)
        self.vocabulary, self.cards = vocabulary, {}
        load_nodes(db, vocabulary)

    def read(self, when=None, limit=None):
        when = when or self.when
        reader = GraphReader(links=self.answers, cards=self.cards)
        self.version, _ = clean(self.db, self.intake, when)
        result = run_graph(self.db, self.intake, self.book, self.vocabulary, self.version,
                           Client(self.db, self.config, now=lambda: when), reader, when, limit, now=lambda: when)
        self.asked += reader.asked
        return result

    def links(self, when=None, given=False, **want):
        """Links as known at a time, without those of companies.yaml."""
        found = links(self.db, self.vocabulary, when or self.when, about=want.pop("about", None))
        return [x for x in found if (given or x.status != "given") and all(getattr(x, k) == v for k, v in want.items())]

    def node(self, name, kind):
        return Nodes(self.db, self.vocabulary, self.when).known(name, (kind,), f"{name} car SUV shares")
