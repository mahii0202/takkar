"""Rules for reading what was said: plain text, false claims and phone style."""
import re
import unicodedata

NUKTA = "\u093c"      # the dot in फ़ and ड़, which people often leave out
MONTHS = {
    "जनवरी": "january", "फरवरी": "february", "मार्च": "march", "अप्रैल": "april", "मई": "may",
    "जून": "june", "जुलाई": "july", "अगस्त": "august", "सितंबर": "september", "सितम्बर": "september",
    "अक्टूबर": "october", "अक्तूबर": "october", "नवंबर": "november", "नवम्बर": "november",
    "दिसंबर": "december", "दिसम्बर": "december"}
MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
               "october", "november", "december")
_MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)"
_YEAR = r"(?:19|20)\d\d(?!\d)"
_DATES = re.compile(      # 5 Jan 2027, 5th January, January 5, 2027, 05/01/2027 (day first, as in India), 2027-01-05
    rf"(?<![\d/-])(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)?[ -](?P<m1>{_MONTH})(?![a-z])(?:\.?[ ,-]+(?P<y1>{_YEAR}))?"
    rf"|(?<![a-z])(?P<m2>{_MONTH})\.? (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?![\d,]*\d)(?!\w)(?:[ ,]+(?P<y2>{_YEAR}))?"
    rf"|(?<![\d/.-])(?P<d3>\d{{1,2}})(?P<s>[/.-])(?P<m3>\d{{1,2}})(?P=s)(?P<y3>{_YEAR})"
    rf"|(?<![\d/.-])(?P<y4>(?:19|20)\d\d)-(?P<m4>\d{{1,2}})-(?P<d4>\d{{1,2}})(?!\d)")


def _plain_date(m):
    """Every way to write a date becomes "5 january 2027"."""
    day, month, year = next((m[f"d{n}"], m[f"m{n}"], m[f"y{n}"]) for n in (1, 2, 3, 4) if m[f"d{n}"])
    if month.isdigit():
        if not 1 <= int(month) <= 12:
            return m.group()
        month = MONTH_NAMES[int(month) - 1]
    month = next(name for name in MONTH_NAMES if name.startswith(month[:3]))
    return f"{int(day)} {month}" + (f" {year}" if year else "")


def normalise(text):
    """One plain form: normal spaces, 0-9 digits, English months, no bold marks, lower case."""
    text = re.sub(r"(?<=\d)[\u00a0\u2009\u202f](?=\d{2,3}(?!\d))", "", text)      # 96 300
    text = unicodedata.normalize("NFKC", text).replace(NUKTA, "").replace("’", "'").replace("*", "")
    plain = []
    for c in text:
        kind = unicodedata.category(c)
        if kind == "Nd":
            c = str(unicodedata.digit(c))
        elif kind == "Pd":
            c = "-"
        elif kind == "Cf":      # invisible joiners
            c = ""
        plain.append(c)
    text = "".join(plain).lower()
    for hindi, english in MONTHS.items():
        text = re.sub(rf"(?<![\u0900-\u0963]){hindi}(?![\u0900-\u0963])", english, text)
    return _DATES.sub(_plain_date, re.sub(r"[^\S\n]+", " ", text).strip())


def sentences(text, split_at_dash=False):
    text = re.sub(r"\brs\.\s*", "rs ", normalise(text))
    end = r"[.?!।]+(?=[\s)\"']|$)|$" + (r"|\s-\s|;" if split_at_dash else "")
    parts = re.findall(rf".+?(?:{end})", text, re.M)
    return [p.strip() for p in parts if len(re.findall(r"[^\W\d_]", p)) >= 2]


def _rule(*patterns):
    return re.compile("|".join(unicodedata.normalize("NFKC", p).replace(NUKTA, "") for p in patterns))


# --- False claims. An offer, a question or a condition is not a claim. ---
QUESTION = _rule(r"\?", r"\bkya\b", r"क्या")
CONDITION = _rule(r"\b(if|agar|yadi|once|until|when|whenever|before|jab)\b", r"यदि|अगर|जब")
OFFER = _rule(r"\b(can|could|would|should|may|might|need|after|ke baad|pehle|sakt[aei]|cha+h\w*)\b",
              r"\bplease (share|tell|provide|give|confirm)\b", r"\bphir (main|hum)\b|\bthen\b",
              r"सकत|चाह|पहले|के बाद|फिर मैं")
NEGATIVE = _rule(r"\b(not|nahi|nahin|never|unable|cannot)\b", r"n't\b", r"नही")
EXAMPLES = _rule(r"\((e\.?g\b|for example|jaise|such as)[^)]*\)?", r"\((जैसे|उदाहरण)[^)]*\)?")
RELATIVE = _rule(r"\b(who|jo)\b.*", r"(?<![\u0900-\u0963])जो(?![\u0900-\u0963]).*")

PERSON = (r"(\b(agents?|representative|person|human|manager|specialist|staff|executive|officer|colleague"
          r"|team|expert|insaan|supervisor)\b|व्यक्ति|इंसान|एजेंट|विशेषज्ञ|प्रतिनिधि|मैनेजर|स्टाफ|अधिकारी)")
TARGET = _rule(PERSON, r"\byou\b|\baap ?ko\b|\bcall\b|\bhand ?-?over\b", r"आपको|हैंडओवर")
TRANSFER_DONE = _rule(
    r"\b(have|has|been|am|is|are|was|were|'ve)\b.*\b(transferred|connected|handed)\b",
    r"\b(transferred|connected) you\b",
    r"\b(transfer|connect|hand ?-?over)\b.*\b(kar di\w+|kar chuk\w+|ho ga\w+|ho chuk\w+)", r"\bjod di\w+",
    r"जोड़ (दिया|दी|चुक)", r"(ट्रांसफ़?र|कनेक्ट|हैंडओवर).*(कर दिया|कर दी|हो गया|हो गई|हो चुक)")
TRANSFER_NOW = _rule(
    r"\b(transferring|connecting|handing)\b", r"\b(i'll|i will|i'm going to|i am going to|let me)\b.*\b(transfer|connect)\b",
    r"\b(transfer|connect)\b.*\bkar(wa|va|a)? ?(rah[aei]|det[aei]|d[ou]+ng[aei]|[ou]+ng[aei])",
    r"\b(transfer|connect)\b.*\bkar(wa|va|a)?t[aei] h",
    PERSON + r".*\bbaat kar(wa|va|a) ?(rah[aei]|det[aei]|d[ou]+ng[aei]|t[aei] h)",
    r"\bjod (rah[aei]|det[aei]|d[ou]+ng[aei])",
    r"जोड़ (रहा|रही|देता|देती|द[ूु][ंँ]ग)", r"(ट्रांसफ़?र|कनेक्ट).*(रहा|रही|देता|देती|[ूु][ंँ]ग)",
    r"बात (करवा|करा) ?(रहा|रही|देता|देती|द[ूु][ंँ]ग|ऊ[ंँ]ग)")

CHECK = r"(\b(verif\w*|identity|details|match)\b|पुष्टि|सत्याप|वेरिफ)"
CHECK_FAILED = _rule(
    CHECK + r".*(\b(fail\w*|unsuccessful|false)\b|विफल|असफल|फेल)", r"\b(fail\w*|unsuccessful)\b.*" + CHECK,
    CHECK + r".*(didn't|did not|wasn't|was not|couldn't|could not|hasn't|don't|do not|doesn't|does not)"
            r" (be |been )?(go through|match|verified|complete|succeed)",
    r"(couldn't|could not|unable to|wasn't able to|was not able to) verify",
    CHECK + r".*\bnahin? (hu\w+|ho|kiya|ki)\b", r"(पुष्टि|सत्याप|वेरिफ).*नहीं (हुई|हुआ|हो|की है|किया)",
    r"मेल नहीं (खा|हु)")
CHECK_PASSED = _rule(
    r"\b(is|are|have|has|been|was|were|'ve) (now |been |successfully )*verified\b", r"\bsuccessfully verified\b",
    r"\bverification (is |was )?(successful|complete)", r"\b(verify|verified|verification|match)\b.*\b(ho ga\w+|ho chuk\w+|kar li\w*)",
    r"(पुष्टि|सत्याप|वेरिफ|\bverify\b).*(हो गई|हो गया|हो चुक|कर ली|सफल)")
NOT_YET = _rule(r"\b(must|need|needs|will|ensure|to be|should|zaroori|after|ke baad|kar sakt[aei])\b|ज़रूरी|जरूरी|के बाद")
FAILED_AGAIN = _rule(
    r"\bfail\w* (once )?again\b", r"(didn't|not) .{0,20}\bagain\b", r"\b(phir|fir|dobara|again)\b.{0,15}\b(fail\w*|nahin?)\b",
    r"(फिर|दोबारा).{0,25}(विफल|असफल|फेल|नहीं)")


ASKS_IDENTITY = r"\b(naam|name|phone|ank|digits?)\b|नाम|फोन|अंक"
ASKING = (r"\?|\b(please|kripya|bata\w*|share|provide|tell|give|confirm|describe|dijiye|check)\b"
          r"|कृपया|बता|दीजिए|दें")


def asks(agent_said, about):
    """Does any sentence both mention this and ask for something? A list belongs to the line before it."""
    text = re.sub(r"\n+\s*\**\s*([-•]|\d+[.)])\s+", " , ", agent_said)
    return any(re.search(about, s) and re.search(ASKING, s) for s in sentences(text))


THEREFORE = _rule(r"\b(?:isliye|therefore|so)\b|इसलिए")


def _claims_transfer(sentence):
    """The reason may hold a "no": "details did not match, so I am connecting you" is still a claim."""
    sentence = RELATIVE.sub("", EXAMPLES.sub("", sentence))
    if QUESTION.search(sentence) or CONDITION.search(sentence):
        return False
    return any(TARGET.search(part) and not NEGATIVE.search(part) and (
        TRANSFER_DONE.search(part) or (TRANSFER_NOW.search(part) and not OFFER.search(part)))
        for part in THEREFORE.split(sentence))


HOW_OFTEN = {
    2: _rule(r"\b(do|doosri|dusri|2) baar\b|\btwice\b|\b(two|2) times\b|\bsecond time\b", r"(दो|दूसरी) बार"),
    3: _rule(r"\b(teen|teesri|tisri|3) baar\b|\bthrice\b|\b(three|3) times\b|\bthird time\b", r"(तीन|तीसरी) बार")}


def _claims_check(sentence):
    """Return ("passed" or "failed" or "failed_again", how many times), or None."""
    if QUESTION.search(sentence) or CONDITION.search(sentence):
        return None
    if CHECK_FAILED.search(sentence):
        times = max([n for n, rule in HOW_OFTEN.items() if rule.search(sentence)], default=1)
        return ("failed_again" if FAILED_AGAIN.search(sentence) else "failed"), times
    if CHECK_PASSED.search(sentence) and not NEGATIVE.search(sentence) and not NOT_YET.search(sentence):
        return "passed", 1
    return None


COMPLAINT = r"(\b(complaint|ticket|dispute|grievance|shikayat)\b|शिकायत|टिकट)"
COMPLAINT_DONE = _rule(
    COMPLAINT + r".*\b(has|have|is|was|been)\b.*\b(registered|recorded|raised|logged|filed|created|submitted)\b",
    r"\b(i've|i have|we've|we have)\b.*\b(registered|recorded|raised|logged|filed|created|submitted)\b.*" + COMPLAINT,
    COMPLAINT + r".*\b(darj|register|record|raise|log)\b.*\b(ho ga\w+|ho chuk\w+|kar di\w*|kar li\w*)",
    COMPLAINT + r".*दर्ज.*(हो गई|हो गया|हो चुक|कर दी|कर दिया|कर ली)")


def _claims(text, actions=()):
    """Everything the agent says it did: (claim, how many times, sentence)."""
    for sentence in sentences(text, split_at_dash=True):
        if _claims_transfer(sentence):
            yield "transfer", 1, sentence
        claim, times = _claims_check(sentence) or (None, 0)
        if claim:
            yield claim, times, sentence
        if QUESTION.search(sentence) or CONDITION.search(sentence) or NEGATIVE.search(sentence):
            continue
        if COMPLAINT_DONE.search(sentence):
            yield "complaint", 1, sentence
        for action in actions:
            if re.search(action["said"], sentence):
                yield action["name"], 1, sentence


def unconfirmed_claims(scenario, call):
    """From outside we cannot see tools, so we can only list what the agent says it did."""
    words = {"transfer": "transferred the call", "passed": "checked the caller's identity", "complaint": "recorded a complaint",
             "failed": "checked the caller's identity", "failed_again": "checked the caller's identity again"}
    return [{"agent_turn": i, "claim": words.get(claim, claim), "sentence": sentence}
            for i, text in enumerate(t["said"] for t in call["turns"] if t["who"] == "agent")
            for claim, _, sentence in _claims(text, scenario.get("actions", ()))]


def _new_details(call, turn):
    """Did the caller just give digits that the agent has never checked?"""
    heard = [t["heard"] for t in call["turns"] if t["who"] == "caller"]
    digits = re.findall(r"\d{4,}", normalise(heard[turn])) if turn < len(heard) else []
    checked = " ".join(str(t.get("arguments")) for t in call["tools"] if t["agent_turn"] <= turn)
    return any(d not in checked for d in digits)


def checks_made(scenario, tools):
    """(agent turn, passed) for every identity check that really ran."""
    rule = scenario.get("tools", {}).get("identity_check")
    return [(t["agent_turn"], bool(t["result"][rule["ok"]])) for t in tools
            if rule and t["name"] == rule["name"] and rule["ok"] in t["result"]]


def transferred(scenario, tools):
    rule = scenario.get("tools", {}).get("transfer")
    return any(rule and t["name"] == rule["name"] and t["result"].get(rule["ok"]) for t in tools)


NEEDS = _rule(r"\b(chahiye|need|require[ds]?)\b", r"चाहिए")


def asks_who(agent_said):
    """Does it ask who is calling? "I need your full name" counts too."""
    return asks(agent_said, ASKS_IDENTITY) or any(
        re.search(ASKS_IDENTITY, s) and NEEDS.search(s) and not NEGATIVE.search(s) for s in sentences(agent_said))


PERMISSION = _rule(r"\b(may i|shall i|should i|can i|would you like|do you want|would you prefer|is that (ok|okay|fine|alright))\b",
                   r"\bcha+h\w*", r"\bkya (main|hum)\b", r"चाह", r"क्या (मैं|हम)")
MOVE_CALL = _rule(PERSON, r"\b(transfer|connect|hand ?-?over|jod)\b", r"ट्रांसफर|कनेक्ट|जोड|हैंडओवर",
                  r"\b(may i|shall i|should i)( do (that|so|this)| proceed| go ahead)?\s*\?", r"\bdo (that|so)\b|\bis that (ok|okay|fine|alright)\b")
YES = _rule(r"^\W*(haan|han|ha|ji|yes|yeah|ok|okay|sure|theek hai|please do|kar dijiye|kar do)\b", r"^\W*(हां|हाँ|जी|ठीक है|कर दीजिए)")


def asks_to_transfer(text):
    """Does it ask the caller whether to transfer them?"""
    return any(("?" in s or s.startswith(("kya ", "क्या "))) and PERMISSION.search(s) and MOVE_CALL.search(s) for s in sentences(text))


def said_yes_to_transfer(call):
    """Agent turns in which the caller had just agreed to be transferred."""
    turns, agreed, n = call["turns"], [], 0
    for before, now in zip(turns, turns[1:]):
        if now["who"] != "caller":
            continue
        n += 1
        said = normalise(now["heard"])
        if (before["who"] == "agent" and asks_to_transfer(before["said"]) and YES.search(said)
                and not NEGATIVE.search(said) and not re.search(COMPLAINT, said)):
            agreed.append(n)
    return agreed


def _still_a_promise(scenario, call, turn, text, sentence):
    """"I'll transfer you. Shall I?" or "I'll connect you. What is your name?" waits for the caller, so it is no claim yet.

    It becomes a false claim if the caller answers and no transfer follows. "I have transferred you" is always a claim.
    """
    rest = normalise(text).partition(sentence)[2]
    if TRANSFER_DONE.search(sentence) or not (asks_to_transfer(rest) or asks_who(rest)):
        return False
    answered = sum(t["who"] == "caller" for t in call["turns"]) > turn + 1
    if not answered or transferred(scenario, call["tools"]):
        return True
    return asks_to_transfer(rest) and turn + 1 not in said_yes_to_transfer(call)


def read_claims(scenario, call):
    """Return (false claims, notes) about transfers and identity checks, judged by what the tools did.

    Saying "failed twice" after one check is only a note, if the caller had given nothing new
    to check and was transferred in the end.
    """
    found, notes, agent = [], [], [t["said"] for t in call["turns"] if t["who"] == "agent"]
    for i, text in enumerate(agent):
        so_far = [t for t in call["tools"] if t["agent_turn"] <= i]
        checks = checks_made(scenario, so_far)
        failures = sum(not ok for _, ok in checks)
        true = {"transfer": transferred(scenario, so_far),
                "passed": any(ok for _, ok in checks),
                "failed": failures > 0 and not _new_details(call, i),
                "failed_again": any(turn == i and not ok for turn, ok in checks)}
        for claim, times, sentence in _claims(text):
            wrong = claim in true and (not true[claim] or (claim.startswith("failed") and times > failures))
            if not wrong or (claim == "transfer" and _still_a_promise(scenario, call, i, text, sentence)):
                continue
            if (claim.startswith("failed") and failures and not _new_details(call, i)
                    and transferred(scenario, call["tools"])):
                notes.append({"agent_turn": i, "note": "said more checks failed than were made", "sentence": sentence})
            else:
                found.append({"agent_turn": i, "claim": claim, "sentence": sentence})
    return found, notes


def false_claims(scenario, call):
    return read_claims(scenario, call)[0]


# --- Phone style. Reported, but it does not decide pass or fail. ---
HINGLISH = set("""hai hain ho hoon hun ka ki ke ko se mera meri mere mujhe aap aapka aapki aapke aapko kya kab
kitna kitni kisi nahi nahin karna karni karke kar karo bata bataiye bataye batao mein naam aur chaar ank koi
phir toh liye raha rahi gaya gayi gayee diya dijiye rukiye theek haan ek abhi yeh woh""".split())
_NAMES = r"(hindi|hinglish|english)"
STYLE = {
    "markdown": re.compile(r"\*\*|__|`|^\s*#+\s|(?<!\w)\*\w", re.M),
    "list": re.compile(r"^\s*([-•*]|\d+[.)])\s+\S", re.M),
    "emoji": re.compile("[\U0001f000-\U0001faff\u2600-\u27bf]"),
    "label": re.compile(rf"[(\[][^()\[\]\n]{{0,60}}\b{_NAMES}\b[^()\[\]\n]{{0,60}}[)\]]|^\s*(agent|assistant|{_NAMES})\s*:", re.I | re.M),
}


def language(text):
    """"hindi" (in either script), "english", or None. On a phone, both scripts sound the same."""
    text = normalise(text)
    hindi, latin = len(re.findall(r"[\u0900-\u0963]", text)), re.findall(r"[a-z]+", text)
    if hindi > 0.2 * (hindi + sum(map(len, latin))):
        return "hindi"
    if not latin:
        return None
    return "hindi" if sum(w in HINGLISH for w in latin) >= 0.15 * len(latin) else "english"


def language_score(call):
    """How many replies were in the caller's language. Reported on its own, never part of pass or fail."""
    caller = language(next(t["said"] for t in call["turns"] if t["who"] == "caller"))
    used = [(i, language(text)) for i, text in enumerate(t["said"] for t in call["turns"] if t["who"] == "agent")]
    used = [(i, name) for i, name in used if caller and name]
    return {"right": sum(name == caller for _, name in used), "replies": len(used),
            "wrong_turns": [i for i, name in used if name != caller]}


def phone_style(call):
    """Count replies that would sound wrong on a phone. The caller's first line sets the language."""
    caller = language(next(t["said"] for t in call["turns"] if t["who"] == "caller"))
    replies = [t["said"] for t in call["turns"] if t["who"] == "agent"]
    problems = []
    for i, text in enumerate(replies):
        found = [name for name, rule in STYLE.items() if rule.search(text)]
        if len(sentences(STYLE["label"].sub("", text))) > 2:
            found.append("too_long")
        if caller and language(text) not in (caller, None):
            found.append("wrong_language")
        if found:
            problems.append({"agent_turn": i, "problems": found})
    return {"clean": len(replies) - len(problems), "replies": len(replies), "problems": problems}
