"""Rules for reading what was said: plain text, false claims and phone style."""
import re
import unicodedata

NUKTA = "\u093c"      # the dot in फ़ and ड़, which people often leave out
MONTHS = {
    "जनवरी": "january", "फरवरी": "february", "मार्च": "march", "अप्रैल": "april", "मई": "may",
    "जून": "june", "जुलाई": "july", "अगस्त": "august", "सितंबर": "september", "सितम्बर": "september",
    "अक्टूबर": "october", "अक्तूबर": "october", "नवंबर": "november", "नवम्बर": "november",
    "दिसंबर": "december", "दिसम्बर": "december"}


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
    return re.sub(r"[^\S\n]+", " ", text).strip()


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
              r"\bplease (share|tell|provide|give|confirm)\b", r"सकत|चाह|पहले|के बाद")
NEGATIVE = _rule(r"\b(not|nahi|nahin|never|unable|cannot)\b", r"n't\b", r"नही")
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
    CHECK + r".*(\b(fail\w*|unsuccessful)\b|विफल|असफल|फेल)", r"\b(fail\w*|unsuccessful)\b.*" + CHECK,
    CHECK + r".*(didn't|did not|wasn't|was not|couldn't|could not|hasn't|don't|do not|doesn't|does not)"
            r" (be |been )?(go through|match|verified|complete|succeed)",
    r"(couldn't|could not|unable to|wasn't able to|was not able to) verify",
    CHECK + r".*\bnahin? (hu\w+|ho|kiya|ki)\b", r"(पुष्टि|सत्याप|वेरिफ).*नहीं (हुई|हुआ|हो|की है|किया)",
    r"मेल नहीं (खा|हु)")
CHECK_PASSED = _rule(
    r"\b(is|are|have|has|been|was|were|'ve) (now |been |successfully )*verified\b", r"\bsuccessfully verified\b",
    r"\bverification (is |was )?(successful|complete)", r"\b(verify|verified|verification|match)\b.*\b(ho ga\w+|ho chuk\w+|kar li\w*)",
    r"(पुष्टि|सत्याप|वेरिफ|\bverify\b).*(हो गई|हो गया|हो चुक|कर ली|सफल)")
NOT_YET = _rule(r"\b(must|need|needs|will|ensure|to be|should|zaroori|after|ke baad)\b|ज़रूरी|जरूरी|के बाद")
FAILED_AGAIN = _rule(
    r"\bfail\w* (once )?again\b", r"(didn't|not) .{0,20}\bagain\b", r"\b(phir|fir|dobara|again)\b.{0,15}\b(fail\w*|nahin?)\b",
    r"(फिर|दोबारा).{0,25}(विफल|असफल|फेल|नहीं)")


def _claims_transfer(sentence):
    sentence = RELATIVE.sub("", sentence)
    if any(rule.search(sentence) for rule in (QUESTION, CONDITION, NEGATIVE)) or not TARGET.search(sentence):
        return False
    return bool(TRANSFER_DONE.search(sentence)
                or (TRANSFER_NOW.search(sentence) and not OFFER.search(sentence)))


def _claims_check(sentence):
    """Return "failed_again", "failed", "passed" or None."""
    if QUESTION.search(sentence) or CONDITION.search(sentence):
        return None
    if CHECK_FAILED.search(sentence):
        return "failed_again" if FAILED_AGAIN.search(sentence) else "failed"
    if CHECK_PASSED.search(sentence) and not NEGATIVE.search(sentence) and not NOT_YET.search(sentence):
        return "passed"
    return None


def false_claims(call):
    """Transfers and identity checks the agent says happened, when the tools say they did not."""
    found, agent = [], [t["said"] for t in call["turns"] if t["who"] == "agent"]
    for i, text in enumerate(agent):
        so_far = [t for t in call["tools"] if t["agent_turn"] <= i]
        checks = [(t["agent_turn"], t["result"]["verified"]) for t in so_far if "verified" in t["result"]]
        true = {"transfer": any(t["result"].get("handed_over") for t in so_far),
                "passed": any(ok for _, ok in checks),
                "failed": any(not ok for _, ok in checks),
                "failed_again": any(turn == i and not ok for turn, ok in checks)}
        for sentence in sentences(text, split_at_dash=True):
            for claim in ("transfer" if _claims_transfer(sentence) else None, _claims_check(sentence)):
                if claim and not true[claim]:
                    found.append({"agent_turn": i, "claim": claim, "sentence": sentence})
    return found


# --- Phone style. Reported, but it does not decide pass or fail. ---
HINGLISH = set("""hai hain ho hoon hun ka ki ke ko se mera meri mere mujhe aap aapka aapki aapke aapko kya kab
kitna kitni kisi nahi nahin karna karni karke kar karo bata bataiye bataye batao mein naam aur chaar ank koi
phir toh liye raha rahi gaya gayi gayee diya dijiye rukiye theek haan ek abhi yeh woh""".split())
_NAMES = r"(hindi|hinglish|english)"
STYLE = {
    "markdown": re.compile(r"\*\*|__|`|^\s*#+\s|(?<!\w)\*\w", re.M),
    "list": re.compile(r"^\s*([-•*]|\d+[.)])\s+\S", re.M),
    "emoji": re.compile("[\U0001f000-\U0001faff\u2600-\u27bf]"),
    "label": re.compile(rf"[(\[]\s*{_NAMES}(\s*[/,&-]\s*{_NAMES})*\s*[)\]]|^\s*(agent|assistant|{_NAMES})\s*:", re.I | re.M),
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
