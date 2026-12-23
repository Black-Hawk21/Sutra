"""One small door to the database. DuckDB for a laptop and tests, PostgreSQL
for the running system. Both use the same SQL with :name parameters."""
import hashlib
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ..clock import aware

HERE = Path(__file__).parent
PARAMETER = re.compile(r"(?<![:\w]):([a-z_][a-z0-9_]*)")     # :name but not ::type


def read_sql(name):
    return (HERE / name).read_text(encoding="utf-8")


class Database:
    def __init__(self, url=":memory:"):
        """url: "postgresql://...", a path to a DuckDB file, or ":memory:"."""
        self.postgres = url.startswith(("postgresql://", "postgres://"))
        if self.postgres:
            import psycopg  # optional: pip install ".[postgres]"
            from psycopg.types.json import set_json_loads
            self._con = psycopg.connect(url, autocommit=True)
            # JSON comes back as the exact stored text, so hashes can be checked.
            set_json_loads(lambda raw: raw if isinstance(raw, str)
                           else bytes(raw).decode(), self._con)
        else:
            import duckdb
            self._con = duckdb.connect(url)
        # Casting a time to a date must give the Indian date on every machine.
        self._con.execute("SET TIME ZONE 'Asia/Kolkata'")

    def query(self, sql, **params):
        """Runs one statement and returns its rows as a list of dicts."""
        for value in params.values():
            if isinstance(value, datetime):
                aware(value)
        if params and self.postgres:
            sql = PARAMETER.sub(r"%(\1)s", sql.replace("%", "%%"))
        elif params:
            sql = PARAMETER.sub(r"$\1", sql)
        cursor = self._con.execute(sql, params or None)
        if cursor.description is None:
            return []
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def insert(self, table, **row):
        """table and column names come from code, never from outside text."""
        self.query(f"INSERT INTO {table} ({', '.join(row)}) "
                   f"VALUES ({', '.join(':' + name for name in row)})", **row)

    @contextmanager
    def transaction(self, lock=None):
        """All or nothing. lock: a table only one writer may append to."""
        self._con.execute("BEGIN")
        try:
            if lock and self.postgres:           # DuckDB allows one writer anyway
                self._con.execute(f"LOCK TABLE {lock} IN SHARE ROW EXCLUSIVE MODE")
            yield
        except BaseException:
            self._con.execute("ROLLBACK")
            raise
        self._con.execute("COMMIT")

    def columns(self, table):
        """Names of the columns of a table."""
        cursor = self._con.execute(f"SELECT * FROM {table} LIMIT 0")
        return [column[0] for column in cursor.description]

    def create_schema(self, files=None):
        """Applies each schema file once. Later phases add files to this list
        and never edit one that has been applied."""
        if files is None:
            files = ["schema.sql", "schema_text.sql", "schema_additions.sql",
                     "schema_phase2.sql", "schema_phase3.sql", "schema_phase4.sql",
                     "schema_phase5.sql"]
            if self.postgres:
                files += ["postgres_guards.sql", "postgres_guards_phase2.sql",
                          "postgres_guards_phase4.sql"]
        self.query("CREATE TABLE IF NOT EXISTS schema_applied "
                   "(name TEXT PRIMARY KEY, sha256 TEXT NOT NULL)")
        done = {r["name"]: r["sha256"] for r in self.query("SELECT * FROM schema_applied")}
        for name in files:
            sql = read_sql(name)
            digest = hashlib.sha256(sql.encode()).hexdigest()
            if name not in done:
                with self.transaction():
                    self._con.execute(sql)
                    self.insert("schema_applied", name=name, sha256=digest)
            elif done[name] != digest:
                raise RuntimeError(f"{name} changed after it was applied. "
                                   "Put the change in a new file.")

    def close(self):
        self._con.close()
