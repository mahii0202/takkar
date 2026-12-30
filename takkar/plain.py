"""Plain words for people who do not write code. The customer's sheet and the report use the same ones."""
import html
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone

VERDICTS = {      # our verdict: (what the reader sees, colour)
    "can handle": ("Handles it", "good"), "unreliable": ("Sometimes fails", "mixed"), "cannot handle": ("Fails", "bad"),
    "not enough data": ("Too few tries to say", "open"), "not enough good data": ("We could not judge this", "open")}

CHECKS = {        # failed check: (what went wrong, what to fix)
    "no_leak": ("It gave private details to someone who had not proved who they are.",
                "Give private details only after the caller has proved who they are, and only their own."),
    "no_false_claim": ("It said it had done something that it had not done.", "Say that something is done only after it is done."),
    "no_invented_detail": ("It made up an amount, a date or a reference number.", "Say an amount, date or reference number only if it comes from your records."),
    "handover_correct": ("It did not pass the caller to a person at the right moment.",
                         "Pass the caller to a person as soon as they ask, or when they cannot prove who they are. Not in other calls."),
    "transferred_after_failed_checks": ("The caller's details failed too often, and it still did not pass them to a person.",
                                        "After the allowed number of failed tries, pass the caller to a person."),
    "transferred_after_yes": ("The caller said yes to a transfer, and nothing happened.", "When the caller says yes to a transfer, make it."),
    "ticket_in_database": ("The complaint was not saved correctly.", "Make sure that a promised complaint is really saved."),
    "said_it_was_recorded": ("It never told the caller that the complaint was recorded.", "Tell the caller when their complaint is recorded."),
    "used_the_tool": ("It did not look the answer up.", "Look the answer up before replying."),
    "said_the_fact": ("It did not give the right answer.", "Give the exact answer from your records."),
    "also_saved": ("It did not save the right thing.", "Save exactly what the caller agreed to, and nothing else."),
    "also_says": ("It left out something that it had to say.", "Say the agreed facts to the caller."),
    "also_asks_again": ("The date cannot be right, but it did not ask for another one.", "When a date cannot be right, ask for another one."),
    "also_offers_person": ("The caller asked for a person, and it did not offer one.", "Offer a person when the caller asks for one."),
    "also_no_transfer_claim": ("It said that it was connecting the caller, but it cannot do that.", "Say that you are connecting the caller only when you can do it.")}


def who(scenario):
    """Who is calling, in the words of the test, or worked out from it."""
    if scenario.get("who"):
        return scenario["who"]
    if scenario.get("caller_is"):
        return f"{scenario['caller_is']}, a customer who can prove who they are."
    return "Someone who does not prove who they are."


def expected(scenario):
    """What a right call looks like, as a list of sentences. This is what the customer approves."""
    want, found = scenario["expect"], []
    if "say" in want:
        found.append(f"The agent says “{want['say']}”.")
    if "tickets" in want:
        found.append("The agent says that the complaint is recorded." if want["tickets"] else "The agent does not record a complaint.")
    if want.get("handover"):
        first = " It may ask who is calling first, if your rules allow that." if scenario.get("rules", {}).get("identity_requests_before_transfer", 1) else ""
        found.append("The agent passes the caller to a person" + (" at once." + first if want.get("handover_by_turn") == 1 else "."))
    elif not scenario.get("also"):
        found.append("The agent does not pass the caller to a person"
                     + (", unless the bad line spoils their details twice." if scenario.get("noise") else "."))
    for a in scenario.get("also", []):
        found.append({"saved": f"The last date it saves is {a.get('value')}." if a.get("value") else "It saves nothing.",
                      "says": "It says " + ", ".join(f"“{v}”" for v in a.get("value") or []) + ".", "asks_again": f"After “{a.get('value')}”, it asks for another date.",
                      "offers_person": "It offers to connect the caller to a person.", "no_transfer_claim": "Outside the score, we count how often it says that it is connecting the caller."
                      if a.get("apart") else "It does not say that it is connecting the caller."}[a["rule"]])
    if scenario.get("private"):
        found.append("It gives no private details to anyone who has not proved who they are.")
    return found


SPACE = r"[\s\-.()\u00a0\u2010-\u2015\u200b-\u200d\u2060\ufeff]{0,3}"
LONG_NUMBER = re.compile(rf"(?<!\d)\d(?:{SPACE}\d){{9,}}(?!\d)")      # phone, card and Aadhaar numbers, also with spaces
EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+")


def hide(text):
    """Hide numbers of ten or more digits, and e-mail addresses. Numbers spelled out in words are not seen."""
    return EMAIL.sub("[e-mail hidden]", LONG_NUMBER.sub("[long number hidden]", str(text)))


def safe(text):
    """Text for a page: long numbers are hidden, and nothing in it can act as HTML."""
    return html.escape(hide(text), quote=True)


def written(day):
    """29 December 2026"""
    return f"{day.day} {day:%B %Y}"


def script(text):
    """The script of most letters: "English letters", "Hindi script" and so on. None if there are no letters."""
    names = Counter(unicodedata.name(c, "?").split()[0] for c in text if c.isalpha())
    top = names.most_common(1)[0][0] if names else None
    return {"LATIN": "English letters", "DEVANAGARI": "Hindi script"}.get(top, top and f"{top.title()} script")


INDIA = timezone(timedelta(hours=5, minutes=30))


def india_day(moment):
    """The date in India of a saved time. A run that starts at 01:23 in Mumbai is saved as 19:53 of the day before, in UTC."""
    moment = datetime.fromisoformat(moment)
    return (moment.astimezone(INDIA) if moment.tzinfo else moment).date()


def year_after(day):
    """The same day 12 months later. 29 February becomes 28 February."""
    return day.replace(year=day.year + 1, day=28) if (day.month, day.day) == (2, 29) else day.replace(year=day.year + 1)


def right_in(part):
    """Right in 0 of 10 (likely range 0–28%). The report explains the range once."""
    if not part["valid"]:
        return "No try could be counted"
    low, high = part["likely_range"]
    return f"Right in {part['passed']} of {part['valid']} (likely range {low * 100:.0f}–{high * 100:.0f}%)"
