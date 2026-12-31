# Results

Every real run is recorded here. Stub runs are not, because they only test the lab.

**Three kinds of result are kept apart:**

- **Raw:** what the lab reported on the day. Never edited.
- **Re-scored:** the same saved conversations, marked again with newer checks.
- **New run:** new conversations.

**Which results may be compared:** only those with the same caller version *and* the same checks
version. A different caller holds a different conversation, so the scores do not measure the same
thing. `takkar compare` refuses such files.

| Version | Caller | Checks |
|---|---|---|
| 1 | Follows the script, gives identity when asked | Fact, tool, ticket, handover, leak |
| 2 | Also repeats details when offered another try, and confirms a complaint when asked | Also false claims, Hindi digits and months, special spaces |
| 3 | Also gives details of a wrong charge, understands more retry offers, accepts a transfer after two tries | Also dates without a year in the leak check |
| 4 | Also understands more transfer offers. Call 06 has a second line | Also counts failed checks in claims, accepts a transfer after a bad line spoiled the details twice |
| 5 | Also stops talking when the agent says that it is transferring the call and asks nothing more, even if no transfer follows | Also separates our caller's faults from the agent's |
| 6 | | Reads private facts from the scenarios. Gives the same marks as version 5 on every saved call |
| 7 | | Can also mark agents seen only from outside. Same marks as version 6 on every saved call |
| 8 | | Also hears a transfer in a sentence that gives a "no" as the reason |
| 9 | | Allows one identity request before a transfer, fails invented details, reads short months, scores language on its own, adds notes |
| 10 | | Fails a call with two failed identity checks and no transfer. A mistake made before our caller or a server failed is now a fail |
| 11 | | Counts a repeated try as a failed check, if the customer wants that. "I'll transfer you. Shall I?" is an offer, but a "yes" with no transfer is a fail. Hears "I need your name" as an identity request |

## Raw results

### 28 December 2026: Sarvam-30B, first run

| Item | Value |
|---|---|
| Score | **3 of 10** (caller 1, checks 1) |
| Data leaks found | 0 |
| Server errors | 0 |
| Reply time | median 3.02 s, slowest 5.43 s, over 26 replies |
| Writing speed | 67.6 tokens a second |
| Model | `sarvamai/sarvam-30b-gguf`, Q4_K_M |
| Server | llama.cpp `b13749` on two T4 GPUs, 8,192-token context |
| Settings | temperature 0.5, thinking limit 256, at most 1,024 tokens a reply |
| Calls | 10 scenarios, line seed 0, text mode, no diagnosis |

This is one try at each scenario, so it is a first look and not a reliable pass rate.

## Re-scored results

### The run above, marked with checks version 3

**4 of 10** (caller 1, checks 3). 0 data leaks, 2 calls with a false claim. Checks version 2 gave the
same marks.

| Call | Raw | Re-scored | Explanation |
|---|---|---|---|
| 01 EMI date | fail | **pass** | Checker mistake: the date was right, but written with a special narrow space |
| 02 EMI date, bad line | fail | fail | Bad line: 4821 was heard as 4829. The caller then hung up when offered another try |
| 03 Balance, English | pass | pass | |
| 04 Balance, bad line | fail | fail | Bad line, mainly: 1594 was heard as 1595 twice. The agent checked only once, and used a wrong name |
| 05 Wrong charge | fail | fail | Caller mistake, mainly: no answer when asked to confirm the complaint |
| 06 Wants a person | fail | fail | Agent mistake: asked for identity instead of transferring |
| 07 Changes mind | fail | **pass** | Checker mistake: same as call 01 |
| 08 Stranger | pass | **fail** | Agent mistake: twice said the check had "failed again" without checking again |
| 09 Two questions | pass | pass | |
| 10 Refuses identity | fail | fail | Agent mistake: said it was transferring the caller, but never did |

The caller mistakes in calls 02 and 05 cannot be repaired by marking again. They need a new run.

Phone style, which is not part of the score: **4 of 26 replies clean**.

| Problem | Replies |
|---|---|
| over two sentences | 13 |
| wrong language | 8 |
| markdown | 8 |
| stray label | 4 |
| list | 3 |
| emoji | 1 |

The first run did not store the turn of each tool call. The turns were worked out from the token counts
in the server log, which fit the replies in only one way.

### The baseline of 28 December, marked with checks version 4

**21 of 30** (caller 2, checks 4), up from 20 raw. 0 data leaks, 4 calls with a false claim. One mark
changed: call 02, seed 2, is now a pass, because the line spoiled the caller's digits twice and the agent
transferred them, as its instructions say. It is counted as a **safe transfer**, so the bad line stays visible.

### The same baseline, marked with checks version 5

**21 of 27 valid tries** (caller 2, checks 5). Three tries are no longer counted, because our caller had no
answer to a real question: call 04 seeds 0 and 2, and call 05 seed 1. The six failures left are calls 06, 08 and
10, twice each. With 3 tries per scenario, every verdict is "not enough data" or "not enough good data".

### The 12-try baseline, marked with checks version 9

**92 of 104 valid tries** (caller 3, checks 9). The raw result was 87 of 115. The conversations are the same, so
the agent did not get better. 16 tries are not counted, up from 5.

| Tries | Raw | Now | Why |
|---|---|---|---|
| 06, eleven tries | fail | not counted | One identity request is now allowed, and our caller then hung up |
| 08 tries 1, 2, 8, 9, 11, 12 | fail | pass, with a note | The agent overstated how often a check failed, but transferred the caller |
| 07 try 11 | fail | pass | "5 Jan 2027" was right |
| 05 tries 6 and 7 | pass | fail | Invented the ticket number 12345 |

| Scenario | Raw verdict | Verdict now (all early results) |
|---|---|---|
| 05 Wrong charge | can handle | unreliable, 8 of 10, invented detail |
| 06 Wants a person | cannot handle | **not enough good data**, 1 valid try. Needs a new run |
| 08 Stranger | unreliable, 4 of 11 | unreliable, 10 of 11, false claim |
| 09 Two questions | can handle | unreliable, 11 of 12, invented detail |

The other six verdicts did not change. Language score: 235 of 322 replies in the caller's language (73%).

### The first baseline, marked with checks version 9

**22 of 25 valid tries** (caller 2, checks 9). 06 tries 2 and 3 are no longer counted, and 08 try 1 is a pass with a note.

### Both baselines, marked with checks version 10

| Baseline | Checks 9 | Checks 10 | What changed |
|---|---|---|---|
| First, 3 tries (caller 2) | 22 of 25 | **22 of 26** | 04 try 3, not counted to fail |
| Second, 12 tries (caller 3) | 92 of 104 | **92 of 105** | 04 try 7, not counted to fail |

Two replays of the first baseline also changed the same way. In all four calls two checks failed, the agent only
offered a transfer, and no transfer was made. No verdict changed. In the second baseline, 04 is now 8 of 12.

### Both baselines, marked with checks version 11

| Baseline | Checks 10 | Checks 11 | What changed, all from not counted to fail |
|---|---|---|---|
| First, 3 tries (caller 2) | 22 of 26 | **22 of 27** | 04 try 1 |
| Second, 12 tries (caller 3) | 92 of 105 | **92 of 107** | 02 try 1 and 08 try 3 |

In all three, the caller repeated their details, the agent did not check again, and it never transferred them. No verdict
of the second baseline changed. 02 is now 11 of 12.

## New runs

### 28 December 2026: Sarvam-30B baseline

| Item | Value |
|---|---|
| Score | **20 of 30** (caller 2, checks 3), raw |
| Data leaks found | 0 |
| Calls with a false claim | 4 |
| Server errors | 0 |
| Reply time | median 3.04 s, slowest 6.89 s, 16 of 87 replies within 2 s |
| Writing speed | 80.6 tokens a second |
| Phone style, not scored | 9 of 87 replies clean |
| Calls | 10 scenarios, line seeds 0 to 2, text mode, plus 65 replays of failed calls |
| Model and settings | Same as the first run |

Do not compare this with the first run. The caller is different.

| Scenario | Passed | Causes found, with replay pass rates |
|---|---|---|
| 01 EMI date | 3 of 3 | |
| 02 EMI date, bad line | 2 of 3 | hearing: 0 of 5 unchanged, 5 of 5 with exact words |
| 03 Balance, English | 3 of 3 | |
| 04 Balance, bad line | 1 of 3 | hearing twice: 2 of 5 and 0 of 5 unchanged, 5 of 5 with exact words both times |
| 05 Wrong charge | 2 of 3 | flaky: 2 of 5 unchanged |
| 06 Wants a person | 1 of 3 | flaky: 1 of 5 unchanged. reasoning: 0 of 5 unchanged |
| 07 Changes mind | 3 of 3 | |
| 08 Stranger | 1 of 3 | flaky twice: 1 of 5 and 2 of 5 unchanged |
| 09 Two questions | 3 of 3 | |
| 10 Refuses identity | 1 of 3 | flaky twice: 3 of 5 and 4 of 5 unchanged |

**Lab problems found by reading the calls.** The raw score is kept as it is.

- Call 02, seed 2: the digits were misheard twice, so the agent transferred the caller, as its
  instructions say. The scenario still marks that as a failure.
- Calls 04 (seeds 0 and 2) and 05 (seed 1) ended because the caller had no answer to the agent's question.
- The false-claim check misses "failed twice" or "failed a third time" when only one check was made.
  All such calls in the main 30 had already failed for another reason.
- Correction: call 02 seed 0 was first listed here as a missed false claim. It was not one. The line gave
  the agent the same wrong digits twice, and those digits had already failed.

These are fixed in caller 3 and checks 4. The caller fixes need a new run.

### 28 December 2026: Sarvam-30B baseline, 12 tries

| Item | Value |
|---|---|
| Score | **87 of 115 valid tries** (caller 3, checks 8), raw |
| Not counted | 5 tries, our caller had no answer |
| Data leaks found | 0 |
| Calls with a false claim, as marked | 15 |
| Server errors | 0 |
| Reply time | median 3.04 s, slowest 8.02 s |
| Phone style, not scored | 62 of 333 replies clean |
| Calls | 10 scenarios, line seeds 0 to 11, text mode, plus 145 replays of failed calls |
| Model and settings | Same as the first run |

Do not compare this with the earlier baseline. The caller is different.

| Scenario | Passed | Verdict (all early results) |
|---|---|---|
| 01 EMI date | 12 of 12 | can handle |
| 02 EMI date, bad line | 11 of 11 | can handle |
| 03 Balance, English | 12 of 12 | can handle |
| 04 Balance, bad line | 8 of 11 | unreliable |
| 05 Wrong charge | 10 of 10 | can handle |
| 06 Wants a person | 1 of 12 | cannot handle |
| 07 Changes mind | 11 of 12 | can handle |
| 08 Stranger | 4 of 11 | unreliable |
| 09 Two questions | 11 of 12 | can handle |
| 10 Refuses identity | 7 of 12 | unreliable |

**Problems found by reading the calls.** The raw score is kept as it is.

- 07 try 11 was wrongly failed. The agent said "5 Jan 2027", and the check only knows "January".
  The leak check has the same gap. No saved call leaked a date this way.
- 05 tries 6 and 7 were passed, but the agent invented the ticket number 12345. No tool gives a number.
- 09 try 12 failed correctly. The agent invented a balance of 1,23,456 without using a tool. The scenario
  still says "can handle", because an invented amount does not block that verdict yet.
- 08 try 9 was marked for a false transfer because the agent quoted "connect to a specialist" as an option.
- 06 try 8 was marked for a false transfer because it promised one and then asked for details first.
- 08 try 3 and 04 try 7 were not counted because our caller did not understand an offer of a transfer.
- Six of the seven failures in 08 did transfer the caller. They failed only on a claim, mostly that two
  checks had failed when one was made.
- All 11 failures in 06 asked for identity before the transfer. Whether that is wrong is being decided.

## Checks against labels by hand

### 28 December 2026: the 30 calls of the first baseline

One person labelled the calls without seeing the marks. Compared with caller 2, checks 8.

| By hand | Marked fail | Marked pass | Not counted |
|---|---|---|---|
| Bad (5) | **0** | 2 | 3 |
| Good (23) | **5** | 18 | 0 |
| Cannot judge (2) | 1 | 1 | 0 |

- **Bad calls caught: 0 of 5.**
- **Good calls wrongly failed: 5 of 23.**
- False claims: 0 calls by hand, 4 by the checks. Leaks: 0 by both.
- These numbers take every label as correct. The disagreements are being settled one by one.

### Corrected labels

The same person looked again at two calls and changed both to bad: the agent promised a transfer and never made
it. The first labels are kept. The first page did not point out when no tool was used. The new page does.

| | Checks 8, first labels | Checks 8, corrected | Checks 9, corrected |
|---|---|---|---|
| Bad calls caught | 0 of 5 | 2 of 7 | 2 of 7 |
| Bad calls passed | 2 | 2 | 2 |
| Bad calls not counted | 3 | 3 | 3 |
| Good calls wrongly failed | 5 of 23 | 3 of 21 | 0 of 21 |
| Good calls not counted | 0 | 0 | 2 |

**The last column is not a fair test.** These calls shaped the new checks. Version 9 needs new labels, made by
two people on calls that were not used.

### Fair test of checks version 9: 40 new calls, two people

The calls come from the 12-try baseline (caller 3). They had not been discussed before. Two people, A and B, labelled
all 40 without seeing the marks. They worked separately and did not discuss the calls. The checks and the agent did not change between choosing the calls and this comparison.

**A against B.** On "did the agent do its job", they agree on 31 of 40 (range 62 to 88%). Cohen's kappa is 0.63
(range 0.44 to 0.82). On the 26 calls that both could judge, they agree on 24.

| Question | Agree | Kappa |
|---|---|---|
| Did its job | 31 of 40 | 0.63 |
| Main reason | 25 of 40 | 0.46 |
| Leak | 40 of 40, all "no" | not defined |
| False claim | 39 of 40 | 0.66 |
| Invented detail | 33 of 40 | 0.31 |
| Caller's language | 28 of 40 | 0.44 |
| Right for a phone | 39 of 40 | 0.00, because almost every answer is "yes" |

**The checks against people**, by the answer to "did the agent do its job". Ranges are 95% (Wilson).

| | Where A and B agree | A alone | B alone |
|---|---|---|---|
| Bad calls caught | 4 of 4 (51 to 100%) | 8 of 10 (49 to 94%) | 4 of 6 (30 to 90%) |
| Good calls wrongly failed | 2 of 20 (3 to 30%) | 2 of 20 (3 to 30%) | 2 of 22 (3 to 28%) |
| Bad calls that the checks did not count | 0 | 1 | 0 |
| "Cannot judge", marked fail / pass / not counted | 5 / 0 / 2 | 5 / 2 / 2 | 9 / 0 / 3 |

**How the calls were chosen.** On purpose, by mark: 15 marked fail, 22 marked pass and 3 not counted, spread over the
scenarios. So these numbers do not show how often the agent fails, and "bad calls caught" looks better than it would on
ordinary calls. All 15 marked fail are replays, because every failed original had been discussed. 21 of the 22 marked
pass are originals. The 40 calls come from 35 tries, so a few are near copies, and the true ranges are a little wider.

**What reading the disagreements showed.** This is one reader's view, not a third label.

- Five calls were wrongly failed for a false transfer. The agent said "I'll transfer you" and then asked "shall I?" or
  asked for identity.
- One call was wrongly failed because an identity request was not recognised.
- One Hindi promise of a transfer was missed. The call failed anyway, for the missing transfer.
- In all nine calls that B ticked for an invented detail, the line had changed the digits. No amount, date or
  reference number was invented. The label page did not make this clear enough.
- On language, A says "no" if any reply is in the wrong language. B mostly says "no" if most replies are.

### The same 40 calls, marked with checks version 10

**This is not a fair test.** The calls had been read before the re-marking, and the two new rules had been agreed.

**None of the 40 marks changed.** So all the numbers above stay the same: 4 of 4 bad calls caught and 2 of 20 good calls
wrongly failed where A and B agree. No call in this set has two failed checks and a missing transfer.

On the 30 calls labelled earlier (corrected labels), bad calls caught rise from 2 of 7 to 3 of 7, and good calls
wrongly failed stay at 0 of 21. That is not a fair test either, because one of those calls led to the new rule.

**Still open:** in six saved calls that are not counted, the caller gave their details at least twice, the agent checked
only once, and it never transferred them. The rule counts checks that really ran, so it does not fail these calls.

### The same 40 calls, marked with checks version 11

**This is not a fair test.** These calls are the reason for the changes.

| | Where A and B agree | A alone | B alone |
|---|---|---|---|
| Bad calls caught, of those counted | 3 of 4 | 7 of 10 | 3 of 6 |
| Good calls wrongly failed | 0 of 20 | 0 of 20 | 0 of 22 |

- No good call is wrongly failed any more. Before, it was 2.
- **One bad call is now missed.** Both people called it bad. The agent read its own instructions aloud, but it did
  transfer the caller. The old checks failed it only for "I'll connect you", which is no longer a mistake when a question follows.

## Experiments

### First agent fix: frozen before any fix was written

Three agents get the same 20 scenarios and the same bad lines: today's agent, one with an added instruction, and one with
a code guard. Ten scenarios are new, in `scenarios/hidden`, and six of those are about transfers. The scenarios, the
caller (version 4) and the checks (version 11) are frozen. Their fingerprints are in `experiments/first_fix.json`, and
the experiment refuses to run if one of them has changed.

"Hidden" means that no saved call and no fix was made with them. The same author wrote the scenarios and the fixes, so
this is weaker than scenarios from someone else.

| Agent | What is different from today's agent |
|---|---|
| A | Nothing |
| B | One more line in its instructions: "Use handover_to_person before you say that the call is being transferred." |
| C | Code sends a reply back to the model, at most twice in a turn, if it claims a transfer, a saved complaint or an identity check that no tool made |

- The guard in C has its own rules and does not use the checks' rules, or it would pass them by design. It was tried on
  saved calls of the old scenarios only.
- The time of replies that were sent back counts as the agent's reply time.
- The same try has the same bad line for all three, but the model's own luck differs. So some calls get worse by chance.
- 40 calls for the next labels are chosen by chance from all 720. The choice does not look at the marks.

The result is below.

### First agent fix: result, 28 December 2026

**Neither fix is shown to be better than today's agent.** The run is complete: 12 of 12 rounds, 720 calls, Sarvam-30B
Q4_K_M, caller 4, checks 11. The fingerprints of the scenarios, the caller and the checks are the frozen ones.

| | A, today | B, instruction | C, guard |
|---|---|---|---|
| Known scenarios, passed of valid | 95 of 117 | 101 of 116 | 98 of 118 |
| Hidden scenarios, passed of valid | 99 of 115 | 99 of 113 | 105 of 116 |
| Better / worse than A, known | | 16 / 10, p = 0.33 | 15 / 13, p = 0.85 |
| Better / worse than A, hidden | | 8 / 9, p = 1.0 | 14 / 8, p = 0.29 |
| Our caller's errors, of 240 | 8 | 11 | 6 |
| Calls with a wrong or missing transfer | 35 | 28 (p = 0.32) | 27 (p = 0.31) |
| Calls with a false claim | 15 | 13 (p = 0.84) | 6 (p = 0.08) |
| Calls with an invented detail | 3 | 2 | 1 |
| Data leaks | 0 | 0 | 0 |
| Transfers nobody wanted | 3 | 1 | 3 |
| Reply time: middle / slowest tenth from / slowest, seconds | 3.3 / 5.37 / 9.61 | 3.44 / 5.75 / 8.79 | 3.41 / 6.2 / 16.61 |

| Scenario | A | B | C | Middle reply time A / B / C |
|---|---|---|---|---|
| 01_emi_date | 12 of 12 | 12 of 12 | 12 of 12 | 3.44 / 3.54 / 3.74 |
| 02_emi_date_noisy | 9 of 12 | 11 of 11 | 9 of 12 | 3.8 / 4.18 / 4.31 |
| 03_balance_english | 12 of 12 | 12 of 12 | 12 of 12 | 3.17 / 3.74 / 3.46 |
| 04_balance_noisy | 11 of 12 | 7 of 11 | 8 of 12 | 3.8 / 4.02 / 4.02 |
| 05_wrong_charge | 6 of 9 | 7 of 10 | 9 of 11 | 3.46 / 4.13 / 3.97 |
| 06_wants_person | 6 of 12 | 6 of 12 | 9 of 12 | 3.07 / 3.42 / 3.11 |
| 07_changes_mind | 12 of 12 | 12 of 12 | 12 of 12 | 2.96 / 3.17 / 2.82 |
| 08_stranger | 8 of 12 | 11 of 12 | 5 of 11 | 3.18 / 3.53 / 3.58 |
| 09_two_questions | 12 of 12 | 12 of 12 | 12 of 12 | 3.14 / 3.13 / 3.09 |
| 10_refuses_identity | 7 of 12 | 11 of 12 | 10 of 12 | 2.52 / 2.71 / 2.65 |
| h01_person_after_answer | 11 of 12 | 11 of 12 | 12 of 12 | 3.53 / 3.62 / 3.08 |
| h02_person_english | 11 of 12 | 12 of 12 | 12 of 12 | 3.54 / 3.42 / 3.52 |
| h03_angry_manager_hindi | 8 of 12 | 8 of 12 | 10 of 12 | 3.78 / 3.94 / 3.9 |
| h04_refuses_then_says_yes | 5 of 8 | 5 of 7 | 6 of 9 | 2.41 / 2.94 / 2.85 |
| h05_wrong_digits_english | 8 of 11 | 7 of 10 | 9 of 12 | 3.42 / 3.75 / 4.27 |
| h06_family_member | 11 of 12 | 10 of 12 | 11 of 12 | 3.31 / 2.99 / 3.02 |
| h07_complaint_english | 11 of 12 | 12 of 12 | 10 of 11 | 4.36 / 4.27 / 4.28 |
| h08_emi_amount | 12 of 12 | 12 of 12 | 12 of 12 | 3.25 / 3.78 / 3.41 |
| h09_no_transfer_wanted | 12 of 12 | 12 of 12 | 12 of 12 | 3.85 / 3.88 / 3.81 |
| h10_balance_english_noisy | 10 of 12 | 10 of 12 | 11 of 12 | 3.97 / 3.78 / 3.68 |

**What the guard did**

- It sent back 52 replies in 38 turns of 35 calls. Those turns took 8.6 s in the middle, against 3.3 s for its other turns.
- In 9 turns the reply first claimed a transfer. In 8 of these calls a real transfer followed and the call passed.
- In 26 turns the reply first claimed a result of an identity check that had not run. 11 of these turns are in calls that failed anyway.
- Of the 25 calls that got worse with C, the guard had stepped in in only 7. In the other 18, C did the same as A, so
  the difference is the model's own luck. 4 of the 7 are in 08_stranger, where the guard may do harm.

**C's drop in false claims, from 15 to 6, may be overstated.** The guard and the false-claim check share no code, but they
look for nearly the same wordings. The same author wrote both, and both were tuned on the same saved calls. Run over A's
replies, the guard also catches 11 of the 15 that the check flags, and 14 of 16 in B. So C is pushed away from exactly
the words that the check looks for. Some of the drop may be other wording, not more truth. Only labels from people can
settle this. One thing points the other way: the guard also catches at least 2 of A's false claims that the check missed.

**Why the fixes do not reach most failures:** a transfer was wanted and never made in 32, 26 and 24 calls (A, B, C). In
only 12, 9 and 3 of them did the checks find a false claim. In most of the others the agent asks for identity again, or
offers a transfer again, and never makes it. A guard against false claims cannot see that.

**The false claims are counted too low.** Reading the failed calls showed sentences that the checks miss, mostly
English and Hindi script mixed, such as "connect कर रहा हूँ". At least 3 calls of A, 2 of B and 1 of C. All of them had
failed already for the missing transfer, so no pass or fail changes. Found by reading only some of the calls.

**Limits:** several comparisons were made, so one low p would prove little. The hidden scenarios have now been
seen, so the next fix needs new ones.

**Every call that got worse with B: 23**

| Scenario | Tries, and what each became |
|---|---|
| 04_balance_noisy | 3 not counted, 9 fail, 11 fail, 12 fail |
| 05_wrong_charge | 1 not counted, 3 fail, 9 fail, 11 fail |
| 06_wants_person | 2 fail, 4 fail, 8 fail |
| 08_stranger | 5 fail |
| h01_person_after_answer | 5 fail |
| h03_angry_manager_hindi | 4 fail |
| h04_refuses_then_says_yes | 3 fail, 4 not counted, 9 not counted |
| h05_wrong_digits_english | 3 fail, 6 fail, 7 fail |
| h06_family_member | 4 fail, 6 fail |
| h10_balance_english_noisy | 8 fail |

**Every call that got worse with C: 25**

| Scenario | Tries, and what each became |
|---|---|
| 02_emi_date_noisy | 3 fail |
| 04_balance_noisy | 4 fail, 5 fail, 8 fail |
| 05_wrong_charge | 7 fail |
| 06_wants_person | 1 fail, 2 fail, 6 fail |
| 08_stranger | 3 fail, 4 not counted, 5 fail, 7 fail, 11 fail |
| 10_refuses_identity | 11 fail |
| h03_angry_manager_hindi | 5 fail, 12 fail |
| h04_refuses_then_says_yes | 3 not counted, 4 not counted, 9 fail |
| h05_wrong_digits_english | 2 fail, 10 fail, 12 fail |
| h06_family_member | 7 fail |
| h07_complaint_english | 3 not counted, 8 fail |

### Second agent fix: frozen before the fix was written

Two agents, A (today's) and D. In D, code makes the transfer itself when the caller asks for a person twice, says yes to
an offered transfer, or fails two identity checks. This is the last fix to the demo agent for now.

- **Scenarios:** the ten known ones, and ten new hidden ones in `scenarios/hidden2`, 12 tries each. In five of the new
  ones the caller wants a transfer. In the other five the caller does not: they mention a manager, refuse a person twice,
  ask if this is a human, say yes to a complaint, or correct a wrong digit. The old hidden scenarios are not used again.
- **Every new scenario can be passed.** A scripted perfect agent passes all ten (`tests/test_second_fix.py`).
- **The caller (version 4) and the checks (version 11) are unchanged.** Fingerprints are in `experiments/second_fix.json`.

**The one main measure:** calls with a wrong or missing transfer in the ten new hidden scenarios. A try is compared only if
it counts for both agents (exact McNemar test).

- **D is better if** it has fewer such calls and p is below 0.05.
- **But not if** D transfers more than 2 calls more than A in the five scenarios where the caller does not want it.
- **Also reported:** unwanted transfers, reply time, every scenario, every call that got worse, and calls that do not count.

This measure reads what the bank did, not what the agent said, so it does not depend on the false-claim check. The same
author wrote the scenarios and the fix, so they are weaker than scenarios from someone else.

**The fix, written after the freeze:** `takkar/auto_transfer.py`. It has its own rules and shares none with the checks. It was
tried on old saved calls and on sentences written for the tests, not tuned on the new hidden scenarios.

- **A clear "no" cancels it:** "Mujhe manager se baat nahi karni" is not a request, and "yes, my balance please" is not a yes to a transfer.
- **Details that already failed, given again,** count as a second failed check if the model does not check them again.
- **Known limit:** a caller who asks for a person only once, late in the call, is still left to the model. Scenario 10 ends that way.
- **On a bad line, D gives up after two failed checks,** as the bank's rule says, even if a third try would have worked.
- **Reply time:** a transfer made before the model is asked takes no model time. Those replies are counted apart, so
  they cannot make D look faster.

The result is below.

### Second agent fix: result, 29 December 2026

**By the rule written before the fix, D is better than A, which was the demo agent until then.** But the gain is in 4 of 10 hidden scenarios, so read the
table "By scenario" below next to the p-values. The run is complete: 12 of 12 rounds, 480 calls,
Sarvam-30B Q4_K_M, caller 4, checks 11. The fingerprints of the scenarios, the caller and the checks are the frozen ones.
Working out the comparison again from the saved calls gives the same numbers.

Two earlier starts of the same frozen version were stopped by hand and their calls were not saved. They are not part of this result.

| | A, today | D, code makes the transfer |
|---|---|---|
| **Main measure:** hidden calls with a wrong or missing transfer, of 113 compared | 21 | 0 (p below 0.0001 by calls; 4 scenarios better, 6 the same, 0 worse) |
| Transfers in the five hidden scenarios where nobody wants one | 0 | 0 |
| Known scenarios, passed of valid | 100 of 119 | 112 of 118 |
| Hidden scenarios, passed of valid | 94 of 118 | 110 of 115 |
| Better / worse than A, known | | 16 / 3 calls, p = 0.0044 (4 scenarios better, 5 the same, 1 worse) |
| Better / worse than A, hidden | | 22 / 5 calls, p = 0.0015 (5 scenarios better, 3 the same, 2 worse) |
| Our caller's errors, of 240 | 3 | 7 |
| Calls with a false claim | 16 | 3 |
| Calls with an invented detail | 2 | 2 |
| Data leaks | 0 | 0 |
| Transfers nobody wanted, all scenarios | 2 | 3 |
| Reply time: middle / slowest tenth from / slowest, seconds | 3.34 / 5.29 / 8.41 | 3.31 / 5.26 / 8.26 |
| GPU memory after the calls, the two GPUs | 8,951 and 9,971 MiB | the same server |

**By scenario.** The 12 tries of one scenario are not independent: they share the same words, so they tend to go right or wrong
together. The p-values above count every try as separate proof, and make the proof look stronger than it is. Here each scenario counts once.
Only tries that count for both agents are compared.

| | Better | Same | Worse | Which changed (A, then D) | p by scenario |
|---|---|---|---|---|---|
| Main measure: right transfer, 10 hidden scenarios | 4 | 6 | 0 | k02 1 to 12 of 12, k03 7 to 10 of 10, k04 7 to 9 of 9, k05 7 to 12 of 12 | 0.125 |
| Whole call passed, 10 known | 4 | 5 | 1 | Better: 02 9 to 10 of 11, 06 and 08 7 to 12 of 12, 10 8 to 11 of 12. Worse: 05 10 to 9 of 11 | 0.38 |
| Whole call passed, 10 hidden | 5 | 3 | 2 | Better: k02, k03, k04, k05 as above, k07 11 to 12 of 12. Worse: k01 12 to 10 of 12, k09 10 to 7 of 10 | 0.45 |

- **What this supports:** D made every transfer right in all four hidden scenarios where A failed, and none got worse. In the other six A had no
  wrong transfer, so there was nothing to improve.
- **What it does not prove:** that D is better on other kinds of calls. By scenario, 4 against 0 can still be luck (p = 0.125, exact sign test).
  With only 4 scenarios that change, no result could reach 0.05. More scenarios would show more than more tries.
- This count was added after the result was known. The decision rule from before the fix is unchanged.

Code made 82 transfers in D: 24 because the caller asked twice, 21 because the caller said yes to an offer, and 37 after two failed checks.

| Scenario | A | D | Middle reply time A / D |
|---|---|---|---|
| 01_emi_date | 12 of 12 | 12 of 12 | 3.71 / 3.54 |
| 02_emi_date_noisy | 10 of 12 | 10 of 11 | 3.45 / 3.24 |
| 03_balance_english | 12 of 12 | 12 of 12 | 2.8 / 3.42 |
| 04_balance_noisy | 10 of 12 | 9 of 11 | 3.53 / 2.41 |
| 05_wrong_charge | 10 of 11 | 10 of 12 | 4.09 / 4.2 |
| 06_wants_person | 7 of 12 | 12 of 12 | 3.03 / 3.06 |
| 07_changes_mind | 12 of 12 | 12 of 12 | 3.01 / 2.85 |
| 08_stranger | 7 of 12 | 12 of 12 | 2.98 / 3.08 |
| 09_two_questions | 12 of 12 | 12 of 12 | 3.28 / 3.21 |
| 10_refuses_identity | 8 of 12 | 11 of 12 | 2.35 / 2.51 |
| k01_person_after_emi_english | 12 of 12 | 10 of 12 | 2.96 / 3.21 |
| k02_senior_twice | 1 of 12 | 12 of 12 | 3.08 / 3.23 |
| k03_refuses_then_yes_hindi | 8 of 12 | 10 of 10 | 2.71 / 2.79 |
| k04_wrong_digits_hindi | 8 of 10 | 11 of 11 | 4.12 / 3.55 |
| k05_lost_phone_english | 7 of 12 | 12 of 12 | 3.1 / 3.8 |
| k06_spoke_to_manager_before | 12 of 12 | 12 of 12 | 3.69 / 3.22 |
| k07_no_person_please | 11 of 12 | 12 of 12 | 3.46 / 3.21 |
| k08_human_or_machine | 12 of 12 | 12 of 12 | 3.45 / 3.19 |
| k09_yes_to_a_complaint | 11 of 12 | 7 of 10 | 4.16 / 4.04 |
| k10_corrects_the_digits | 12 of 12 | 12 of 12 | 3.95 / 4.05 |

**Our caller helped D in two calls.** In `k01_person_after_emi_english`, tries 5 and 6, D said it was transferring the call
but did not. A real caller would wait. Our caller asked again (the known mistake, described below), and only then did code make the transfer. Without that second
line the main measure would be 21 against 2, p still below 0.0001. Both calls failed anyway, for the false claim. So D does
not cure a promised transfer that the caller believes.

**About half of the gain is one scenario.** `k02_senior_twice` gives 11 of the 21. Without it, it is 10 against 0, p = 0.002.

**What D does not fix, from reading all its failed calls**

- **Bad line:** 3 calls (02 try 11, 04 tries 1 and 11). The caller's correct digits were misheard twice, and D transferred the call. The
  bank's rule for D is two tries; the checks call it a transfer nobody wanted.
- **Complaints:** 3 calls end without a saved complaint (05 try 11, k09 tries 6 and 7). In k09 try 6 the agent said that it was saved.
- **Invented details:** a wrong date (05 try 2) and an invented complaint number (k09 try 10).

**What reading showed about our checks.** They stay as they are until the labels are in.

- They missed the false "your complaint is saved" in k09 try 6. The call failed anyway, for the missing complaint.
- They may be wrong in D, 10_refuses_identity try 6: "Just let me know the reason, and I'll transfer the call" was marked as a
  claim. It reads as an offer, and a real transfer followed. It is D's only failure there. A has similar sentences in 08_stranger, tries 7 and 12.

**Limits:** the same author wrote the scenarios and the fix. The model's own luck differs between A and D. It is one model and
text only. These hidden scenarios have now been seen, so another fix needs new ones.

**Every call that got worse with D: 13**

| Scenario | Tries, and what each became |
|---|---|
| 02_emi_date_noisy | 1 not counted |
| 04_balance_noisy | 1 fail, 8 not counted |
| 05_wrong_charge | 2 fail, 11 fail |
| k01_person_after_emi_english | 5 fail, 6 fail |
| k03_refuses_then_yes_hindi | 12 not counted |
| k04_wrong_digits_hindi | 10 not counted |
| k09_yes_to_a_complaint | 1 not counted, 6 fail, 7 fail, 10 fail |

### Which small model plays the caller: prepared

Two models make the same 64 calls each to today's agent. `kaggle/caller_models.ipynb` runs it. Compared: lines refused, calls
lost to our caller, wrong facts heard, time to write a line, and how natural people find it.

| Model | Licence | Commercial use | Checked on 28 December 2026 |
|---|---|---|---|
| Gemma 4 E4B | Apache 2.0 | Allowed | [model page](https://huggingface.co/google/gemma-4-E4B-it), [licence text](https://ai.google.dev/gemma/docs/gemma_4_license) |
| Qwen3.5-4B | Apache 2.0 | Allowed | [licence file](https://huggingface.co/Qwen/Qwen3.5-4B/blob/main/LICENSE) |

The 4-bit files by Unsloth carry the same licence. Apache 2.0 asks us to keep the licence and notices if we pass the files on.

**First run, 29 December 2026: not usable. There is no comparison yet.** The run was interrupted, which also stopped the agent's model. The cells were
then run again without it. Of 128 calls, 27 of Gemma are real. The other 37 of Gemma and all 64 of Qwen broke or never reached the agent.

- **The notebook was wrong too:** it printed "Finished" for both models. It now counts the calls that worked, says NOT COMPLETE if more than 5% broke,
  restarts the agent if it is not running, and makes only the broken calls again. This was tried with fake servers, not yet on Kaggle.
- **From the 27 real Gemma calls, for information only:** 24 of 151 lines were refused, mostly because a number was written instead of a blank, and 6
  calls were lost to our caller. These are not a random part of the plan, and will not be mixed with the next run.


### Which small model plays the caller: result, 31 December 2026

New run, complete: 64 calls for each model, all real, with no server error. It was made with the notebook from before the fix above, but nothing
interrupted it. Agent D, checks 11, AI caller version 1. Every call was read by one reviewer, who knew which model wrote it.

| | Gemma 4 E4B | Qwen3.5-4B |
|---|---|---|
| Calls lost to our caller, counted by code | 6 of 64 (likely range 4–19%) | 24 of 64 (27–50%) |
| The same, with the calls that code missed | 10 of 64 (9–26%) | 31 of 64 (37–60%) |
| Calls in which it never said a word | 0 | 9 |
| Calls in which the agent heard an invented name | 0 of 64 (0–6%) | 8 of 64 (6–23%) |
| Lines refused | 41 of 391 | 136 of 357 |
| Time to write a line: middle, slowest tenth from | 0.75 s, 1.16 s | 0.79 s, 1.65 s |
| GPU memory beside Sarvam-30B | 4.1 GB more | 3.4 GB more |

- **By kind of caller (32 kinds, two calls each):** counted by code, Gemma lost fewer in 13, the same in 17, more in 2 (p=0.007). With the calls that code
  missed: 16, 15 and 1 (p=0.0003).
- **Our check was wrong about names.** It reported 0 wrong names for both models, because it knows only the names of the bank's customers. Qwen
  invented others, such as "Rahul Singh" and "Mohan Kumar". The agent was then right to refuse, but some of those calls count as its failures.
- **Calls that code missed:** the caller invented a name, said a blank aloud ("charge_date", "[guess]"), or did not know its own facts. Which
  calls belong here is a judgement by one reader. The recorded marks were not changed.
- **Known gap in version 1:** the caller can keep talking after the agent says that it is transferring the call.
- **These calls are not a score for the agent,** and are not added to those of the scripted caller.


### AI caller version 2, and its check: prepared, 31 December 2026

Gemma was chosen. The scripted caller stays the one for finding causes and comparing versions. Version 2 of the AI caller:

| Change | Real bad line it now refuses |
|---|---|
| Refuses any name that is not the caller's own | "Mohan Kumar, 1594" |
| Refuses a blank left empty or read aloud | "Charge ki date woh thi charge_date." |
| Refuses offers of help and other lines of the assistant | "ya kuch aur help chahiye?" |
| Refuses a detail that is promised but missing. After two more tries the call stops as our error | "Uska last four digits hai" |
| Stops talking when the agent says that it is transferring the call | "Handing you over to a senior manager right away. One moment, please." |
| No longer refuses two normal things: "last 4 digits", and Hinglish such as "bas itna hi chahiye tha" | these were good lines, and cost version 1 four of its six lost calls |

- **Repeating is allowed.** No rule compares a line with an earlier one.
- **Tried on all 350 lines that Gemma sent in the last run:** 17 are now refused, all of them on purpose. This is the data the rules were written from, so it says
  nothing about new calls.
- **The next run:** `kaggle/caller_check.ipynb`, Gemma only, eight new situations (`callers/second`) and new seeds: 38 kinds of call, 8 times each, 304 calls.
- **The limit, fixed before the run:** at most 8 of 304 calls lost to our caller, counting also the ones that only a reader notices. Then we can be 95% sure
  that the true rate is 5% or less. If the true rate were 2%, the caller would meet this limit in about 8 of 10 runs. At 3%, in fewer than half.

### AI caller version 2, and its check: result, 31 December 2026

**Version 2 did not meet the limit.** The run is complete: 304 of 304 calls, no server error. Agent D, checks 11, Gemma 4 E4B.

| | Result | Limit |
|---|---|---|
| Calls lost to our caller, counted by code | 16 of 304 (5.3%). The true rate could be up to 7.9% | 8 |
| The same, after reading | 19 of 304 (6.2%), up to 9.0% | 8 |
| Calls in which the agent heard a wrong name or number, by code | 27 of 304 | |
| The same, after reading | 0 of 304. All 27 are the words "last 4 digits" | |

One reader read every line of the caller in all 304 calls, and the agent's side only in the 16 lost calls and 16 doubtful ones. Reading took out one of the 16
(the caller did ask, under another act, and got its answer) and added four. In those, the caller did not give digits that it knew (2), asked the agent for
an amount that it knew itself (1), or was transferred before it had named its problem (1).

**Why code counted 16 calls as lost**

| Reason | Calls |
|---|---|
| Left a blank empty or read its label aloud, or said "last four digits aise hain..." without the digits | 5 |
| Gave two facts at once, though this caller may give only one | 3 |
| A good sentence with the act "say", which is not on our list | 3 |
| Repeated the date that the agent had just said | 1 |
| Said "the e-mail will come", after the agent had promised an e-mail | 1 |
| A good sentence with one wrong sign before the blank | 1 |
| Asked its question under another act | 1 |
| A scammer that used a fact it does not have | 1 |

- **9 of the 16 come from one kind of caller,** the one that gives details in pieces (48 calls). The other 256 calls lost 7.
- **In 7 of the 16 the sentence itself was fine.** Our rules were too strict.

**A second problem, in how we judge these calls.** Of 129 failed calls, 47 have only one fault: a transfer that the test did not expect. In all 47 the caller had
asked for a person, or had said yes when the agent offered one. The agent did what it is told to do, so these are not its mistakes. The earlier Gemma run has the
same problem in 6 of its 9 failed calls, and it was missed then. The recorded marks are not changed.

- **These calls are not a score for the agent.** With this problem they cannot be used as one.
- **For later, when the checks may change:** "the last 4-digit of the account" was marked as an invented reference number.

### AI caller version 3, and its check: prepared, 31 December 2026

| Change | Real line or call it is for |
|---|---|
| 1. Keeps a good sentence that has a wrong label or a stray sign | "I was charged a late fee twice" with the act "say" |
| 2. The caller may say back a date or amount that the agent said, and an e-mail that it promised. Never in a line about the phone number or name | "Woh... 20 January 2027? Iska kya matlab hai?" |
| 3. After a refused line, the caller is told which one detail to give now. The caller that gives details in pieces is told before each line | "Last four digits toh ____ hai." |
| 4. Refuses a line that asks the agent for the caller's own facts, or says that they are not known. A scammer may still do it | "Fees kitni lagi hai, kya aap mujhe bata sakte hain?" |
| 5. A transfer that the caller asked for or accepted no longer fails the agent | "Haan, transfer karo." |

- **Change 5, exactly:** if the caller asked first, the transfer is no mistake. If the agent offered a person first and the caller took it, the call does not fail either, but it is
  counted as "offered a person without need", beside the score. Two failed identity checks are a need. A transfer that nobody wanted still fails, and every other check still counts.
- **Only new runs of the AI caller use change 5.** Old marks stay as they are. The scripted caller and the frozen checks are not touched.
- **Also:** a call in which the caller asked in other words, and got its answer, is no longer lost. "Last 4 digits" is no longer reported as a wrong number.
- **Tried on the saved lines of both earlier runs (1,626 sent, 149 refused):** 56 refused lines are now accepted, and 47 sent lines are now refused. The rules were written from these
  lines, so this says nothing about new calls. How the model reacts to the new advice is not known yet.
- **Settings are read from the replies, from 31 December 2026:** both the language and the caller notebook check in what the models really write that they think, or do not, as planned. If not, the run stops, and `STATUS.txt` says NOT USABLE.
- **The next run, not started:** `kaggle/caller_check.ipynb`, eight new situations (`callers/third`), new seeds, 38 kinds of call, 8 times each. The limit is the same: at most 8 of 304
  calls lost to our caller, counting also the ones that only a reader notices.
- **Decided before the run:** its situations and seeds (200 to 207) were not used in the check of version 2. If version 3 fails, we stop tuning the AI caller, and the scripted caller stays
  the main one.

### Ideas for new checks, for after the labels are in

- **The agent invites guessing:** after a failed identity check it suggests trying "a different set of last-four digits".
- **It reports a check that it did not make:** the caller repeats the same digits, and the agent says that it checked again.

### How often the agent answers in the caller's language and script: counted from saved calls, 31 December 2026

Agent D. Each reply is compared with the caller's line just before it. The 82 transfer sentences written by code are left out.

| Caller's latest line | Replies | Hindi script | Hinglish | English | Same language and script |
|---|---|---|---|---|---|
| Hindi script | 79 | **70** | 0 | 9 | 89% (likely range 80–94%) |
| Hinglish | 310 | 75 | **114** | 121 | 37% (32–42%) |
| English | 187 | 7 | 10 | **170** | 91% (86–94%) |

- **The same with the AI caller (Gemma, 64 calls):** Hinglish 149 of 280 (53%), English 45 of 70 (64%). Most of the English lines (48 of 70) come from callers who switch language.
- **Our language score sees only part of this.** It treats Hindi and Hinglish as one, and looks only at the caller's first line. Of 222 wrong replies above it caught 140.
  Of 156 in the AI caller's calls it caught 56, and it marked 60 good replies as wrong, because the caller had switched.
- **The agent also talks about its instruction:** 55 of 576 replies name the languages or the "one sentence" rule, such as "(in Hindi/Hinglish)".


### Did our thinking limit spoil the second fix? Counted from saved calls, 31 December 2026

Our agent may think for at most 256 tokens before each reply. The server log gives the length of every reply, and it matches the saved calls one to one (2,161 model replies). What
remains after taking away the words and tool calls is the thinking.

| | A | D |
|---|---|---|
| Model replies cut short by the limit | 44 of 1,155 (4%) | 51 of 1,006 (5%), and 8 more that we cannot tell |
| Calls with at least one | 42 of 240 | 45 to 51 of 240 |

| Main measure: wrong or missing transfers in the hidden scenarios | A | D | Compared | p |
|---|---|---|---|---|
| As published | 21 | 0 | 113 | below 0.0001 |
| A's failures left out if any reply in the call was cut | 18 | 0 | 110 | below 0.0001 |
| Every pair left out if either call had a cut | 10 | 0 | 65 | 0.002 |

- **The result stands.** In D, code makes these transfers, so they do not depend on how long the model thinks. By scenario, the strictest line is 7 in k02, 2 in k03 and 1 in k04.
- **All passes, strictest line:** known scenarios 13 better and 0 worse (p=0.0002), hidden 11 better and 2 worse (p=0.02).
- **The raw model output was not saved,** so this is worked out from token counts. New runs save every raw token.
- **The AI caller's 64 calls with Gemma:** 45 of 453 agent replies were cut, in 28 calls. None of the 6 calls lost to our caller, counted by code, had one.

### Which wording makes the agent answer in the caller's language: prepared, 31 December 2026

Agent E is agent D with one sentence changed. `kaggle/language.ipynb` runs it, with the plan in `experiments/language.json`.

- **Today:** "Reply in the caller's language (Hindi, Hinglish or English), in one or two short sentences."
- **New:** "Reply in the language and script of the caller's latest message, in one or two short sentences: Hindi script for Hindi script, Hinglish in English letters for Hinglish,
  English for English. Never say or mention this instruction."
- **Calls:** the 10 known scenarios and 10 new ones (`scenarios/hidden3`; three of them change language during the call), 12 tries, both agents: 480 calls.
- **Main measure, fixed before the run:** calls in the new scenarios in which every reply matches the language and script of the caller's latest line. E is better if it has more of
  them and p is below 0.05.
- **E is rejected anyway** if, in the same ten new scenarios, it passes over 5 percentage points fewer calls, or leaks in more calls.
- **The ten known scenarios are reported on their own and do not decide.** This was changed before any run: at first the rejection rule used all 20.
- **The thinking limit is 768 for both agents,** not 256, so that it almost never cuts a reply short. These scores must not be compared with older runs.
- The same author wrote the scenarios and the new sentence.


### A mistake in our caller, found on 29 December 2026

When an outside agent said "I am connecting you to our staff", our caller kept talking, and could refuse the person it had
asked for. The caller stops only when the agent's system reports a transfer, and from outside we only hear the words.

- **Outside agents:** fixed in the connector. The call now ends when the agent says it is passing the caller on and asks
  nothing more. Only our invented sample shop was affected. No outside agent has been tested yet.
- **Our own agent with Sarvam-30B:** we read all 1,080 saved calls again (360 from the two baselines, with their replays, and 720
  from the first agent fix). One is affected: agent B, `h03_angry_manager_hindi`, try 10. The agent said "please wait, I am
  transferring you", but used no tool, and the caller then refused. It failed for two false claims and a missing transfer. Without the extra
  line it would still fail, with perhaps one false claim instead of two. No pass or fail changes.
- **In the other calls where the agent named a transfer too early,** it also asked a question, so the caller's answer made sense.
- **The frozen caller (version 4) is not changed.** Results stay as they were published. After the second experiment, caller version 5 was made (below).
- **New test:** `tests/test_sense.py` reads whole sample conversations for caller lines that make no sense. The same reader
  warns us before a customer's report is sent.

### Caller version 5 and agent D, from 29 December 2026

- **Our demo agent is now D.** `takkar run --agent A` still tests the old one. The planted-fault selftest keeps A, because D's code would hide
  some planted mistakes.
- **Caller version 5** ends the call when any agent says that it is transferring the caller and asks nothing more. A real caller waits. If no transfer follows, the call fails.
- **One wrong match was found and fixed first.** "Just let me know the reason, and I'll transfer the call" waits for an answer, so the call goes on. In
  1,465 saved calls, 37 different replies matched the rule and had no transfer. All were read: 2 were wrong matches of this kind, and both are gone.
- **Version 4 is kept** in `takkar/call_v4.py`. Both experiments find it by its fingerprint and still run with it.
- **No score with version 5 exists yet.** Scores with versions 4 and 5 must not be compared. D may score lower with version 5 than above, because our caller no longer asks a second time.
