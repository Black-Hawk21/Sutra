# Roadmap

From Section 23 of the paper. Do not start a phase until the one before it passes. "Gn" are the golden tests of Section 23.1. Open questions are listed in [PAPER_ISSUES.md](PAPER_ISSUES.md).

## Phase 1. Skeleton: done

- [x] Repository, settings, database, core maths, model client with replay, ledger
- [x] The appendix tests pass (24 of 24), and both worked-example scripts give the printed numbers
- [x] A dummy prediction can be written, hashed and read back
- [x] Every test passes on DuckDB and on PostgreSQL 16

Requirements covered: ARC-2 (stored and replayed model calls), KG-1 and KG-2 (as-of query), RTR-1, RTR-2, and the storing half of ARC-1, EXT-5, MAT-1 and RTR-3. The outcomes of G1, G6 and G13 are checked at the level of the maths. The full tests need their phases.

## Phase 2. Data: built, waiting for real data

- [x] One intake for all text: JSON, scrapes, tables, typed (EXT-1, EXT-2, EXT-3, EXT-5)
- [x] NSE reader: prices, corporate actions, securities, index lists
- [x] Cleaning, copies, units (CLN-1 to CLN-3), and removal of deleted posts (TXT-8)
- [x] Entity service with a first list of 50 companies (CLN-4)
- [x] Quality checks (EXT-4 and Table 8, except scanned text, translation and number size)
- [x] G4, G8 and G10 pass
- [ ] Licence notes filled in for the feeds you use, NSE included
- [ ] The daily job has run on real data for a week, and the alerts make sense
- [ ] Someone has checked the names and brands in `companies.yaml`

## Phase 3. Events: built, waiting for a person's judgement

- [x] Gemini is connected, with its format checked against Google's own library
- [x] `python -m sutra try-model` works with the owner's key (23 December 2026)
- [x] Event extraction, stages, stories and surprise (EVT-1 to EVT-6)
- [x] G5 and G7 pass with answers written by hand
- [x] `python -m sutra try-events` is right with the real model: 10 of 10 (23 December 2026)
- [ ] A person agrees with the stage of 90 out of 100 real events

## Phase 4. Text I: built, waiting for the real model and a person's judgement

- [x] Reading PDF filings, with text recognition for scans
- [x] Claims, belief ledger, base rates, source records, for news and filings (TXT-1 to TXT-6, TXT-9, TXT-10)
- [x] G11, G12, G14 and G16 pass with answers written by hand
- [x] The ladder of baselines runs, on an invented market (`python -m sutra ladder --demo`)
- [x] `python -m sutra try-claims` is right on what the real model answered (23 December 2026). It gave 14 of 15 by itself, and code now adds the last one
- [ ] The ladder has run on real prices. It needs about 260 company-days, and 210 trading days of prices before the first one
- [ ] FinBERT and the AI score have run on real texts. FinBERT has only been tested with a stand-in
- [ ] A person agrees with 270 out of 300 real claims

## Phase 5. Graph and cards: built, waiting for company reports and a person's judgement

- [x] Edge store with two dates on every link, and one service for names (KG-1, KG-2, KG-4)
- [x] Links from shares that move together are kept in a layer of their own (KG-3)
- [x] Links are read from news and filings, and a card from a company's own report, with page numbers
- [x] G2 and G3 pass with answers written by hand
- [ ] `python -m sutra try-graph` is right with the real model
- [ ] Cards for the 50 companies. This needs their annual reports. Until then `python -m sutra graph --imagine 50` gives ideas, which may not be used in a score
- [ ] A person agrees that 90 out of 100 real quotes show their link

## Phase 6. Chains and evidence

- [ ] Proposer with three viewpoints, merging, search, judge, critic, hop scores (CHN-1 to CHN-5, EVD-1 to EVD-4)
- [ ] The Fortuner and Scorpio chains are found without hints; baselines run

## Phase 7. Value and routing

- [ ] Materiality, awareness, router, ledger integration (MAT-1 to MAT-3, AWR-1 to AWR-3, RTR-1 to RTR-3)
- [ ] G1, G6 and G9 pass

## Phase 8. Text II

- [ ] Social counts and samples, crowd measures, manipulation guard, blogs, filing changes, narratives (TXT-7, TXT-8)
- [ ] G13, G17 and G18 pass; a person has reviewed the guard on 50 flagged cases

## Phase 9. Fusion and outputs

- [ ] Ownership rule, fusion, panel, message, overlay, memo (FUS-1 to FUS-3, OUT-1 to OUT-4)
- [ ] G15 passes; schema tests pass; a test optimiser accepts the views

## Phase 10. Forward test

- [ ] Run daily with no capital. Resolve hops and claims weekly
- [ ] Gate 1, then gate 2, for each channel separately

## Phase 11. Widen

- [ ] Full universe, more classes, watch rules, fitted calibrators, embeddings challenger
- [ ] Each addition improves the ledger metrics
