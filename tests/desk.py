"""A small news desk for tests: give it texts one at a time and see what they change.
Both companies are INVENTED."""
from datetime import timedelta
from pathlib import Path

from conftest import ist
from scripted import ClaimReader

from sutra.clean.companies import load_companies
from sutra.clean.run import clean
from sutra.config import load_intake
from sutra.connectors.text import TextIntake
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

    def file(self, body, when, claims=(), site="daily.example"):
        """Stores a text without reading it. claims: what the model will answer."""
        self.count, body = self.count + 1, body.strip()
        self.when = max(when, self.when or when)
        self.answers[body[:60]] = list(claims)
        done = TextIntake(self.db, self.intake, lambda: when).add(
            {"body": body, "url": f"https://{site}/{self.count}", "published": when.isoformat()}, feed="json")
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

    def tell(self, body, when, claims=(), site="daily.example"):
        self.file(body, when, claims, site)
        return self.read()

    def ledger(self):
        return Ledger(self.db, self.lists, self.config, lambda: self.when)

    def belief(self, topic, period, company=MOTORS, when=None):
        return self.ledger().current(company, topic, period, when or self.when + timedelta(seconds=1))

    def claims(self, **want):
        return [c for c in claims_of(self.db, self.when) if all(c[k] == v for k, v in want.items())]
