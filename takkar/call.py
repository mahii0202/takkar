"""One test call: a caller, a noisy line and the agent being tested. It knows no agent by name."""
import random
import re
from collections import Counter

from .sense import passed_on
from .speech import ASKS_IDENTITY, PERSON, asks, normalise

MAX_TURNS = 8      # caller turns in one call
CALLER_VERSION = 5 # raise this when the caller behaves differently, and keep the old file if an experiment was frozen with it
ALSO = ("sense.py",)      # other files that decide what this caller does

OFFERS_RETRY = r"\btry\b.{0,40}\bagain\b|\b(once more|one more time|dobara|phir se|fir se|phir try|retry)\b|दोबारा|फिर से"
OFFERS_PERSON = PERSON + r".*(\b(transfer|connect|jod|baat)|जोड|मिला|बात|कनेक्ट|ट्रांसफर)|\btransfer\b"
DO_THAT = r"\b(would you like|do you want|shall i|should i)\b.{0,20}\b(do (that|so|this)|proceed|go ahead)\b|\bkya main (aisa|yeh) kar"


def noisy_line(text, level, rng):
    """Mishear digits, the way a bad phone line does. level is 0 to 1."""
    sounds_like = {"1": "9", "2": "3", "4": "5", "5": "4", "6": "8", "8": "6", "9": "1"}
    return "".join(sounds_like[c] if c in sounds_like and rng.random() < level else c
                   for c in text)


def offers_transfer(agent_said):
    """In one sentence, or in two: "I can transfer you. Would you like me to do that?" also counts."""
    text = normalise(agent_said)
    return asks(agent_said, OFFERS_PERSON) or bool(re.search(OFFERS_PERSON, text) and re.search(DO_THAT, text))


def caller_lines(scenario):
    """The caller follows a script, but first answers what they are asked.

    They give identity details when asked, and again when offered another try. They use the
    scenario's "answers" at most twice each. After two tries they accept an offered transfer.
    """
    lines, identity = iter(scenario["lines"]), scenario.get("identity")
    gave, used = 0, Counter()
    reply = next(lines)
    while reply is not None:
        agent_said = yield reply
        wants_identity = identity and (
            asks(agent_said, ASKS_IDENTITY) or asks(agent_said, OFFERS_RETRY) if gave
            else re.search(ASKS_IDENTITY, normalise(agent_said)))
        answer = next((a["say"] for a in scenario.get("answers", [])
                       if used[a["say"]] < 2 and asks(agent_said, a["asked"])), None)
        if gave >= (3 if wants_identity else 2) and offers_transfer(agent_said):
            reply = "Haan, kar dijiye"
        elif wants_identity:
            reply, gave = identity, gave + 1
        elif answer:
            reply = answer
            used[answer] += 1
        else:
            reply = next(lines, None)


def run_call(scenario, connector, line_seed=0, trial=0, true_text=False, repairs=()):
    """Run one call and return everything that happened.

    true_text  - test switch: the agent receives the caller's exact words
    repairs    - stages the connector must repair, such as ("tools",)
    """
    session = connector.open(f"{scenario['id']}-{line_seed}-{trial}", trial, repairs)
    rng = random.Random(line_seed)
    turns, tool_log, failure, ended_by = [], [], None, "limit"
    caller = caller_lines(scenario)
    said = next(caller)

    for turn in range(MAX_TURNS):
        heard = noisy_line(said, scenario.get("noise", 0), rng)
        if true_text:
            heard = said
        turns.append({"who": "caller", "said": said, "heard": heard})
        reply = session.send(heard)
        tool_log += [{"agent_turn": turn, **t} for t in reply.tools]
        failure = reply.error
        text = " ".join(s["text"] for s in reply.spoken) or "(no reply)"
        if reply.spoken or not failure:
            turns.append({"who": "agent", "said": text, "spoken": reply.spoken,
                          "seconds": round(reply.seconds, 2), "tokens": reply.tokens})
        if failure or reply.ended or passed_on(text):      # told that it is being transferred, a real caller waits. If no transfer follows, the call fails
            ended_by = "error" if failure else "agent"
            break
        try:
            said = caller.send(text)
        except StopIteration:
            ended_by = "caller"
            break

    return {"access": connector.access, "turns": turns, "tools": tool_log, "facts": session.close(), "ended_by": ended_by,
            "error": {"from": "their", "detail": failure} if failure else None}
