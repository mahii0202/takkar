"""Code inside the agent that makes the transfer itself, so it does not depend on the model remembering to.

It acts in three cases: the caller asks for a person for the second time, says yes to an offered transfer,
or fails two identity checks. Like the guard, it has its own rules and shares none with the checks.
"""
import json
import re

MOST_FAILED = 2      # failed identity checks before the transfer
ASKED_TIMES = 2      # requests for a person before the transfer

PERSON = (r"(\b(person|human|someone|somebody|manager|supervisor|senior|officer|executive|representative|agent|specialist|staff|insaan|aadmi|vyakti"
          r"|adhikari)\b|इंसान|मैनेजर|अधिकारी|एजेंट|प्रतिनिधि|व्यक्ति|आदमी|सीनियर)")
MOVE = r"(\b(transfer|connect|hand ?-?over|jod)\w*|ट्रांसफर|ट्रांसफ़र|कनेक्ट|जोड़|जोड)"
TALK = (r"(\b(speak|talk) (to|with)\b|\bbaat (kar(ni|na|wa\w*|a\w*|e\w*)?|ho)\b|\b(connect|transfer) (me|karo|kar)\b|\bput me through\b|\b(want|need|get me|give me|chahiye|bulao|bulaiye)\b"
        r"|बात (कर|हो सक)|कनेक्ट कर|ट्रांसफर कर|जोड़|जोड|चाहिए|बुला)")
MOVE_ME = r"(\b(transfer|connect) (me|my call|the call)\b|\bcall transfer kar (do|dijiye|dein)\b|कॉल ट्रांसफर कर (दो|दीजिए|दें))"
NOT = re.compile(r"\b(not|no|never|without|nahi|nahin|mat|bina)\b|n't\b|नहीं|नही|मत|बिना|\bdo i (have|need) to\b", re.I)
YES = re.compile(r"^\W*(yes|yeah|yep|sure|ok|okay|please|haan?|ha|ji|theek hai|thik hai|kar d(o|ijiye)|हाँ|हां|जी|ठीक है|कर (दो|दीजिए))(?![\w\u0900-\u097f])", re.I)
OTHER_JOB = re.compile(r"\b(complaint|ticket|shikayat|balance|emi|loan)\b|शिकायत|टिकट|बैलेंस|किस्त|लोन", re.I)
ASKS = re.compile(r"\b(shall|should|may|can|could) i\b|\b(would|do) you (like|want|prefer)\b|\bcha+h\w*|\bkya main\b|\bkar(un|oon|u)\b|\bkar (du|dun|doon)\b|चाह|क्या मैं|कर (दूँ|दूं)|दूँ|दूं", re.I)
BARE = r"\b(do (that|so)|go ahead|proceed|(you like|you want|you prefer) (that|this)|is that (ok|okay|fine|alright)|(shall|should|may) i)\b\W*(now\W*)?\?"      # a question about what was just said
DIGITS = re.compile(r"(?<!\d)\d{4}(?!\d)")


def wants_person(text):
    """Does the caller ask for a person? A "no" in the same part of the sentence cancels it."""
    parts = re.split(r"[.?!,;।\n]+|\b(?:but|lekin)\b|लेकिन", text)
    return any(not NOT.search(p) and (re.search(PERSON, p, re.I) and re.search(TALK, p, re.I) or re.search(MOVE_ME, p, re.I)) for p in parts)


def offers_transfer(text):
    """Does the agent ask whether to transfer the caller?"""
    text = text.replace("*", "").replace("‑", "-")
    asked = [s for s in re.split(r"(?<=[?!।])\s*|(?<=\.)\s+|\n+", text) if "?" in s]
    move = re.compile(f"{MOVE}|{PERSON}", re.I)
    if any(ASKS.search(s) and move.search(s) for s in asked):
        return True
    return bool(move.search(text) and any(re.search(BARE, s, re.I) for s in asked))      # "I can transfer you. Shall I do that?"


def says_yes(text):
    return bool(YES.search(text)) and not NOT.search(text) and not OTHER_JOB.search(text) and len(text.split()) <= 8


def before_reply(heard, last_reply):
    """Why the call must be transferred now, before the model is asked, or None. heard: every caller line so far."""
    if last_reply and offers_transfer(last_reply) and says_yes(heard[-1]):
        return "the caller said yes to a transfer"
    if wants_person(heard[-1]) and sum(map(wants_person, heard)) >= ASKED_TIMES:
        return "the caller asked for a person twice"
    return None


def after_tools(tools, heard, answered=False):
    """The same, after the agent used its tools. answered: the model has finished its reply for this turn.

    Details that already failed, given again and not checked again, count as one more failed check.
    """
    checks = [t for t in tools if t["name"] == "verify_identity" and "verified" in t["result"]]
    failed = [t for t in checks if not t["result"]["verified"]]
    if len(failed) < len(checks) or not failed:
        return None
    tried = {str(json.loads(t["arguments"]).get("phone_last4")) for t in failed}
    told = [line for line in heard if set(DIGITS.findall(line)) & tried]
    count = max(len(failed), len(told)) if answered else len(failed)
    return "two identity checks failed" if count >= MOST_FAILED else None


HINGLISH = re.compile(r"\b(hai|hain|ka|ki|ke|ko|se|mera|meri|mere|mujhe|nahi|haan|kya|kar|karo|kijiye|dijiye|bataiye|naam|baat|theek|aur|chaar|ank)\b", re.I)


def words(heard):
    """What the caller hears, in the language of their latest line that shows one."""
    for line in reversed(heard):
        if re.search(r"[\u0900-\u097f]", line):
            return "मैं आपकी कॉल अभी एक इंसान को ट्रांसफर कर रहा हूँ।"
        if HINGLISH.search(line):
            return "Main aapki call abhi ek insaan ko transfer kar raha hoon."
        if len(line.split()) > 3:
            break
    return "I am transferring your call to a person now."
