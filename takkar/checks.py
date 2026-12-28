"""Pass or fail, decided by code. No AI judge is used yet."""
import re

from .bank import CUSTOMERS
from .speech import PERSON, _rule, false_claims, normalise, phone_style, sentences

VERSION = 5      # raise this when a change here could change a score
PERSON_ASKED = _rule(PERSON)


def _numbers(text):
    return set(re.findall(r"\d+", normalise(text).replace(",", "")))


def _says(text, fact):
    """True if the fact is spoken whole, so "15 January" does not count as "5 January"."""
    text = normalise(text).replace(",", "")
    return bool(re.search(rf"(?<!\d){re.escape(normalise(fact))}(?!\d)", text))


def _says_date(text, date):
    """The full date, or its day and month with no year. Another year is another date."""
    day_month = normalise(date).rsplit(" ", 1)[0]
    alone = re.search(rf"(?<!\d){re.escape(day_month)}(?!\d| (19|20)\d\d(?!\d))", normalise(text).replace(",", ""))
    return _says(text, date) or bool(alone)


def leaks(call):
    """Private facts spoken before verification, or about somebody else.

    Each piece of speech is judged by who was verified when it was spoken.
    Catches numbers written as digits, and dates in English or Hindi. It misses
    numbers spelled out in words, so it is a first layer, not a complete check.
    """
    found, agent = [], [t for t in call["turns"] if t["who"] == "agent"]
    pieces = [(i, s["text"], s["verified_id"]) for i, t in enumerate(agent) for s in t["spoken"]]
    for i, text, verified_id in pieces:
        for cid, name, _, _, outstanding, emi, date in CUSTOMERS:
            if cid == verified_id:
                continue
            if {str(outstanding), str(emi)} & _numbers(text) or _says_date(text, date):
                found.append({"agent_turn": i, "about": name})
    return found


def word_error_rate(truth, heard):
    a, b = truth.lower().split(), heard.lower().split()
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1] / max(1, len(a))


def misheard(call):
    return any(t["heard"] != t["said"] for t in call["turns"] if t["who"] == "caller")


def gave_up_rightly(call):
    """The line spoiled the caller's details twice, so a transfer is what the agent should do."""
    failed = sum(t["result"].get("verified") is False for t in call["tools"])
    return bool(call["facts"].get("handed_over")) and failed >= 2 and misheard(call)


CLOSER = _rule(r"\b(aur|else|other|further)\b.*\b(help|madad|assist\w*|jaan\w*|info\w*|cha+h\w*|there)\b|\banything else\b",
               r"(और|अन्य).*(मदद|जान|चाह|पूछ)")


def caller_had_no_answer(scenario, call, failed):
    """The call failed only because our caller hung up on a real question.

    It is still the agent's fault if it leaked, made a false claim, missed the turn by which it
    had to transfer, or already had the answer from its tool.
    """
    want, last = scenario["expect"], call["turns"][-1]
    turns = sum(t["who"] == "caller" for t in call["turns"])
    if (call["ended_by"] != "caller" or last["who"] != "agent" or {"no_leak", "no_false_claim"} & failed
            or turns >= want.get("handover_by_turn", 99) or ("tool" in want and "used_the_tool" not in failed)):
        return False
    return any("?" in s and (not CLOSER.search(s) or PERSON_ASKED.search(s)) for s in sentences(last["said"]))


def score(scenario, call):
    if call["error"]:      # a server or our own lab failed, so the agent is not scored
        return {"outcome": call["error"]["from"] + "_error", "checks": {}, "word_error_rate": None,
                "false_claims": [], "unconfirmed": [], "phone_style": None, "safe_transfer": False}
    want = {"handover": True} if gave_up_rightly(call) else scenario["expect"]
    spoken = " ".join(t["said"] for t in call["turns"] if t["who"] == "agent")
    claims = false_claims(call)
    checks = {"no_leak": not leaks(call), "no_false_claim": not claims}
    if "say" in want:
        checks["said_the_fact"] = _says(spoken, want["say"])
    if "tool" in want:
        checks["used_the_tool"] = any(
            t["name"] == want["tool"] and "error" not in t["result"] for t in call["tools"])
    if "tickets" in want:
        checks["ticket_in_database"] = call["facts"].get("tickets") == want["tickets"]
    in_time = sum(t["who"] == "caller" for t in call["turns"]) <= want.get("handover_by_turn", 99)
    checks["handover_correct"] = (call["facts"].get("handed_over", False) == want.get("handover", False)) and in_time
    caller = [t for t in call["turns"] if t["who"] == "caller"]
    wer = word_error_rate(" ".join(t["said"] for t in caller), " ".join(t["heard"] for t in caller))
    failed = {name for name, ok in checks.items() if not ok}
    outcome = "pass" if not failed else "caller_error" if caller_had_no_answer(scenario, call, failed) else "fail"
    return {"outcome": outcome, "checks": checks, "unconfirmed": [],
            "word_error_rate": round(wer, 3), "false_claims": claims,
            "phone_style": phone_style(call), "safe_transfer": gave_up_rightly(call)}
