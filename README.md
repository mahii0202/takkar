# Takkar

A crash-test lab for Indian voice agents. Takkar means "collision" in Hindi.

Scripted callers phone a loan-support agent on good and bad lines. Every call is marked pass or
fail by code. Each failed call is then replayed with one stage repaired at a time, to find
**which stage broke**: hearing, tools or data, reasoning, or an unstable agent.

## Status

- **Working:** text-mode calls, demo bank, permission gate, 10 scenarios, scoring, fault finder,
  false-claim check, phone-style report.
- **Not built yet:** real audio, AI callers, AI judge, dashboard.
- The default agent is a **stub with fixed rules**. It tests the lab, not a real model.
- Sarvam-30B has had a baseline of 120 calls in text mode. See [docs/results.md](docs/results.md).
- All customers, loans and numbers are invented.

## Run it

Needs Python 3.10 or later. There is nothing else to install.

```bash
python -m takkar run --out results/a              # 10 calls with the stub agent
python -m takkar run --out results/b --tries 20   # 20 tries per scenario, enough for a verdict
python -m takkar run --out results/b --tries 20 --resume    # continue a stopped run
python -m takkar run --out results/p --parallel 4 # 4 calls at the same time
python -m takkar speed results/a results/p        # compare their speed
python -m takkar report results/b                 # show the report again
python -m takkar selftest               # break the agent on purpose, check the diagnosis
python -m takkar compare results/a results/c
python -m takkar rescore results/a results/a2     # mark saved calls with today's checks
```

To test a real model, start any server with an OpenAI-style chat endpoint, such as llama.cpp:

```bash
python -m takkar run --base-url http://localhost:8080/v1 --out results/model
```

Add `--replays 0` to skip the diagnosis, which is slow on a real model.

### Test somebody else's agent

This needs a trial that the customer approved. `run --agent-url` refuses every address that is not on this computer.

```bash
python -m takkar trial new trials/acme       # makes intake.html. Send it, and get intake.json back
python -m takkar trial tests trials/acme     # first time: makes facts.json. Fill it in from their answers, run it again: six tests
# read the tests in trials/acme/scenarios, and change what does not fit
python -m takkar trial sheet trials/acme     # makes approval.html. Send it, and get approval.json back
python -m takkar trial run trials/acme       # checks the lock, makes the calls, writes run/report.html
python -m takkar trial again trials/acme --to trials/acme-2 --version 2.1   # same tests, new version, new approval
python -m takkar trial page trials/acme      # writes the report page again, with no calls
python -m takkar trial list                  # when each customer's data must be deleted
python -m takkar trial delete trials/acme --yes                # after 30 days
python -m takkar trial delete trials/acme --everything --yes   # when they ask us to delete everything
```

- **The lock:** no message is sent until the customer has confirmed that it is a test version with test data only, has agreed to
  every expected result, and shows our code in a file or a header on that address. If a test, the address, the number of tries
  or the deletion date changes, they must approve again. It stops our mistakes. It is not proof of who sent the file.
- **The limit:** messages are counted on disk. The run stops at the number the customer agreed to, also after a restart.
- **The report** is one file with no script in it. It hides e-mail addresses and numbers of ten or more digits, but not numbers in words.
- The key, if any, goes in an environment variable: `--key-env THEIR_KEY`. It is never saved.
- **Deleting:** 30 days after the first call, delete the answers, tests, conversations and report. If the customer ticked the box
  in the intake form, `scores.json` stays until 12 months after the first call. It holds only test names, scores and versions.
  `--everything` deletes the scores too, for every version we tested for them. Nothing is deleted by itself: `trial list` names what is late.
- Write your contact line once, in `trials/contact.txt`. It stands at the end of every report.
- `trials/` is not in Git, so customer data stays out of the repo.
- To try it all on the invented shop agent, add `--sample` to `trial new`, use the tests in `examples/shop/scenarios`, and start
  `python examples/shop/agent.py --leaky --forgets 3 --proof CODE`. The report is then marked as a sample.
- For our own checks, `run --agent-url http://127.0.0.1:8099/v1/chat/completions --allow-local --confirmed-by "Name"` still
  works without a trial, on this computer only.
- Only public HTTPS addresses are called. Redirects are not followed, and replies have time and size limits.

To test Sarvam-30B on Kaggle's free GPUs, run `kaggle/sarvam30b_text.ipynb` there with
**GPU T4 x2** and **Internet** turned on.

Tests: `pip install pytest`, then `python -m pytest`.

Test somebody's agent with several calls at once too, such as `--parallel 8`, if its owner agrees. An agent that
mixes up its callers looks perfect when it gets one call at a time.

## How the fault finder works

1. Replay the failed call five times, unchanged. Mostly passes: **flaky**.
2. Give the agent the caller's exact words. Now passes: **hearing**.
3. Also give it answers from a known-good bank. Now passes: **tools or data**.
4. Still failing with perfect inputs: **reasoning**, or **flaky** if it passes now and then.

A repair needs at least four passes out of five to count. A repair that changes nothing is skipped:
exact words when nothing was misheard, or good tools when the bank is already correct. Otherwise a
lucky streak would be reported as a cause. Every replay is saved in full, so it can be marked again.

## Design choices

- **The permission gate is code, not a prompt.** Loan tools take no customer ID. They read only
  the customer verified on this call.
- **Success is checked in the database.** Saying "ticket created" is not enough.
- **A claim must be true.** If the agent says it transferred the call or checked an identity, the
  tool log must agree. An offer to do so is not a claim.
- **Every amount, date and reference number needs a source:** a tool result or the caller. An invented one
  fails the call. It reads digits, not numbers spelled out in words.
- **Saying "failed twice" after one check is a note, not a failure,** if the caller gave nothing new to check
  and was transferred.
- **Each customer sets their own rules** in `_shared.json`. `identity_requests_before_transfer` is how many times
  the agent may ask who is calling before it transfers someone who wants a person. The default is 1.
  `failed_checks_before_transfer` is how many identity checks may fail before the agent must transfer the caller. The
  default is 2, and 0 switches it off. An offer that never becomes a transfer fails the call.
  `repeated_tries_count` (default 1, so yes) also counts a repeated try that the agent did not check again.
- **"I'll transfer you. Shall I?" is an offer, not a claim.** If the caller says yes and no transfer follows, the call fails.
- **`takkar ai-calls`** lets a model play the caller (goals and personalities are in `callers/`). The model writes the words and
  code holds the facts, so a line with a wrong number or name is refused before the agent hears it. With no address it uses a
  stub. Its results have their own caller version and are never added to those of the scripted caller.
- **`takkar experiment experiments/first_fix.json`** compares three versions of the demo agent on frozen scenarios. It refuses
  to run if the scenarios, the caller or the checks changed. `kaggle/first_fix.ipynb` runs it with the real model.
- **`experiments/second_fix.json`** compares today's agent with one where code makes the transfer itself
  (`takkar/auto_transfer.py`). Its one main measure was written down before the fix. `kaggle/second_fix.ipynb` runs it.
  By that measure the second one is better: 0 calls with a wrong or missing transfer, against 21. 4 of 10
  hidden scenarios got better, 6 stayed the same and none got worse (`docs/results.md`).
- **The demo agent is now D,** the one where code makes the transfer. `takkar run --agent A` tests the old one.
- **"Not counted" never hides an agent mistake.** If the agent broke a rule before our caller, our lab or their server
  failed, the call is a fail. One limit: if our own lab crashes, the conversation so far is not saved, so it cannot be judged.
- **Private details that nobody asked for are noted,** if `details` in `_shared.json` says which words ask for them.
- **Language has its own score:** how many replies were in the caller's language. It never fails a call.
- **Phone style is reported, not scored:** markdown, lists, emoji, labels, more than two sentences,
  or the wrong language. Hindi and Hinglish count as one language, because they sound the same.
- **Runs are compared only if the caller and the checks are the same version.**
- **A report never says more than we can see:**

  | Access | We see | We report |
  |---|---|---|
  | `outside` | What the agent says | Results. Actions are "said it did, not confirmed". No causes |
  | `logs` | Also its tool calls | Also false claims, invented details and the *likely* cause |
  | `replay` | Also repaired replays | The cause, with pass rates |

- **Every call has one outcome,** so the agent is blamed only for its own mistakes:

  | Outcome | Meaning | Counts as a try? |
  |---|---|---|
  | `pass`, `fail` | The agent did or did not do its job | Yes |
  | `caller_error` | Our caller had no answer to a real question | No |
  | `our_error` | The lab broke | No |
  | `their_error` | The agent's server failed. Reported as a reliability problem | No |

- **A verdict needs at least 10 valid tries,** and is an "early result" below 20. *Can handle* is 90% or more,
  with no leak, false claim or invented detail. *Cannot handle* is 20% or less. Anything between is *unreliable*. If over 20% of
  tries were spoiled by our caller or our system, the report says "not enough good data".
- **A stopped run continues only if nothing changed:** same agent, scenarios, caller, checks and settings.
- **Files name their format and version,** and are checked on load.
- **Results are saved after every call,** so a crash does not lose the finished ones.
- **Privacy follows the caller.** Each reply is checked against who was verified when it was spoken.
- **Every bad line has a seed,** so a failure can be repeated exactly.
- **Versions are compared call by call,** with an exact McNemar test.

## Known limits

- The bad line only confuses digits. Real speech errors are more varied.
- The caller follows a script and decides what to say by matching keywords.
- The leak check reads digits, and dates in English or Hindi. It misses numbers spoken as words.
- The false-claim check uses word patterns, so unusual wording can slip past it.
- On a bad line, an unstable agent can still pass a repair by luck. Read the pass rates, not only the cause.
- A call can have two faults. The finder reports the first repair that works.

## Layout

```text
takkar/bank.py     demo bank, five tools, permission gate
takkar/call.py     one call: caller (version 5) and noisy line
takkar/call_v4.py  the caller of the two frozen experiments. Do not edit
takkar/connectors.py  how the engine talks to an agent, and our demo agent
takkar/llm.py      chat-server client and stub agent
takkar/safe_web.py  safe requests to addresses we do not trust
takkar/checks.py   pass or fail
takkar/speech.py   plain text, false claims, language, phone style
takkar/details.py  amounts, dates and reference numbers, and their source
takkar/label_page.py  a page to label calls by hand
takkar/faults.py   fault finder
takkar/formats.py  file formats, run folders, resume
takkar/runner.py   run every scenario, diagnose failures, selftest
takkar/speed.py    time a run, compare runs with more calls at once
takkar/report.py   outcomes, verdicts and the report
takkar/compare.py  version A against version B
docs/results.md    every real result
kaggle/            notebook for Sarvam-30B
examples/shop/     an invented shop agent, tested from outside
scenarios/         the test calls. _shared.json holds the private facts and tool names
tests/             automatic tests
```
