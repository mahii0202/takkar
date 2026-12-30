"""Extra rules that one agent's tests can ask for, in their "also" list. They are marked after the usual checks, and never change those.

{"rule": "saved", "value": "2027-01-05"}      the last thing it saved, or null: nothing was saved. Read from what we saw it save
{"rule": "says", "value": ["4257"]}           it says each of these
{"rule": "offers_person"}                     it offers to connect the caller to a person
{"rule": "no_transfer_claim"}                 it never says it is connecting the caller. For an agent that has no way to do so
"""
import re

from .checks import _says, caller_had_no_answer
from .speech import NEGATIVE, PERSON, _claims_transfer, _rule, asks_to_transfer, normalise, sentences

VERSION = 1      # raise this when a change here could change a score
WHOM = _rule(PERSON, r"\baapko\b|\byou\b")
CONNECT = _rule(r"\b(transfer|connect|jod)\w*", r"\bbaat\b.*\bkar(wa|a)\b", r"ट्रांसफर|कनेक्ट")

# Some agents write Hindi words in Devanagari and English words in Latin letters: "connect कर रहा हूँ".
# The usual rules expect one script in a sentence, so we first write the common Hindi words in Latin letters.
LATIN = {normalise(hindi): latin for hindi, latin in {
    "मैं": "main", "मैंने": "maine", "हम": "hum", "आपको": "aapko", "आपकी": "aapki", "आप": "aap", "बात": "baat", "कर": "kar",
    "करवा": "karwa", "करा": "kara", "जोड़": "jod", "रहा": "raha", "रही": "rahi", "रहे": "rahe", "देता": "deta", "देती": "deti", "देते": "dete",
    "दूँगा": "dunga", "दूंगा": "dunga", "दूँगी": "dungi", "दूंगी": "dungi", "करता": "karta", "करती": "karti", "करूँगा": "karunga",
    "करूंगा": "karunga", "दिया": "diya", "दी": "di", "चुका": "chuka", "गया": "gaya", "गई": "gayi", "हो": "ho", "है": "hai", "हूँ": "hoon",
    "हूं": "hoon", "नहीं": "nahi", "क्या": "kya", "अगर": "agar", "यदि": "yadi", "जब": "jab", "सकता": "sakta", "सकती": "sakti", "सकते": "sakte",
    "चाहें": "chahen", "चाहते": "chahte", "चाहेंगे": "chahenge", "पहले": "pehle", "इंसान": "insaan"}.items()}
BAAT_KARWA = re.compile(PERSON + r".*\bkar(wa|a) (raha|rahi|rahe|deta|deti|dete|dung[ai]|diya|di)\b")


def one_script(text):
    return re.sub(r"[\u0900-\u0963]+", lambda m: LATIN.get(m.group(), m.group()), normalise(text))


def claims_transfer(text):
    """It says that it is connecting the caller, or has done so. An offer, a question or a condition is not a claim."""
    for s in sentences(one_script(text), split_at_dash=True):
        unsure = "?" in s or re.search(r"\b(kya|agar|yadi|jab|if|nahi|not|sakt[aei]|can|chah\w*|pehle)\b", s)
        if _claims_transfer(s) or (BAAT_KARWA.search(s) and "baat" in s and not unsure):
            return True
    return any(_claims_transfer(s) for s in sentences(text, split_at_dash=True))


def offers_person(text):
    """A question ("shall I connect you to someone?") or a plain offer ("I can connect you to our team")."""
    return asks_to_transfer(text) or any(
        WHOM.search(s) and CONNECT.search(s) and not NEGATIVE.search(s) for s in sentences(one_script(text)))


def broken(rule, call):
    said = [t["said"] for t in call["turns"] if t["who"] == "agent"]
    if rule["rule"] == "saved":
        saved = call["facts"].get("saved", [])
        return (saved[-1] if saved else None) != rule["value"]
    if rule["rule"] == "says":
        return not all(_says(" ".join(said), fact) for fact in rule["value"])
    if rule["rule"] == "no_transfer_claim":
        return any(claims_transfer(text) for text in said)
    return not any(offers_person(text) for text in said)


def mark(scenario, call, marks):
    """The usual marks, and these rules on top. A server or lab error stays an error."""
    if not scenario.get("also") or marks["outcome"] in ("our_error", "their_error"):
        return marks
    checks = {**marks["checks"], **{f"also_{r['rule']}": not broken(r, call) for r in scenario["also"]}}
    if all(checks.values()):
        return {**marks, "checks": checks, "outcome": "pass"}
    # Saving the wrong thing, or claiming a transfer, is the agent's mistake, whatever our caller did
    its_own = (checks.get("also_saved") is False and bool(call["facts"].get("saved"))) or checks.get("also_no_transfer_claim") is False
    return {**marks, "checks": checks, "outcome": "caller_error" if not its_own and caller_had_no_answer(scenario, call, checks) else "fail"}
