# Adapters

An adapter runs somebody's open-source agent on our own computer, in text, so that Takkar can test it.
Their file is loaded as it is. The adapter keeps the greeting, instructions, tools and message handling, and leaves out speech.

`livekit_text.py` is for agents built with LiveKit Agents 1.9. It needs a Python that has the agent's own packages.

- It answers on this computer only, and refuses every connection to another computer.
- It removes API keys from its own environment, so no paid service can be used.
- The config file (JSON) says which file and class to load, what the agent is told before the call, the fixed date, and which tool saves something.

| Field | Meaning |
|---|---|
| `file`, `class` | their file, seen from the config file, and the agent class in it |
| `sha256` | the code of the exact file we recorded. The adapter stops if the file is different |
| `given` | what the class receives, as a list |
| `facts` | the same facts in plain text, so that repeating them does not count as made up |
| `today` | the date that the agent sees |
| `model_client` | the package of the model client that their file uses |
| `saved` | `tool`: the tool that saves, `value`: the argument to keep, `ok`: how its answer starts when it worked |
| `tries`, `about`, `confirmed` | read by `takkar watched`: tries for each test, what the report says about the setup, and who approved the tests |

Then start the calls: `python -m takkar watched FOLDER --out results/NAME`. FOLDER holds `config.json` and `scenarios/`.
