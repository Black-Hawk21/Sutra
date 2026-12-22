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

Issue 4 changes a formula in the paper, so it should be confirmed before phase 7 uses it. For an event that became more likely it can only make the system more cautious. For an event that became less likely (u below zero) it also corrects the sign: equation (6) would count a fall that we predicted as nothing priced in.

## Still open

These belong to later phases. Settle each one when its phase starts.

| Phase | Question |
|---|---|
| 2 | EXT-1 says the raw store never deletes. TXT-8 says a deleted post must go within 48 hours. The raw store needs a way to blank a body but keep its row. Stored model calls contain the text too (`llm_call.doc_ids` finds them). |
| 2 | CLN-1 asks for the cleaning version of each field. `clean_document` has no column for it, and its key allows only one version per document. |
| 3 | The message example uses the class `corporate.results` and the stage `published`. Neither is in the lists of Section 7. Section 8.5 also needs guidance, capital returns, analyst actions and leadership changes. |
| 4 | A new source starts at reliability 0.5, which means infinite noise. So every news source is ignored until it has a record. Trusted agencies may need a starting record. |
| 5 | `edge.strength` has no date. Changing it in place would leak like issue 9. Write a new edge instead. |
| 5 | The message example uses the relation `SOLD_BY`, which is not in Table 14. |
| 6 | In `combine_chains`, a new chain that shares edges with two separate chains lowers the total, for example from 0.70 to 0.50. More support should not reduce confidence. |
| 6, 8, 9 | These limits are in the text but not in the settings: 5 chains per company, 30 days of silence after a manipulation flag, 1.5% risk per thread, 5% of daily traded value, and a holding period of 2 half-lives. |
| 7 | There is no reason code for "awareness unknown" or "could not be scored". Adding one changes the message version. |
| 8 | `route_text` stops at its first failure. ARC-4 asks for a full list of reasons. |
| 10 | `hop_outcome` has no key and expects an empty field to be filled in later. The ledger is meant to be insert-only. |
