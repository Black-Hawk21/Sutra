# Decisions

Choices made where the paper is silent. Newest first.

## Phase 5, 23 December 2026

**The map lives in two tables of the paper,** `edge` and `edge_evidence`, and is read only through `links(db, vocabulary, as_of)`. That joins all rows about one link and says what was known on that day. No separate graph database and no NetworkX yet: nothing needs paths before phase 6.

**A strength is never overwritten.** Each number that a text gives for a link is a row of its own. The view takes the number from the best kind of source, and of those the newest. So a blog cannot replace a filing, and last year's card can still be drawn.

**The life of a link** follows Section 9.3. "Proposed" becomes "supported" by the evidence rule of Section 11.1: one official or measured source, or two separate news sources. "Measured" also needs a number from an official or measured source. It is "stale" after 18 months, 36 for plants, and never for laws. "Doubted" is ours: newer texts that pass the same rule say that it is not so. Links from `companies.yaml` are "given".

**A link ends only with proof.** One newspaper that says "no longer" is kept as a voice against it. A filing ends it. The rows stay, and the link can start again.

**The model names two things and points at words.** Code checks that the quote names both, that the relation can join two things of these kinds, and reads the number. "132 of 538" is divided by code. The sign of a link comes from the list of relations, never from the model (principle P1).

**Who feels an outside change** is worked out by code from the kind of link: dearer steel hurts its buyer. The model may add ideas such as "a good monsoon", but it only says what that pushes up or down. Code works out whether that helps.

**Names (rule KG-4).** Common groups, inputs and rules are in `graph.yaml` with all their names, in English and Hindi. A new name makes a new node. A name that differs by a letter is the same one. A name that only looks alike goes to a person, who can merge the two with one command. The past keeps what it knew.

**Steel is one thing,** whether a company makes it or needs it. So products and inputs are looked up together. Tamil Nadu is two things: a place and a government.

**An unlisted company gets the id `firm:`,** because everything named `company:` is followed by the other engines.

**Which texts are read for links.** Each reading is a third request for a text. So a text needs a word that speaks of a link, and one of our companies or two known things. At most 50 a run.

**A card is read from official texts only,** and only when most names in it belong to one company. Of a long report, the 5,000 words that fit a card best are sent. Page numbers are put into the text when a PDF is read, and code finds the page of each quote.

**Ideas are asked for once per company,** without any number, and are marked for ever. They show what to look for. They may not be used in a score until a text proves them.

**After the first run with the real model** (13 of 16). A rule that was notified or passed counts as made, even when the model calls it planned. "Which takes 40% of everything the firm sells" is read by code when the model leaves the number out. "Mahindra Scorpio SUVs" and "Mahindra Scorpio" are one product, and "plant in Pune" is Pune. Prompt P14 is version 2. The third miss, a link that the model did not see in a Hindi text, is the model's: code cannot make a link that nothing pointed at.

**Late news does not change what came after it.** A text published before a link ended, and read later, does not bring the link back. An old "no longer" does not end a link that newer texts still speak of.

**One product, one node.** "WagonR" and "Wagon R" (and two like pairs) were two products. A `same:` line in `companies.yaml` joins each pair.

**Three relations are added** to the paper's table: SELLS_IN, HAS_PLANT_IN and KIND_OF. The paper's own card has places, and its table had no link for them. LISTED_AS is not stored: the exchange's list of securities holds it.

**Which share a brand leads to** is still decided only by `companies.yaml` and official texts. A newspaper's "makes" cannot redirect a trade.

## First run of the claim reader with the real model, 23 December 2026

**Gemini 3.5 Flash-Lite got 11 of 13 checks right.** No claim had an invented quote. Its replies are kept in `tests/fixtures/gemini_claims_2026_12_23.json` and run as a test, so every later change is tried on what a real model says.

**The checks were too kind.** Reading the replies showed two more mistakes behind checks that said "right". Rs 500 crore that had been repaid was stored as the size of the debt, and the 12% that analysts had expected was not used, because the model left the quarter out. Both are checks of their own now.

**What a sentence leaves out is taken from the one before it.** A text says "in the September quarter" or "vehicles" once. The model often answered "no period" or "other" for the sentences after it. Code now carries the period and the measure forward, and marks the claim. It does this for reported facts and old expectations only, never for forecasts.

**Which sales are meant is decided by the words.** "Revenue" is money. "Volumes" and "vehicles" are units. Plain "sales" of a month are units, because the monthly figures of Indian companies count vehicles or tonnes. Plain "sales" of a quarter are money. So an English and a Hindi report of one figure now meet in one belief.

**Money that moved is not a size.** "Repaid Rs 500 crore" and "cut by Rs 500 crore" keep only their direction.

**The figure after "against" or "from" is the older one.** With "a year earlier" beside it, it is stored for that year. This is how the season of a company becomes known from one article.

**Two different figures for one thing in one text move nothing.** Nobody can say which was meant.

**Analysts' expectations are looked for twice.** In the second run (14 of 15 right) the model left out "Analysts had expected a rise of 12%". The surprise hangs on that number, so code now looks for such sentences too. It adds the number only when the sentence is about the past, holds one unread figure, and stands after a reported figure of the same kind. The claim is marked `found_by_code`.

**"deals" is a new aspect,** for buying, selling or merging a business. The model gave nothing for "in talks to sell its plant", and no aspect on the list fitted well. The prompt (P8, version 3) also says that a rumour is a claim. In the second run the rumour was found.

## Phase 4, 23 December 2026

**The AI points, code reads.** The model picks an aspect and a measure from fixed lists and points at the words of the number, the period and the speaker. Code finds each of them in the text, reads the number and the period, and decides the sign from the words. If the model says "up" and the quote says only "fell", the claim is dropped.

**Code only ever lowers a claim.** "Will grow" is not a fact, a result for a quarter that is not over is not a fact, and unnamed sources make a rumour, whatever the model says.

**One question per text, for all companies in it.** The paper asks once per company. A market round-up would then cost twenty requests.

**One belief is about one topic**: a measure, its unit and its part, such as "units sold, growth / suv". Growth and rupees, or SUV sales and all sales, never mix. The price is that a growth rate does not yet correct a belief in rupees.

**Aspects.** "profit" and "shares" are added to the paper's list. A view of the share itself ("a buy") is kept for phase 8 and is never a belief about the business.

**Levels say how good the news is for the business.** The paper says "above normal", which for debt would be bad news with a plus sign.

**What is expected** follows the paper's order: what analysts expect together, then the company's own guidance, then past figures. The better kind replaces the poorer one. My first version averaged them by their records. Then a company that grew 10%, promised 18% and delivered 15% looked like good news. One broker's forecast is not a consensus. It moves the expectation by his record, as in equation (10). A consensus is the measure of the news and not news itself, so it never counts as a change.

**Expectations printed beside the result are used. The owner decided this** on 23 December 2026, because a share reacts to the gap between the result and what was expected. It bends rule TXT-5, which counts only what was stored before the result was read. There is no licensed consensus feed, so the strict rule would leave most results without one. The risk is that the writer picked the number knowing the result. So:

- What was stored before a text is read still comes first: past figures, guidance, and forecasts from earlier articles. If analysts' view was already stored, the number beside the result is not used.
- Once a result is known, no older forecast can change it.
- The ladder counts the days that rely on such a number, and shows how the last step does without them.
- `use_expectations_quoted_beside_the_result: false` in `claims.yaml` brings the strict rule back.

**Starting records.** The paper starts every source at half right, which ignores it. Then no belief could ever move, and no record could ever form. Each tier now starts with a record in `claims.yaml`, for example 18 of 20 for listed papers. **The numbers are guesses.** They fade as real checks come in. An unlisted site still starts at half.

**Facts and predictions have separate records.** A paper can report well and predict badly.

**A quote is only as good as who prints it.** The noise of a quoted claim uses both records. An unknown site cannot borrow the trust of a bank it claims to quote.

**A claim is right** when an official text gives the same figure, or two other independent papers do. A forecast may miss by the usual noise. Figures without a period, such as a debt, are never marked wrong by a later one.

**What was right when.** `claim_check` holds the date on which the truth was known. A record at a moment counts only checks before it (rule TXT-9).

**A text read late joins at the end** of the belief's history, because the ledger may not be rewritten. For equation (10) the order makes almost no difference.

**A company's name is not news.** Claims are dated by their text, even when the company was added to `companies.yaml` later. Otherwise old texts could never be tested.

**The masking audit** reads one text in ten twice. The second time, company names, products, dates and share prices are hidden. Names of people stay visible, so it is not perfect. It costs 10% more requests.

**Article embeddings are word counts for now.** No embedding model has been chosen, and this stand-in needs none. FinBERT runs on your own computer when you install it. It is not a dependency, because it is about 2 GB.

**A step of the ladder counts as better** only when the gain is larger than chance, with days as the unit. Otherwise it says "unsure".

**No expected return without prices.** Equation (11) is fitted once there are 200 finished company-days. Until phase 8 brings the manipulation guard, the best class for a text signal is `FEATURE_ONLY`.

**Libraries.** pypdfium2: reads PDFs, and turns a scanned page into a picture. Tesseract is a separate program and optional: it reads the words in that picture.

## First run with the real model, 23 December 2026

**Gemini 3.5 Flash-Lite got 8 of 10 checks right,** and 99% of its 74 facts had a true quote. Both misses were in the law story and came from our code (issues 26 and 27). They were recreated with the answers in `PLAIN` in `tests/scripted.py`, which gave the same output, and then fixed. The owner ran it again the same day: 10 of 10.

**`try-events` writes every reply to `try-events.txt`,** so the next miss can be read and not guessed at.

## Phase 3, 23 December 2026

**The AI reads, code decides.** The model returns a class, a stage, short facts and quotes. Code finds each quote in the text, or drops the fact. An event whose stage has no quote goes to the review list.

**Words aimed at an AI are cut out before it reads,** and logged. This is only the outer wall. A text can never raise its own standing, because that comes from the publisher's address.

**A step must be confirmed to count.** A law needs an official document (Table 9). Other events need one official or measured source, or two separate news sources, as in Section 11. An unconfirmed step is stored and shown, and it starts no chain search.

**The chance before a step** is the last confirmed chance, or the chance of the stage it must have come from, whichever is higher. This keeps surprise low when we came late.

**Stories.** Code joins an event to a story when the full name of the law or order is the same, or most of the wording is. When it is unclear, the model picks from at most ten stories, or none (prompt P12, new). A finished story closes after ten days, so each quarter's results are a new story. A failed law stays open.

**What costs a request.** Copies and texts on other subjects are not sent. Official texts go first, then news, then the rest. A run stops cleanly when the day's requests are used up, and nothing is read twice.

**An event is dated by its text,** not by when the AI got to it. If a day's requests run out, an event can be added late with an earlier date. `event_reading.read_at` shows when it was really read.

**Prompt P1 is now version 2.** It adds the parties to an event, the day it happened, and whether it is news or only recalled.

**A reply format can be too rich for Google.** Then it is left out of the request. It is also in the instructions, and our own check is the one that counts.

## Model connection, 23 December 2026

**Gemini for both jobs, as the owner asked,** with a free key from AI Studio for testing. The reader is Flash-Lite, the cheaper model. The checker is Flash.

**One class per company.** A company's address, request and reply format are in one class in `providers.py`. Changing company is one class and one line in `models.yaml`.

**No vendor library.** The call is one web request, made with Python's own tools. The request was compared with the one that Google's library (google-genai 3.12) sends, and matches it.

**A replaced model is an error.** Google sends calls for retired models to newer ones. The reply names the model that answered, and a different name stops the run. Otherwise results from two models would be stored under one name.

**No temperature for Gemini.** Version 3.6 and later ignore it. The paper's 0.8 for the proposer has no effect there. Runs are repeated from stored replies.

**Tests never read the settings the owner edits.** They use frozen copies in `tests/fixtures/settings`. One test checks that the real files are valid.

## Phase 2, 23 December 2026

**Two doors, as the owner asked.** All text goes through one intake: news, filings, posts, scrapes and typed notes. The only structured source is NSE. This replaces the paper's four kinds of connector.

**The paper's tiers are kept as a label.** The evidence rule needs to know how much a source can prove. The label is looked up from the publisher's web address after the text is stored. It never changes how a text is handled. An address that is not listed gets the weakest label.

**A page is not believed about itself.** The address must come from the scraper or the person, never from the page. Otherwise any page could call itself a government site.

**A feed is a way in. A publisher is who speaks.** The licence note belongs to the feed (rule EXT-3), the label to the publisher. So one news API needs one note, not one for each newspaper in it.

**Times.** Without a zone, a time is Indian. 03/04/2026 is 3 April. A time that cannot be read is refused. Live text is dated by its arrival, whatever it claims. Old text (`--backfill`) is dated by publication plus a lag, with a day more when only a date is given.

**Old NSE prices count as known from 8 pm.** The daily run freezes at 15:45, before the close is published. So a day's own close can never be used that day.

**Copies.** A copy is found through a sample of five-word pieces, then confirmed on the full texts. The paper suggests MinHash, which estimates the likeness of whole texts and misses shortened copies. Two texts that credit the same agency within 72 hours and share half their wording are one story.

**Unclear names stay unlinked.** "Scorpio" needs a word about vehicles nearby. "Tata Motors" fits two listed companies since the 2025 split, so it needs a word about cars or trucks. Phase 3 can let a model choose.

**Names and owners are dated by when we loaded them.** An edit to `companies.yaml` adds and closes rows and never deletes. A lookup for an earlier day still gives the earlier answer.

**The 50 companies were chosen by the coding model** from the sectors in Section 23, because no list was given. Symbols, ISINs and listing dates come from NSE's list. Brands and other names were typed from general knowledge and need a check.

**Prices are adjusted when read.** Splits, bonuses and dividends are applied to a copy, using only actions known at that moment. A bonus of preference shares or debentures is not a share bonus. Rights issues and demergers are not adjusted, so they show up as unexplained moves.

**Not built:** translation and embeddings. Both need a model. (PDFs came in phase 4.)

**Library.** trafilatura: finds the article inside a web page. This is hard to do well by hand.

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

**No vendor adapters yet** (added later, see above). The client accepts any object with a `model` name and a `complete` method. The first real call is in phase 3, and the two model families have not been chosen.

**Libraries.** NumPy and SciPy: the paper's maths. DuckDB: the local database. PyYAML: the settings file. jsonschema: checks settings, messages and model replies. pytz: DuckDB 1.x needs it to return times (2.0.1 does not). tzdata: time zones on Windows. psycopg, optional: PostgreSQL. pytest, for development: the tests.
