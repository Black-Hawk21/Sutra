# Rules for a coding model

You are building SUTRA from `docs/SUTRA_design_paper_v0.2.pdf`. Phases 1 to 5 are built. The next is phase 6 in `docs/ROADMAP.md`.

These rules come from Appendix F of the paper.

1. Build ONE phase from the build plan at a time. Stop when its "Done when" column is met, show the test results, and wait.
2. Copy the reference code, database design, configuration and handoff schema from the appendices unchanged. If you believe one is wrong, say so and show a failing test before you change it.
3. Write the tests for a requirement before the code. Name each test after its requirement, for example test_EXT_2_available_not_before_published.
4. Never let a language model output set a direction, size, probability or calculated number. Those come from sutra_core.py and text_core.py.
5. Every read takes as_of. Add a leakage test for every new data path.
6. Do not invent data. Use small fixture files for tests and label them. If a source needs a licence or key, stop and ask.
7. Do not connect to a broker or place orders. Do not scrape a site or platform whose terms forbid it.
8. Keep dependencies few. Explain any new one in a sentence.
9. When the paper is silent, choose the simplest option, and record the choice in docs/DECISIONS.md.
10. Report honestly. A failed gate is a result.

In this repository:

- Run `pytest` before and after a change. `SUTRA_TEST_POSTGRES` adds the PostgreSQL half.
- Tests must not read `sutra/config/intake.yaml`, `companies.yaml`, `claims.yaml`, `events.yaml`, `graph.yaml`, `models.yaml` or `default.yaml`. The owner edits those. Use the frozen copies named in `tests/conftest.py`.
- Never edit `tests/paper/`. It is the paper's code as printed.
- Never edit a schema file that is already in `Database.create_schema`. Add a new one to its list.
- After changing a prompt, raise its version and update its hash in `sutra/prompts/versions.yaml`, then run `python tests/fixtures/make_llm_replay.py`.
- Put fetched text in `documents=`, never in `inputs=`, when calling `Client.ask`.
- All text goes through `TextIntake`, whatever its source. Do not add a separate path for a kind of source: add its address to `publishers` in `intake.yaml`.
- Read text with `documents(db, version, as_of)`, prices with `history(db, company, as_of)` and names with `Names(db, as_of)`. Never query those tables directly.
- Read events with `load_stories(db, book, version, as_of)`. Use `starts_search` to decide whether a step may start a chain search.
- Read beliefs with `Ledger.current` in `sutra/text/beliefs.py`, a source's record with `record`, and the day's text output with `text_signals`. Only `Ledger` writes to `belief`.
- Read the map with `links(db, vocabulary, as_of)` in `sutra/graph/store.py` and a card with `card`. A scored chain may use only a link that is `usable`. New names go through `Nodes.find`, and only `merge` joins two nodes.
- Never turn a row of `comovement` into a link (rule KG-3).
- A single sentiment score may exist only in `sutra/text/baselines.py` and the ladder (rule TXT-1).
- `tests/desk.py` gives the text engine or the map (`MapDesk`) one text at a time and shows what changed.
- Tests use `tests/scripted.py` in place of a model. `tests/conftest.py` stops any test that tries to reach a real one.
- Raise `CODE` in `sutra/clean/run.py` when a change there alters what comes out.
- Read the open questions for your phase in `docs/PAPER_ISSUES.md` first.
