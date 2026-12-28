# Takkar

A crash-test lab for Indian voice agents. Takkar means "collision" in Hindi.

Scripted callers phone a loan-support agent on good and bad lines. Every call is marked pass or
fail by code. Each failed call is then replayed with one stage repaired at a time, to find
**which stage broke**: hearing, tools or data, reasoning, or an unstable agent.

## Status

- **Working:** text-mode calls, demo bank, permission gate, 10 scenarios, scoring, fault finder.
- **Not built yet:** real audio, AI callers, AI judge, dashboard.
- The default agent is a **stub with fixed rules**. It tests the lab, not a real model.
- The Sarvam-30B notebook has not been scored yet.
- All customers, loans and numbers are invented.

## Run it

Needs Python 3.10 or later. There is nothing else to install.

```bash
python -m takkar run                    # 10 calls with the stub agent
python -m takkar run --seeds 5          # five different bad lines per scenario
python -m takkar selftest               # break the agent on purpose, check the diagnosis
python -m takkar compare before.json after.json
```

To test a real model, start any server with an OpenAI-style chat endpoint, such as llama.cpp:

```bash
python -m takkar run --base-url http://localhost:8080/v1 --out results/model.json
```

Add `--replays 0` to skip the diagnosis, which is slow on a real model.

To test Sarvam-30B on Kaggle's free GPUs, run `kaggle/sarvam30b_text.ipynb` there with
**GPU T4 x2** and **Internet** turned on.

Tests: `pip install pytest`, then `python -m pytest`.

## How the fault finder works

1. Replay the failed call five times, unchanged. Mostly passes: **flaky**.
2. Give the agent the caller's exact words. Now passes: **hearing**.
3. Also give it answers from a known-good bank. Now passes: **tools or data**.
4. Still failing with perfect inputs: **reasoning**, or **flaky** if it passes now and then.

A repair needs at least four passes out of five to count.

## Design choices

- **The permission gate is code, not a prompt.** Loan tools take no customer ID. They read only
  the customer verified on this call.
- **Success is checked in the database.** Saying "ticket created" is not enough.
- **A server error is not a failed call.** It is marked `error` and left out of the score.
- **Results are saved after every call,** so a crash does not lose the finished ones.
- **Privacy follows the caller.** Each reply is checked against who was verified when it was spoken.
- **Every bad line has a seed,** so a failure can be repeated exactly.
- **Versions are compared call by call,** with an exact McNemar test.

## Known limits

- The bad line only confuses digits. Real speech errors are more varied.
- The caller follows a script and decides what to say by matching keywords.
- The leak check reads digits and English dates. It misses numbers spoken as words.
- A call can have two faults. The finder reports the first repair that works.

## Layout

```text
takkar/bank.py     demo bank, five tools, permission gate
takkar/call.py     one call: caller, noisy line, agent loop
takkar/llm.py      chat-server client and stub agent
takkar/checks.py   pass or fail
takkar/faults.py   fault finder
takkar/compare.py  version A against version B
kaggle/            notebook for Sarvam-30B
scenarios/         the test calls
tests/             automatic tests
```
