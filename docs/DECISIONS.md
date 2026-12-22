# Decisions

Choices made where the paper is silent. Newest phase first.

## Phase 1, 23 December 2026

**Layout.** The paper's tree sits inside a Python package named `sutra`, because top-level packages called `core`, `db` or `text` would clash with others. Folders for later phases are created when their phase starts.

**The paper's files stay as printed.** `schema.sql`, `schema_text.sql`, `default.yaml` and `handoff.schema.json` are unchanged. Additions to the database are in `schema_additions.sql`. Two wrapped lines in the printed settings file were joined.

**Two databases, one set of SQL.** DuckDB needs no server, so the tests and the demo use it. PostgreSQL is for the running system: it also refuses changes to the ledger by itself, which DuckDB cannot do. The `Database` class translates only the `:name` parameters.

**Schema files are applied once.** Their hashes are stored. A later phase adds a file and never edits an old one.

**Two times per prediction.** `decided_at` is the cut-off the prediction belongs to. `recorded_at`, inside the record, is when the row was really written. A large gap shows that a prediction was filled in afterwards. Section 20.7 lets only live predictions count as proof, so phase 10 should check this gap.

**A rerun does not add rows.** Writing the same prediction again returns the old hash. The same id with other content is an error.

**Settings travel with each prediction.** The thresholds that decide a class are copied into the record. The full settings are stored once per version, under their hash.

**The model client's key covers the whole question**, including which of the nine samples it is. Without that, all nine tries of the proposer would return one stored reply and agree perfectly. The key leaves out the error text of a retry, because that wording comes from a library and may change.

**Models may not be asked for a decision.** The client refuses a reply format with a field such as `probability`, `direction` or `weight` (principle P1).

**Documents cannot close their own tag.** `<document` and `</document` inside fetched text are written with `&lt;`. A quote that contains such a tag will not match the original exactly, which should be very rare.

**Prompts are locked.** `versions.yaml` holds a hash of each text. A changed prompt needs a new version number.

**No vendor adapters yet.** The client accepts any object with a `model` name and a `complete` method. The first real call is in phase 3, and the two model families have not been chosen.

**Libraries.** NumPy and SciPy: the paper's maths. DuckDB: the local database. PyYAML: the settings file. jsonschema: checks settings, messages and model replies. pytz: DuckDB 1.x needs it to return times (2.0.1 does not). tzdata: time zones on Windows. psycopg, optional: PostgreSQL. pytest, for development: the tests.
