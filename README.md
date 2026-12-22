# SUTRA

SUTRA reads news, filings and social text about Indian listed companies. It looks for two things: what a text changed compared with what was expected, and indirect links from an event to a stock that nobody has pointed out. It rejects most of what it finds, and says why.

The full design is in [docs/SUTRA_design_paper_v0.2.pdf](docs/SUTRA_design_paper_v0.2.pdf). Section numbers in the code refer to it.

**Status: phase 1 of 11 is done.** There is no data, no live model and no signal yet. Nothing here has been traded or backtested, and nothing here can place an order. Research only, not investment advice.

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
