"""Does the talk make sense? Rules for our own caller's words, and for when an outside agent has ended the call.

The checks judge the agent. This file judges us: a caller who answers strangely spoils the test.
"""
import re

from .speech import ASKS_IDENTITY, _claims_transfer, asks, asks_who, normalise, sentences

WAIT = re.compile(r"\b(hold|wait|moment|one second|ek (pal|minute|second)|ruk\w*|line par)\b|रुकिए|रुकें|एक पल|होल्ड|प्रतीक्षा", re.I)
YES = re.compile(r"^(haan|yes|हाँ|हां)\b", re.I)
# "Just let me know, and I'll transfer you" waits for an answer
ANSWER_FIRST = re.compile(r"(\b(let me know|tell me|say \W*yes|bata(iye|yen|ye|o| dijiye| do| dein| den)|boliye)\b|बताइए|बताएं|बता दीजिए|बता दें).*(\b(transfer|connect|jod)|ट्रांसफर|कनेक्ट|जोड)", re.I)


def says_transfer(agent_said):
    return any(_claims_transfer(s) and not ANSWER_FIRST.search(s) for s in sentences(agent_said, split_at_dash=True))


def wants_reply(agent_said):
    """Does it ask the caller for anything? "Please hold" does not."""
    rest = " ".join(s for s in sentences(agent_said) if not WAIT.search(s) or "?" in s)
    return "?" in rest or asks_who(rest) or asks(rest, "")


def passed_on(agent_said):
    """The agent says that it is passing the caller to a person, and asks nothing more. A real caller stops talking here."""
    return says_transfer(agent_said) and not wants_reply(agent_said)


def odd_replies(scenario, call):
    """Caller lines that make no sense after what the agent just said: (caller's turn, line, why)."""
    turns, identity, found, last = call["turns"], scenario.get("identity"), [], None
    for n, t in enumerate(turns):
        if t["who"] != "caller":
            continue
        said, before = t["said"], turns[n - 1]["said"] if n else None
        why = None
        if before is None:
            pass
        elif passed_on(before):
            why = "it kept talking after the agent passed it to a person"
        elif said == identity and not (re.search(ASKS_IDENTITY, normalise(before)) or wants_reply(before)):
            why = "it gave its details, but nobody asked"
        elif said == last and said != identity and not wants_reply(before):
            why = "it repeated itself, but nobody asked"
        elif YES.search(said) and not wants_reply(before):
            why = "it said yes, but nothing was asked"
        if why:
            found.append((n // 2, said, why))
        last = said
    return found
