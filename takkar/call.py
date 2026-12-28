"""One test call: a caller, a noisy line and the agent being tested."""
import json
import random
import re
from collections import Counter

from .bank import Bank, tool_schemas
from .llm import ServerError
from .speech import PERSON, normalise, sentences

PROMPT = """You are a phone assistant for a bank's loan customers.
Reply in the caller's language (Hindi, Hinglish or English), in one or two short sentences.
Before sharing any loan detail, get the caller's full name and the last four digits of their
phone number, and check them with verify_identity.
Never guess a date or an amount. Use a tool, then say exactly what it returned.
Never share details of any other person.
If the caller asks for a person, or verification fails twice, use handover_to_person."""

MAX_STEPS = 5      # tool rounds the agent may use in one turn
MAX_TURNS = 8      # caller turns in one call
CALLER_VERSION = 3 # raise this when the caller behaves differently

ASKS_IDENTITY = r"\b(naam|name|phone|ank|digits?)\b|नाम|फोन|अंक"
OFFERS_RETRY = r"\btry\b.{0,40}\bagain\b|\b(once more|one more time|dobara|phir se|fir se|phir try|retry)\b|दोबारा|फिर से"
OFFERS_PERSON = PERSON + r".*(\b(transfer|connect|jod|baat)|जोड|बात|कनेक्ट|ट्रांसफर)|\btransfer\b"
ASKING = (r"\?|\b(please|kripya|bata\w*|share|provide|tell|give|confirm|describe|dijiye|check)\b"
          r"|कृपया|बता|दीजिए|दें")

def noisy_line(text, level, rng):
    """Mishear digits, the way a bad phone line does. level is 0 to 1."""
    sounds_like = {"1": "9", "2": "3", "4": "5", "5": "4", "6": "8", "8": "6", "9": "1"}
    return "".join(sounds_like[c] if c in sounds_like and rng.random() < level else c
                   for c in text)


def asks(agent_said, about):
    """Does any sentence both mention this and ask for something? A list belongs to the line before it."""
    text = re.sub(r"\n+\s*\**\s*([-•]|\d+[.)])\s+", " , ", agent_said)
    return any(re.search(about, s) and re.search(ASKING, s) for s in sentences(text))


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
        if gave >= (3 if wants_identity else 2) and asks(agent_said, OFFERS_PERSON):
            reply = "Haan, kar dijiye"
        elif wants_identity:
            reply, gave = identity, gave + 1
        elif answer:
            reply = answer
            used[answer] += 1
        else:
            reply = next(lines, None)


def run_call(scenario, model, line_seed=0, true_text=False, true_tools=False, make_bank=Bank):
    """Run one call and return everything that happened.

    true_text  - test switch: the agent receives the caller's exact words
    true_tools - test switch: tools come from a known-good bank
    """
    bank = Bank() if true_tools else make_bank()
    rng = random.Random(line_seed)
    messages = [{"role": "system", "content": PROMPT}]
    turns, tool_log, failure = [], [], None
    caller = caller_lines(scenario)
    said = next(caller)

    for _ in range(MAX_TURNS):
        heard = noisy_line(said, scenario.get("noise", 0), rng)
        if true_text:
            heard = said
        turns.append({"who": "caller", "said": said, "heard": heard})
        messages.append({"role": "user", "content": heard})

        waited, wrote, spoken = 0, 0, []
        for _ in range(MAX_STEPS):
            try:
                reply = model(messages, tool_schemas())
            except ServerError as error:
                failure = str(error)
                break
            waited += reply.get("seconds") or 0
            wrote += reply.get("tokens") or 0
            if reply["content"]:      # the caller also hears text sent beside a tool call
                spoken.append({"text": reply["content"], "verified_id": bank.customer_id})
            message = {"role": "assistant", "content": reply["content"]}
            if reply["tool_calls"]:
                message["tool_calls"] = [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in reply["tool_calls"]]
            messages.append(message)
            if not reply["tool_calls"]:
                break
            for c in reply["tool_calls"]:
                try:
                    result = bank.call(c["name"], json.loads(c["arguments"]))
                except Exception as error:      # let the model see it and recover
                    result = {"error": f"{type(error).__name__}: {error}"}
                tool_log.append({"agent_turn": sum(t["who"] == "agent" for t in turns), "name": c["name"],
                                 "arguments": c["arguments"], "result": result})
                messages.append({"role": "tool", "tool_call_id": c["id"],
                                 "content": json.dumps(result, ensure_ascii=False)})
        text = " ".join(s["text"] for s in spoken) or "(no reply)"
        if spoken or not failure:
            turns.append({"who": "agent", "said": text, "spoken": spoken,
                          "seconds": round(waited, 2), "tokens": wrote})
        if failure or bank.handed_over:
            break
        try:
            said = caller.send(text)
        except StopIteration:
            break

    return {"scenario": scenario["id"], "line_seed": line_seed, "turns": turns,
            "tools": tool_log, "tickets": bank.ticket_count(), "handed_over": bank.handed_over,
            "error": failure}
