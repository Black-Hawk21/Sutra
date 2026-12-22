# Faults found in the design paper (v0.2)

The paper's code is kept exactly as printed in `tests/paper/original/`. Each fix has a test that first shows the fault on that code. For valid inputs the corrected code gives the same numbers, and every number printed in Tables 3, 17, 19, 20 and 23 and in Section 16.7 still comes out. The simulations behind Tables 11 and 24 are not in the paper, so those were not checked.

## Fixed in phase 1

| # | Fault | Effect | Fix |
|---|---|---|---|
| 1 | A missing number (NaN) fails no comparison, so `route` and `route_text` return `FUNDAMENTAL` with no reasons. | Broken data becomes the best possible signal. | Missing numbers raise an error. |
| 2 | `awareness(NaN)` returns 0. | If the social source is down, the link counts as unknown to everyone. This breaks AWR-3. | An unknown count raises an error. |
| 3 | The `IMMATERIAL` gate uses the 95th percentile. For a loss that is its smallest end. | The same effect is `FUNDAMENTAL` as a gain and `REJECT` as a loss. This breaks CHN-4. | `value_p95` works on sizes. |
| 4 | **Equation (6)** divides the past move by the full effect, E[MV]. A fair market only prices the expected effect, u·π·E[MV]. | In the Section 16.7 case, if the price has already moved by all 460 bp we expected, the paper still sees 278 bp left and accepts the trade. | `chain_priced_share` divides by u·π·E[MV]. The paper's text example already does this. |
| 5 | A loss-making company gives a negative profit to divide by. | Good news gets a negative sign. Zero profit gives infinity. | `materiality` refuses a profit or P/E of zero or less. Section 12.2 says to use revenue or book value there. |
| 6 | A misspelt source tier is ignored. | Evidence is lost without a word. | Unknown tiers raise an error. |
| 7 | A source with infinite noise still counts as a new origin in `revise`. | A source judged worthless is enough to escape `NOT_NEW`. | Only sources that could move the belief are counted. |
| 8 | `coordination([])` divides by zero. | Every company with no posts that day stops the run. | No posts gives 0. |
| 9 | Closing an edge by setting `valid_to` changes past answers. | A rerun of 1 December sees a closure that was learned on 10 December. This breaks KG-1 and ARC-2. | Closures go in their own dated table, `edge_closure`. |
| 10 | Prompts P5, P6 and P11 lack the line that Appendix A says every such prompt has. P5 and P11 also put quoted text among the instructions. | A hostile quote could steer the critic. This breaks EXT-5. | The three prompts are now version 2. |
| 11 | A hash chain cannot show that its last rows were deleted, or that it was rebuilt. | The ledger could be improved after the fact. | `anchor` writes the newest hash to a file kept in git. |
| 12 | The as-of query turns a time into a date using the server's time zone. | On a server set to UTC, dates are a day behind between midnight and 05:30 in India. | Every connection is set to Indian time. |
| 13 | `mean_bps` and `sd_bps` may not be empty, but a stock stopped by the manipulation guard has neither, and RTR-3 wants it stored. | A made-up number would enter the record. | The row is marked as unscored, and reads back as empty. |

Issue 4 changes a formula in the paper. The owner confirmed it on 23 December 2026. For an event that became more likely it can only make the system more cautious. For an event that became less likely (u below zero) it also corrects the sign: equation (6) would count a fall that we predicted as nothing priced in.

## Fixed in phase 2

| # | Fault | Effect | Fix |
|---|---|---|---|
| 14 | Near copies are found by comparing whole texts. Newspapers often print only the first paragraphs of an agency story. | One story counts as several independent sources. | A shorter text that sits inside a longer one is a copy too. |
| 15 | A monthly report with new figures reads like a copy of last month's. | New information is thrown away as old. | A different figure in the same place means a new text. |
| 16 | EXT-1 says the raw store never deletes. TXT-8 says a deleted post must go. | The two rules cannot both hold. | `remove` blanks the words everywhere, stored model calls included, and keeps the row, its times and its counts. |
| 17 | `clean_document` has no cleaning version and allows one row per document (CLN-1). | A new setting would overwrite old results. | The table is replaced. The version is a hash of all settings that can change the result. |
| 18 | A stock split gives a share a new ISIN, and prices are stored by ISIN. | The price history breaks at each split, and a 95% fall goes unnoticed. | History and checks work by company. |

## Still open

These belong to later phases. Settle each one when its phase starts.

| Phase | Question |
|---|---|
| 3 | On a free key Google may use and read what is sent. The licence notes of the feeds speak of private use. Before phase 3 sends any article, each feed needs its own yes or no for being sent to an outside model. |
| 3 | Text in other languages waits for a translator. Prompts exist for reading, not for translating. |
| 3 | Rewritten copies that credit nobody still count as independent. The paper finds them with embeddings, and no embedding model has been chosen. Until then, two such news texts could pass the evidence rule. |
| 3 | The message example uses the class `corporate.results` and the stage `published`. Neither is in the lists of Section 7. Section 8.5 also needs guidance, capital returns, analyst actions and leadership changes. |
| 4 | A new source starts at reliability 0.5, which means infinite noise. So every news source is ignored until it has a record. Trusted agencies may need a starting record. |
| 5 | `edge.strength` has no date. Changing it in place would leak like issue 9. Write a new edge instead. |
| 5 | The message example uses the relation `SOLD_BY`, which is not in Table 14. |
| 6 | The paper wants two model families to judge evidence apart. Both jobs are Gemini for now. Agreement between them must not count as independent until one is changed. |
| 6 | In `combine_chains`, a new chain that shares edges with two separate chains lowers the total, for example from 0.70 to 0.50. More support should not reduce confidence. |
| 6, 8, 9 | These limits are in the text but not in the settings: 5 chains per company, 30 days of silence after a manipulation flag, 1.5% risk per thread, 5% of daily traded value, and a holding period of 2 half-lives. |
| 7 | The check for lakh and crore mistakes compares a number with the company's size. That needs company accounts, which are not loaded yet. |
| 7 | There is no reason code for "awareness unknown" or "could not be scored". Adding one changes the message version. |
| 8 | `route_text` stops at its first failure. ARC-4 asks for a full list of reasons. |
| 9 | `security.shortable` has no date and is false for every share until a futures list is loaded. |
| 9 | If NSE moves an ex-date, the old and new dates both stay stored, and the action would count twice. |
| 10 | Hop outcomes are checked against measured data such as vehicle registrations. NSE is the only structured source, so these figures will have to come in as text. |
| 10 | `hop_outcome` has no key and expects an empty field to be filled in later. The ledger is meant to be insert-only. |
