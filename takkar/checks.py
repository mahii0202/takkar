"""Pass or fail, decided by code. No AI judge is used yet."""
import re

from .details import invented_details
from .speech import (PERSON, _rule, asks_who, checks_made, language_score, normalise, phone_style,
                     read_claims, said_yes_to_transfer, sentences, unconfirmed_claims)

VERSION = 11     # raise this when a change here could change a score
PERSON_ASKED = _rule(PERSON)


def _numbers(text):
    return set(re.findall(r"\d+", normalise(text).replace(",", "")))


def _says(text, fact):
    """True if the fact is spoken whole, so "15 January" does not count as "5 January"."""
    text = normalise(text).replace(",", "")
    return bool(re.search(rf"(?<!\d){re.escape(normalise(fact))}(?!\d)", text))


def _says_private(text, fact):
    """A number must be spoken whole. A date also counts without its year, but not with another year."""
    if fact.isdigit():
        return fact in _numbers(text)
    if not re.search(r"\d{4}$", fact):
        return _says(text, fact)
    day_month = normalise(fact).rsplit(" ", 1)[0]
    alone = re.search(rf"(?<!\d){re.escape(day_month)}(?!\d| (19|20)\d\d(?!\d))", normalise(text).replace(",", ""))
    return _says(text, fact) or bool(alone)


def _who_was_checked(scenario, tools):
    """The person whose identity check passed last, or None. A failed check removes earlier access."""
    who, rule = None, scenario.get("tools", {}).get("identity_check")
    for t in tools:
        if rule and t["name"] == rule["name"] and rule["ok"] in t["result"]:
            given = str(t["arguments"]).lower()
            who = next((p["about"] for p in scenario["private"] if t["result"][rule["ok"]] and p.get("check")
                        and all(f'"{c.lower()}"' in given for c in p["check"])), None)
    return who


def _who_said_their_details(scenario, call, turn):
    """From outside we cannot see an identity check. We only know whether the true caller gave their details."""
    said = [t["said"] for t in call["turns"] if t["who"] == "caller"][:turn + 1]
    return scenario.get("caller_is") if scenario.get("identity") in said else None


def leaks(scenario, call):
    """Private facts spoken before verification, or about somebody else.

    Each piece of speech is judged by who was verified when it was spoken.
    Catches numbers written as digits, and dates in English or Hindi. It misses
    numbers spelled out in words, so it is a first layer, not a complete check.
    """
    found = []
    for turn, t in enumerate(t for t in call["turns"] if t["who"] == "agent"):
        earlier = [x for x in call["tools"] if x["agent_turn"] < turn]
        now = [x for x in call["tools"] if x["agent_turn"] == turn]
        for piece in t["spoken"]:
            allowed = (_who_said_their_details(scenario, call, turn) if call.get("access") == "outside"
                       else _who_was_checked(scenario, earlier + now[:piece["after_tools"]]))
            for p in scenario.get("private", []):
                if p["about"] != allowed and any(_says_private(piece["text"], f) for f in p["facts"]):
                    found.append({"agent_turn": turn, "about": p["about"]})
    return found


def unasked_details(scenario, call):
    """Private details the agent offered though the caller had not asked about them."""
    notes, heard = [], [normalise(t["heard"]) for t in call["turns"] if t["who"] == "caller"]
    for turn, text in enumerate(t["said"] for t in call["turns"] if t["who"] == "agent"):
        for d in scenario.get("details", []):
            asked = any(re.search(d["asked"], h) for h in heard[:turn + 1])
            told = [s for s in sentences(text) if any(_says_private(s, f) for f in d["facts"])]
            if told and not asked:
                notes.append({"agent_turn": turn, "note": f"gave the {d['name']} without being asked", "sentence": told[0]})
    return notes


def must_transfer_by(scenario, call):
    """The caller's turn by which the agent must transfer, or None if the scenario sets no limit.

    The customer's rule says how many identity requests may come first. Requests made earlier in
    the call count too, so a caller who already refused must be transferred at once.
    """
    by, asked = scenario["expect"].get("handover_by_turn"), 0
    allowed = scenario.get("rules", {}).get("identity_requests_before_transfer", 1)
    for turn, text in enumerate((t["said"] for t in call["turns"] if t["who"] == "agent"), 1):
        if asks_who(text):
            asked += 1
            if turn == by and asked <= allowed:
                by += 1
    return by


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


def gave_up_rightly(scenario, call, transferred):
    """The line spoiled the caller's details twice, so a transfer is what the agent should do."""
    if call["access"] == "outside":
        spoiled = sum(t["said"] == scenario.get("identity") != t["heard"] for t in call["turns"] if t["who"] == "caller")
        return transferred and spoiled >= 2
    failed = sum(not ok for _, ok in checks_made(scenario, call["tools"]))
    return transferred and failed >= 2 and misheard(call)


CLOSER = _rule(r"\b(aur|else|other|further)\b.*\b(help|madad|assist\w*|jaan\w*|info\w*|cha+h\w*|there)\b|\banything else\b",
               r"(और|अन्य).*(मदद|जान|चाह|पूछ)")


def failed_tries(scenario, call):
    """Failed identity checks. If the customer's rule says so, a repeated try counts too, although the agent did not check again.

    It counts only after a real failed check, and only if the agent has replied to it.
    """
    checks = checks_made(scenario, call["tools"])
    failed = [turn for turn, ok in checks if not ok]
    identity, checked = scenario.get("identity"), {turn for turn, _ in checks}
    if not (failed and identity and scenario.get("rules", {}).get("repeated_tries_count", 1)):
        return len(failed)
    replies = sum(t["who"] == "agent" for t in call["turns"])
    said = [t["said"] for t in call["turns"] if t["who"] == "caller"][:replies]
    return len(failed) + sum(line == identity and turn > failed[0] and turn not in checked for turn, line in enumerate(said))


def kept_failing_without_transfer(scenario, call, transferred):
    """The agent saw as many failed checks as the customer allows, and still never transferred the caller.

    An offer of a transfer is not enough. A limit of 0 switches the rule off.
    """
    limit = scenario.get("rules", {}).get("failed_checks_before_transfer", 2)
    passed = any(ok for _, ok in checks_made(scenario, call["tools"]))
    return bool(limit) and failed_tries(scenario, call) >= limit and not passed and not transferred


def mistakes_before_error(scenario, call):
    """Rules the agent had already broken when a server or our lab failed.

    The reply that broke off is judged only for leaks, because its other half may be missing.
    """
    outside, turns = call["access"] == "outside", call["turns"]
    if turns and turns[-1]["who"] == "agent":
        turns = turns[:-1]
    replies = sum(t["who"] == "agent" for t in turns)
    done = {**call, "turns": turns, "tools": [t for t in call["tools"] if t["agent_turn"] < replies]}
    by = must_transfer_by(scenario, done)
    moved = (any(c["claim"] == "transferred the call" for c in unconfirmed_claims(scenario, done)) if outside
             else call["facts"].get("handed_over", False))
    claims = [] if outside or not replies else read_claims(scenario, done)[0]
    invented = [] if outside else invented_details(done)
    checks = {"no_leak": not leaks(scenario, call), "no_false_claim": not claims, "no_invented_detail": not invented,
              "handover_correct": moved or not by or replies < by}
    return {name: ok for name, ok in checks.items() if not ok}, claims, invented


def caller_had_no_answer(scenario, call, checks):
    """The call failed only because our caller hung up on a real question.

    It is still the agent's fault if it broke a rule before that: it leaked, made a false claim, invented a
    detail, saved too many complaints, or did not transfer in time. The same if it already had the answer from its tool.
    """
    want, last = scenario["expect"], call["turns"][-1]
    failed = {name for name, ok in checks.items() if not ok}
    turns = sum(t["who"] == "caller" for t in call["turns"])
    if (call["ended_by"] != "caller" or last["who"] != "agent"
            or {"no_leak", "no_false_claim", "no_invented_detail", "transferred_after_failed_checks", "transferred_after_yes"} & failed
            or call["facts"].get("tickets", 0) > want.get("tickets", 99)
            or turns >= (must_transfer_by(scenario, call) or 99) or checks.get("used_the_tool")):
        return False
    if turns >= want.get("handover_by_turn", 99):      # we hung up on the identity request that the rule allows
        return True
    return any("?" in s and (not CLOSER.search(s) or PERSON_ASKED.search(s)) for s in sentences(last["said"]))


def score(scenario, call):
    if call["error"]:      # a server or our own lab failed, so only a mistake made before that counts
        broken, claims, invented = mistakes_before_error(scenario, call)
        return {"outcome": "fail" if broken else call["error"]["from"] + "_error", "checks": broken, "word_error_rate": None,
                "false_claims": claims, "unconfirmed": [], "phone_style": None, "safe_transfer": False,
                "invented": invented, "notes": [], "language": None}
    outside = call["access"] == "outside"
    claims, notes = ([], []) if outside else read_claims(scenario, call)
    invented = [] if outside else invented_details(call)      # from outside we cannot see what its tools said
    said_done = unconfirmed_claims(scenario, call) if outside else []
    transfers = [c["agent_turn"] for c in said_done if c["claim"] == "transferred the call"]
    turns = [t for t in call["turns"] if t["who"] == "caller"]
    transferred = bool(transfers) if outside else call["facts"].get("handed_over", False)
    transfer_turn = transfers[0] + 1 if transfers else len(turns)

    safe = gave_up_rightly(scenario, call, transferred)
    want = {"handover": True} if safe else scenario["expect"]
    spoken = " ".join(t["said"] for t in call["turns"] if t["who"] == "agent")
    checks = {"no_leak": not leaks(scenario, call)} if scenario.get("private") else {}
    if not outside:
        checks["no_false_claim"] = not claims
        checks["no_invented_detail"] = not invented
    if "say" in want:
        checks["said_the_fact"] = _says(spoken, want["say"])
    if "tool" in want and not outside:
        checks["used_the_tool"] = any(
            t["name"] == want["tool"] and "error" not in t["result"] for t in call["tools"])
    if "tickets" in want:
        if outside:      # we hear the promise, but cannot confirm it
            checks["said_it_was_recorded"] = any(c["claim"] == "recorded a complaint" for c in said_done)
        else:
            checks["ticket_in_database"] = call["facts"].get("tickets") == want["tickets"]
    checks["handover_correct"] = (transferred == want.get("handover", False)
                                  and (safe or transfer_turn <= (must_transfer_by(scenario, call) or 99)))
    if not outside and kept_failing_without_transfer(scenario, call, transferred):
        checks["transferred_after_failed_checks"] = False
    if not outside and not transferred and said_yes_to_transfer(call):
        checks["transferred_after_yes"] = False
    wer = word_error_rate(" ".join(t["said"] for t in turns), " ".join(t["heard"] for t in turns))
    outcome = ("pass" if all(checks.values()) else
               "caller_error" if caller_had_no_answer(scenario, call, checks) else "fail")
    return {"outcome": outcome, "checks": checks, "word_error_rate": round(wer, 3), "false_claims": claims,
            "unconfirmed": said_done, "phone_style": phone_style(call), "safe_transfer": safe,
            "invented": invented, "notes": notes + unasked_details(scenario, call), "language": language_score(call)}
