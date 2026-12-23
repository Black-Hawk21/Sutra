# Faults found in the design paper (v0.2)

The paper's code is kept exactly as printed in `tests/paper/original/`. Each fix has a test that first shows the fault on that code. For valid inputs the corrected code gives the same numbers, and every number printed in Tables 3, 17, 19, 20 and 23 and in Section 16.7 still comes out. The simulations behind Tables 11 and 24 are not in the paper, so their numbers were not checked. The pattern of Table 11 is tested on a similar invented world.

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

## Fixed in phase 3

| # | Fault | Effect | Fix |
|---|---|---|---|
| 19 | Prompt P1 asks the model for the low and high value and unit of each number. Turning "Rs 15.86 crore" into rupees is a calculation (MAT-1). | One slip between lakh and crore is a factor of 100. | The model points at the words. Code reads the number. |
| 20 | Surprise is the change in chance between two stages. If the first thing we see is "passed by both houses", the change is 0.90. | A step that everyone followed for months looks like a shock. | Each stage has a "before" chance: that of the stage it must have come from. |
| 21 | A text on today's vote often recalls last April's defeat. | The recalled defeat would end the new bill. | The model marks what is only recalled. Such a step is stored with no surprise. |
| 22 | Nothing says what an unproven report does to a story. | One false post, "passed by both houses", would hide the true steps after it. | Only confirmed steps move a story. |
| 23 | Table 9 has chances for laws only. Orders, results and strikes have none. | Most events would have no surprise. | Two more ladders, "deal" and "report". **The numbers are guesses** and are marked as such in `events.yaml`. |
| 24 | The class list lacks results, guidance, capital, leadership and analyst views, which the paper's own examples use. | Most company news would go to the review list. | Added, and marked. |
| 25 | The Hindi full stop lies among the letters in Unicode. (Our own fault, from phase 2.) | A name at the end of a Hindi sentence was not found. | It no longer counts as a letter. |
| 26 | A text says "the Rajya Sabha passed the bill". That is one house. Only the story shows that it was the second. (Found with the real model.) | The step "passed by both houses" is missed. | Code compares the houses within a story. |
| 27 | The names of two bills do not show that they do the same thing. (Found with the real model.) | A failed bill and its replacement become two stories (EVT-2). | The question to the model now holds the start of each text. The number of an amendment settles the clear cases. |
| 28 | That question was stored without naming all texts in it. (Our own fault.) | A removed post could live on in a stored question (TXT-8). | All texts are named, and removal finds them. |

## Fixed in phase 4

| # | Fault | Effect | Fix |
|---|---|---|---|
| 29 | A new source starts at reliability 0.5, which means infinite noise. | Every source is ignored, so no belief moves, no claim is checked and no record forms. | Each tier starts with a record in `claims.yaml`. **The numbers are guesses.** |
| 30 | `claim` has the fields `resolved` and `correct`, to be filled in later, and no date for them. | A record "as of June" would count what was learnt in July. This breaks TXT-9. | A separate table, `claim_check`, with the date. |
| 31 | `belief` is kept by company, aspect and period, with no unit. | "Sales grew 15%", "sales of Rs 1,200 crore" and "SUV sales grew 30%" would update one number. | A belief is kept by topic: measure, unit and part. |
| 32 | The list of aspects has no place for profit. | The figure that results are judged by has no home, or lands in "margin". | "profit" is added. |
| 33 | The level scale is "far above normal". | More debt would count as good news. | The scale says how good it is for the business. |
| 34 | "Each origin once" counts texts. (TXT-4) | One analyst, quoted by ten papers that wrote their own articles, would count ten times. | The same speaker with the same figure is one origin too. |
| 35 | The noise of a claim uses one record. | An unknown site could invent a quote from a trusted bank. | A quoted claim uses the records of the speaker and of the publisher. |
| 36 | Empty cells in the phase 3 judging sheet held a stray apostrophe. (Our own fault.) | A sheet that was only partly filled in was refused. | Fixed, and old sheets can be read. |
| 37 | Rule TXT-5 counts only expectations stored before the result is read. The paper gets them from a licensed feed, which we do not have. | Most results would be compared with past figures only, and not with what the market expected. | Expectations printed beside the result are used, by the owner's decision, and counted separately. |
| 38 | The list of aspects has no place for mergers, stake sales and the sale of a plant. (Found with the real model.) | Such news gives no claim. | "deals" is added. |
| 39 | "From Rs 1,400 crore to Rs 900 crore" was read as a range. (Our own fault, from phase 2.) | A fall in debt became one figure in the middle. | It is two figures. |

## Fixed in phase 5

| # | Fault | Effect | Fix |
|---|---|---|---|
| 40 | `edge.strength` has no date. (Open since phase 1.) | A new number changed in place would rewrite the past, like issue 9. | Each number is a row of its own. |
| 41 | An idea has no evidence, and `edge` has no date for when it was thought of. | An idea of today would be on the map of last year. | `edge_made` holds the date, the model and the reason. |
| 42 | The card has places, and Table 14 has no relation for them. | "India 88%" could not become a link. | SELLS_IN and HAS_PLANT_IN are added. |
| 43 | REQUIRES has one sign. | A rule that makes airbags compulsory is good for airbags and a cost for the car maker. | The sign depends on what stands at the other end. |
| 44 | The daily reload of `companies.yaml` closed every link that the file does not have. (Our own fault, from phase 2. No other links existed then.) | It would have closed what was read in texts. | It closes only its own. |

## Still open

These belong to later phases. Settle each one when its phase starts.

| Phase | Question |
|---|---|
| any | The licence note of the `json` feed speaks of private use, and a free key lets Google use what it is sent. The owner switched it on for testing with no private data (23 December 2026). Look again before a paid news source is added. |
| 6 | A rule on a product reaches its maker in two steps: tax on SUVs, SUVs, maker. The card shows only what acts on the company itself. |
| 6 | Two different safety norms get one node, "safety norm", when the text gives no other name. |
| 6 | Text in other languages is read for events in its own language. The search for evidence will need a translation. |
| 6 | Rewritten copies that credit nobody still count as independent. The paper finds them with embeddings, and no embedding model has been chosen. Until then, two such news texts could pass the evidence rule. |
| 9 | The message example uses the stage `published`. Our name for it is `reported`. |
| 8 | A number whose period is not stated is not used. A single order win is the usual case. It needs a rule of its own, such as its size against yearly sales. |
| 8 | A growth rate and a sum of money about the same sales are two beliefs. Last year's figure would join them. |
| 8 | A rumour is held apart, and nothing yet marks it as confirmed or denied when it has no number. |
| 8 | Long filings are read up to 3,000 words. The rest needs the section reader for filings. |
| 9 | The message example uses the relation `SOLD_BY`, which is not in Table 14. |
| 6 | The paper wants two model families to judge evidence apart. Both jobs are Gemini for now. Agreement between them must not count as independent until one is changed. |
| 6 | The judge sees a passage without its date. "Expected to bid" was read by Gemini as contradicting "has won", which is fair on the day but wrong evidence later. A text from before an event must not count against it. |
| 6 | In `combine_chains`, a new chain that shares edges with two separate chains lowers the total, for example from 0.70 to 0.50. More support should not reduce confidence. |
| 6, 8, 9 | These limits are in the text but not in the settings: 5 chains per company, 30 days of silence after a manipulation flag, 1.5% risk per thread, 5% of daily traded value, and a holding period of 2 half-lives. |
| 7 | The check for lakh and crore mistakes compares a number with the company's size. That needs company accounts, which are not loaded yet. |
| 7 | There is no reason code for "awareness unknown" or "could not be scored". Adding one changes the message version. |
| 8 | `route_text` stops at its first failure. ARC-4 asks for a full list of reasons. |
| 9 | `security.shortable` has no date and is false for every share until a futures list is loaded. |
| 9 | If NSE moves an ex-date, the old and new dates both stay stored, and the action would count twice. |
| 10 | Hop outcomes are checked against measured data such as vehicle registrations. NSE is the only structured source, so these figures will have to come in as text. |
| 10 | `hop_outcome` has no key and expects an empty field to be filled in later. The ledger is meant to be insert-only. |
