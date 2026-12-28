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
| 3 | (still 2) | Also dates without a year in the leak check |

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

## New runs

None yet. The next run uses caller 2 and checks 3, and will be the baseline for later changes.
