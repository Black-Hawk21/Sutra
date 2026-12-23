# SUTRA

SUTRA reads news, filings and social text about Indian listed companies. It looks for two things: what a text changed compared with what was expected, and indirect links from an event to a stock that nobody has pointed out. It rejects most of what it finds, and says why.

The full design is in [docs/SUTRA_design_paper_v0.2.pdf](docs/SUTRA_design_paper_v0.2.pdf). Section numbers in the code refer to it.

**Status: phases 1 to 5 of 11 are built.** Texts and NSE files can be read, cleaned and checked. An AI model turns texts into events, into claims about companies, and into a map of who makes, needs, supplies and buys what. There is no trading signal yet. Nothing here has been traded or backtested, and nothing here can place an order. Research only, not investment advice.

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
inbox/typed/     .txt files, which may start with lines such as "url: ..." and "published: ...",
                 and .pdf filings
nse/             daily price file, corporate actions, securities list, index lists (.csv or .zip)
```

Git ignores `inbox/` and `nse/` in this folder, so licensed files are not published by accident. If you use other folders, keep them outside the repository.

**3. Run the daily job.** Files already read are skipped, so it can run as often as you like:

```
python -m sutra daily --inbox inbox --nse nse
```

It prints what came in, which companies the texts are about, and any quality alert. To add one text: `python -m sutra add "some text" --url https://... --published "2026-12-23 09:30"`. To load old data, add `--backfill`. Your own scripts can call `TextIntake(db, load_intake()).add(...)`.

**Give the web address whenever you have it.** The code treats all text alike, but how much a text can prove depends on who published it, and that is looked up from the address. Text without a known address is read, but never counts as evidence. A saved web page is not believed when it names its own publisher.

**A PDF cannot say where it came from.** Put a small text file beside it with the same name plus `.about`, for example `results.pdf.about`, holding the lines `url: ...` and `published: ...`. Or add one file with `python -m sutra add --file results.pdf --url https://...`. Scanned pages need the free program [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html).

The first 50 companies, with their brands and other names, are in `sutra/config/companies.yaml`. Edit the file freely.

## Connecting Gemini

Get a free key at https://aistudio.google.com/apikey. Make a file named `.env` in this folder, next to `README.md`, with one line:

```
GEMINI_API_KEY=your-key
```

Git ignores that file. Never put a key anywhere else in this folder: the repository is public. Then test it:

```
python -m sutra try-model
```

It sends three invented sentences that differ only in meaning (won, lost, may bid) and shows whether the model tells them apart. `python -m sutra try-model checker` tests the second model.

**On a free key, Google uses what you send to improve its products, and people may read it.** Do not send licensed or private text. Each feed has its own switch, `send_to_ai`, in `sutra/config/intake.yaml`. `typed` and `json` are on. `scrapes` and `nse` are off.

Which model does which job is set in `sutra/config/models.yaml`. To use another company later, add one class to `sutra/llm/providers.py` with two functions: one builds its request, one reads its reply.

## Events

An event is one step of a story: a bill passes a house, a company wins an order. First see it work on thirteen sample texts:

```
python -m sutra try-events
```

Every reply of the model is written to `try-events.txt`, so a wrong answer can be traced.

Then use your own. Put files in `inbox/json` or `inbox/typed`. The daily job reads new texts, and `events` shows the stories found:

```
python -m sutra daily --inbox inbox
python -m sutra events
```

Each step shows its stage, whether it is confirmed, how surprising it was, and the words that prove it. The AI only reads. Code checks that every quote is really in the text, reads the numbers, and looks up the chances in `sutra/config/events.yaml`.

**NOT CONFIRMED** is normal at first. A step in a law needs an official document. Anything else needs one official source or two separate newspapers. The publisher must be listed in `intake.yaml`.

A free key allows few requests a day. `--read 20` limits a run to 20 texts, and the rest wait for the next run. `--no-ai` leaves the AI out.

**Judging the AI.** Phase 3 is finished when a person agrees with the stage of 90 out of 100 events:

```
python -m sutra events --export judge.csv     # open in Excel, write yes or no under stage_right
python -m sutra events --labels judge.csv
```

## Claims and beliefs

A claim is one statement about one side of one company: "revenue grew 15%", said by whom, for which quarter. The system writes down what was expected before it reads a text. So the same words can be good news for one company and bad news for another. See it on fourteen sample texts:

```
python -m sutra try-claims
```

After a daily run on your own texts:

```
python -m sutra claims                     # what was said, by whom, and what it changed
python -m sutra beliefs --company maruti   # what is expected of a company now
python -m sutra sources                    # how often each source was right
```

**Where expectations come from:** the company's own past figures, its guidance, forecasts in earlier articles, and lines such as "analysts had expected 12%" beside a result. The last kind can be switched off in `claims.yaml`.

**"no change" is normal at first.** The first figure on a topic only sets the starting point. A source that is not listed in `intake.yaml` changes nothing until its claims have been checked. Jokes and rumours never do.

The lists of aspects and measures, and how far each kind of source is trusted at the start, are in `sutra/config/claims.yaml`.

**Each text costs two requests** (one for events, one for claims), and one text in ten is read once more with the names hidden, to see whether the model relies on memory. A text that speaks of links costs one more (see below).

**Judging the AI.** Phase 4 is finished when a person agrees with 270 out of 300 claims:

```
python -m sutra claims --export claims.csv     # open in Excel, write yes or no under right
python -m sutra claims --labels claims.csv
```

**Is it better than simple methods?** The ladder compares them on what the shares did afterwards. It needs about a year of prices and 260 company-days with news. Until then, see it on an invented market:

```
python -m sutra ladder --demo
python -m sutra ladder
```

## The map of links and the company cards

A link says that one thing is tied to another: a company needs steel, 13% of members of parliament own a Fortuner, a state bought Scorpios. Each link shows since when we know it and the words that prove it. See it on twelve sample texts:

```
python -m sutra try-graph
```

After a daily run on your own texts:

```
python -m sutra graph                      # everything that was read so far
python -m sutra graph --about steel        # who needs it, who makes it
python -m sutra card maruti                # what would help or hurt one company
```

**"Not proven yet" is normal at first.** A link needs one official source or two separate newspapers. Only proven links may be used later to score anything.

**A full card needs the company's annual report.** Put the PDF in `inbox/typed/` with its `.about` file (see above), and give an address of `nseindia.com` or `bseindia.com`, where all of them are filed. The daily job reads the best pages and notes the page of each number.

**No reports yet?** The AI can list what probably matters for each company. That costs one request per company:

```
python -m sutra graph --imagine 50
```

These are ideas, marked as such. They show you what to look for and are never used in a score until a text proves them.

If two names on the map are one thing, join them: `python -m sutra graph --merge group:rancher group:farmer`. The lists of relations and common names are in `sutra/config/graph.yaml`.

**Judging the AI.** Phase 5 is finished when a person agrees that 90 out of 100 quotes show their link:

```
python -m sutra graph --export links.csv     # open in Excel, write yes or no
python -m sutra graph --labels links.csv
```

`python -m sutra graph --comove` measures which shares move together. That is kept apart from the map, because it does not say why.

## What works now

| Part | Where | What it does |
|---|---|---|
| Core maths | `sutra/core/` | The paper's formulas, with eight faults fixed |
| Settings | `sutra/config/` | The paper's defaults. A typo, an impossible value or `live_trading: true` is refused |
| Database | `sutra/db/` | The paper's tables on DuckDB (laptop) or PostgreSQL (server) |
| Ledger | `sutra/validate/ledger.py` | Insert-only predictions, each holding the hash of the one before |
| Model client | `sutra/llm/` | Checks replies, retries once, stores every call, replays without a network, stops at a daily token limit. Speaks to Gemini |
| Prompts | `sutra/prompts/` | The paper's eleven and four of our own, each locked to a version number |
| Message format | `sutra/schemas/` | The handoff message of Appendix E |
| Text intake | `sutra/connectors/text.py` | One door for JSON, scrapes, tables, PDFs and typed text |
| NSE reader | `sutra/connectors/nse.py` | Prices, corporate actions, securities and index lists |
| Cleaning | `sutra/clean/` | Tidy text, lakh and crore, copies of one story, company names, adjusted prices |
| Events | `sutra/events/` | Reads texts with the AI, checks every quote, joins steps into stories, measures surprise |
| Claims and beliefs | `sutra/text/` | Reads claims, keeps what was expected and what changed, and each source's record |
| Map and cards | `sutra/graph/` | Links with two dates and their proof, names that mean one thing, and what helps or hurts each company |
| Ladder | `sutra/text/ladder.py`, `sutra/validate/event_study.py` | Returns beyond the market, and a fair comparison with simpler methods |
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
