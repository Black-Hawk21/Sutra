# SUTRA

SUTRA reads news, filings and social text about Indian listed companies. It looks for two things: what a text changed compared with what was expected, and indirect links from an event to a stock that nobody has pointed out. It rejects most of what it finds, and says why.

The full design is in [docs/SUTRA_design_paper_v0.2.pdf](docs/SUTRA_design_paper_v0.2.pdf). Section numbers in the code refer to it.

**Status: phases 1 and 2 of 11 are built.** Text and NSE files can be read, cleaned and checked. There is no live model and no signal yet. Nothing here has been traded or backtested, and nothing here can place an order. Research only, not investment advice.

## Start

You need Python 3.11 or later.

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
python -m sutra demo
```

The demo scores an invented company, writes the prediction to the ledger, reads it back, then changes a number behind the ledger's back and shows that the change is caught.

To see the daily job on invented data, run the command in [examples/README.md](examples/README.md).

## Putting your own data in

There are two doors: one for text of any kind, one for NSE's files.

**1. Say why you may use each source.** Open `sutra/config/intake.yaml` and fill in the `licence` line of `json`, `scrapes` and `nse`. A feed without a note stays off. Typed text is on already.

**2. Drop files into an inbox.** Each sub-folder is a feed:

```
inbox/json/      any JSON or CSV: the text, headline, address and time are found by themselves
inbox/scrapes/   JSON with "url", "published" and "html" (or plain .html files)
inbox/typed/     .txt files, which may start with lines such as "url: ..." and "published: ..."
nse/             daily price file, corporate actions, securities list, index lists (.csv or .zip)
```

Git ignores `inbox/` and `nse/` in this folder, so licensed files are not published by accident. If you use other folders, keep them outside the repository.

**3. Run the daily job.** Files already read are skipped, so it can run as often as you like:

```
python -m sutra daily --inbox inbox --nse nse
```

It prints what came in, which companies the texts are about, and any quality alert. To add one text: `python -m sutra add "some text" --url https://... --published "2026-12-23 09:30"`. To load old data, add `--backfill`. Your own scripts can call `TextIntake(db, load_intake()).add(...)`.

**Give the web address whenever you have it.** The code treats all text alike, but how much a text can prove depends on who published it, and that is looked up from the address. Text without a known address is read, but never counts as evidence. A saved web page is not believed when it names its own publisher.

The first 50 companies, with their brands and other names, are in `sutra/config/companies.yaml`. Edit the file freely.

## What works now

| Part | Where | What it does |
|---|---|---|
| Core maths | `sutra/core/` | The paper's formulas, with eight faults fixed |
| Settings | `sutra/config/` | The paper's defaults. A typo, an impossible value or `live_trading: true` is refused |
| Database | `sutra/db/` | The paper's tables on DuckDB (laptop) or PostgreSQL (server) |
| Ledger | `sutra/validate/ledger.py` | Insert-only predictions, each holding the hash of the one before |
| Model client | `sutra/llm/` | Checks replies, retries once, stores every call, replays without a network, stops at a daily token limit |
| Prompts | `sutra/prompts/` | All eleven, each locked to a version number |
| Message format | `sutra/schemas/` | The handoff message of Appendix E |
| Text intake | `sutra/connectors/text.py` | One door for JSON, scrapes, tables and typed text |
| NSE reader | `sutra/connectors/nse.py` | Prices, corporate actions, securities and index lists |
| Cleaning | `sutra/clean/` | Tidy text, lakh and crore, copies of one story, company names, adjusted prices |
| Quality checks | `sutra/validate/quality.py` | Silent feeds, odd counts, unexplained price moves, refused items |

## Keeping the ledger honest

A chain of hashes shows if a row in the middle was changed. It cannot show that the newest rows were deleted, or that the whole chain was rebuilt. So once predictions are real, run this after each daily run and commit the file:

```
python -m sutra anchor --db sutra.duckdb --anchors anchors.jsonl
git add anchors.jsonl && git commit -m "Ledger anchor"
```

`python -m sutra verify-ledger --db sutra.duckdb --anchors anchors.jsonl` checks everything.

## PostgreSQL

```
pip install -e ".[dev,postgres]"
python -m sutra init-db --db postgresql://user@localhost/sutra
SUTRA_TEST_POSTGRES=postgresql://user@localhost/sutra_test pytest
```

Without `SUTRA_TEST_POSTGRES` the PostgreSQL half of the tests is skipped. GitHub Actions runs both halves on every push.

## Where to look next

- [docs/ROADMAP.md](docs/ROADMAP.md): all eleven phases as a checklist, and what each needs before it can start
- [docs/PAPER_ISSUES.md](docs/PAPER_ISSUES.md): faults found in the paper, fixed and still open
- [docs/DECISIONS.md](docs/DECISIONS.md): choices made where the paper is silent
- [AGENTS.md](AGENTS.md): rules for a coding model working in this repository
