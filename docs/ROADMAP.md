# Roadmap

From Section 23 of the paper. Do not start a phase until the one before it passes. "Gn" are the golden tests of Section 23.1. Open questions are listed in [PAPER_ISSUES.md](PAPER_ISSUES.md).

## Phase 1. Skeleton: done

- [x] Repository, settings, database, core maths, model client with replay, ledger
- [x] The appendix tests pass (24 of 24), and both worked-example scripts give the printed numbers
- [x] A dummy prediction can be written, hashed and read back
- [x] Every test passes on DuckDB and on PostgreSQL 16

Requirements covered: ARC-2 (stored and replayed model calls), KG-1 and KG-2 (as-of query), RTR-1, RTR-2, and the storing half of ARC-1, EXT-5, MAT-1 and RTR-3. The outcomes of G1, G6 and G13 are checked at the level of the maths. The full tests need their phases.

## Phase 2. Data

- [ ] One official, one news, one measured and one price connector (EXT-1 to EXT-5)
- [ ] Cleaning, duplicates, units (CLN-1 to CLN-3)
- [ ] Entity service for 50 companies (CLN-4)
- [ ] G4, G8 and G10 pass; quality gates run daily

Needed first: the list of 50 companies; which four sources, with a written licence note for each; whether NSE's non-display policy covers this use.

## Phase 3. Events

- [ ] Event extraction, stages, threads and surprise (EVT-1 to EVT-6)
- [ ] G5 and G7 pass; a person agrees with the stage on 90% of 100 events

Needed first: two model families with API keys; someone to label 100 events.

## Phase 4. Text I

- [ ] Claims, belief ledger, base rates, source records, for news and filings (TXT-1 to TXT-6, TXT-9, TXT-10)
- [ ] G11, G12, G14 and G16 pass; 90% of 300 checked claims are right; the ladder of baselines runs

## Phase 5. Graph and cards

- [ ] Edge store, sensitivity cards for 50 companies (KG-1 to KG-4)
- [ ] G2 and G3 pass; 90% of 100 sampled quotes support their edge

## Phase 6. Chains and evidence

- [ ] Proposer with three viewpoints, merging, search, judge, critic, hop scores (CHN-1 to CHN-5, EVD-1 to EVD-4)
- [ ] The Fortuner and Scorpio chains are found without hints; baselines run

## Phase 7. Value and routing

- [ ] Materiality, awareness, router, ledger integration (MAT-1 to MAT-3, AWR-1 to AWR-3, RTR-1 to RTR-3)
- [ ] G1, G6 and G9 pass

Needed first: a yes or no on issue 4, the change to equation (6).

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
