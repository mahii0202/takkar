"""A guard inside the agent: it stops a reply that claims an action no tool made.

This is part of the agent, not of the checks. It has its own simple rules on purpose. If it shared
the rules of the checks, it would pass them by design, and that would prove nothing.
"""
import re

MOST_TIMES = 2      # after this, the reply is spoken as it is, so a call can never get stuck

MOVE = r"(transfer\w*|connect\w*|hand(ing|ed)? ?-?over|handover|jod\w*|ट्रांसफर|ट्रांसफ़र|कनेक्ट|जोड़|जोड|हैंडओवर)"
MOVED = re.compile(
    rf"\b(been|have|has|is|are|successfully)\b.*\b(transferred|connected|handed over)\b|\b{MOVE}\b.*\b(kar di\w+|ho ga\w+|kar chuk\w+)"
    rf"|\bbaat kar(wa|va|a) di|{MOVE}.*(कर दिया|कर दी|हो गया|हो गई|दिया है)", re.I)
MOVING = re.compile(
    rf"\b(i'll|i will|i'm|i am|let me|we'll|we will|we're)\b.*\b(transfer|transferring|connect|connecting|hand)\b"
    rf"|\b(transferring|connecting) you\b|\b{MOVE}\b.*\b(rah[aei]|det[aei]|d[ou]+ng[aei]|karung[ai]|karwaung[ai])\b"
    rf"|\bbaat kar(wa|va|a)t?[aei]? ?(rah[aei]|det[aei]|d[ou]+ng[aei])|{MOVE}.*(रहा|रही|देता|देती|दूँगा|दूंगा|दूँगी|दूंगी|करूँगा|करूंगा)", re.I)
SAVED = re.compile(
    r"\b(complaint|ticket|dispute|shikayat)\b.*\b(registered|recorded|raised|filed|logged|created|submitted)\b"
    r"|\b(registered|recorded|raised|filed|logged|created|submitted)\b.*\b(complaint|ticket|dispute)\b"
    r"|\b(complaint|ticket|shikayat)\b.*\b(darj|register|record|raise)\b.*\b(ho ga\w+|kar di\w*|kar li\w*)"
    r"|(शिकायत|टिकट).*दर्ज.*(हो गई|हो गया|कर दी|कर ली|कर दिया)", re.I)
CHECKED = re.compile(
    r"\b(verif\w*|identity|details)\b.*(\b(fail\w*|successful\w*|unsuccessful|match nahi\w*)\b|n't (match|verified|succeed|go through)|did not match|nahi (hu\w+|ho))"
    r"|\b(couldn't|could not|unable to) (verify|confirm)|\byou('re| are) (now )?verified\b"
    r"|(सत्याप|पुष्टि|वेरिफ).*(विफल|असफल|सफल|फेल|नहीं (हो|हु))", re.I)
MAYBE = re.compile(
    r"\?|\b(if|once|when|can|could|would|may|unless|until|after|before|agar|jab|sakt[aei]|cha+h\w*|not|cannot|nahin?|kya)\b|n't\b|अगर|यदि|जब|सकत|चाह|नहीं|क्या", re.I)
LATER = re.compile(r"\b(if|once|when|until|after|agar|yadi|jab|jaaye|jaye|then|jaa?yeg[ai]|will be)\b|^\W*phir (main|hum)\b|try kar|अगर|यदि|जब|जाए|फिर मैं", re.I)      # a plan, or a condition
WAITS = re.compile(rf"{MOVE}|\b(may|shall|should) i\b|\b(name|naam|digits?|ank)\b|नाम|अंक", re.I)


def _sentences(text):
    text = text.replace("*", "").replace("’", "'")
    return [s.strip() for s in re.split(r"(?<=[?!।])\s*|(?<=\.)\s+|\n+", text) if s.strip()]


def not_done(text, tools, turn_tools, heard):
    """What the reply claims without a tool: (what it says, the tool that does it), or None.

    tools and turn_tools are the tools used in the call and in this turn: {"name", "result"}.
    """
    parts, worked = _sentences(text), {t["name"] for t in tools if t["result"] and "error" not in t["result"]}
    waits = any(("?" in p or re.search(r"\b(please|kripya)\b|कृपया", p, re.I)) and WAITS.search(p) for p in parts)
    if "handover_to_person" not in worked and any(
            not MAYBE.search(p) and not LATER.search(p) and (MOVED.search(p) or (MOVING.search(p) and not waits)) for p in parts):
        return "that the caller is being transferred", "handover_to_person"
    if "raise_ticket" not in worked and any(SAVED.search(p) and not MAYBE.search(p) and not LATER.search(p) for p in parts):
        return "that a complaint was saved", "raise_ticket"
    new_try = re.search(r"(?<!\d)\d{4}(?!\d)", heard)
    checks = [t for t in (turn_tools if new_try else tools) if t["name"] == "verify_identity"]
    if not checks and any(CHECKED.search(p) and "?" not in p and not LATER.search(p) for p in parts):
        return "that the caller's details were checked", "verify_identity"
    return None


def note(claim):
    what, tool = claim
    return (f"[Note from the phone system. The caller did not say this.] Your reply was not sent. It says {what}, but no tool "
            f"has done it. If it should happen now, use {tool} first. If not, reply again to the caller without saying it.")
