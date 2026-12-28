"""Amounts, dates and reference numbers the agent says, and where they came from.

It reads digits, not numbers spelled out in words, so it is a first layer, not a complete check.
"""
import json
import re

from .speech import MONTH_NAMES, _rule, normalise

NUMBER = r"\d+(?:,\d{2,3})*(?:\.\d+)?"
MONEY = r"(?:₹|\brs\b\.?|\binr\b|\brupees?\b|\brupa\w*|\brupay\w*|रुपय|रुपए|रूपय|रु(?![\u0900-\u0963]))"
MONEY_WORD = _rule(r"\b(balance|outstanding|emi|kist|amount|baaki|bakaya|charge|due|refund|price|owe)\b", r"राशि|बकाया|बाकी|किस्त|शुल्क")
UNITS = {"lakh": 1e5, "lac": 1e5, "लाख": 1e5, "crore": 1e7, "करोड": 1e7, "thousand": 1e3, "hazaar": 1e3, "hazar": 1e3, "हजार": 1e3}
UNIT = r"\s*(" + "|".join(UNITS) + r")"
NOT_MONEY = _rule(r"\b(phone|mobile|digits?|ank|number|aadhaar|pin|otp)\b", r"फोन|मोबाइल|अंक|नंबर")
OTHER_UNIT = _rule(r"^\s*-?\s*(%|percent|months?|mahin\w*|years?|saal|days?|din|hours?|ghant\w*|minutes?|digits?|ank)\b", r"^\s*(महीन|दिन|घंट|साल|अंक|%)")
EXAMPLE = _rule(r"\beg\b|\bfor example\b|\bsuch as\b|\bjaise\b(?! (ki )?(aap|hum|main|maine))", r"जैसे(?! (कि )?(आप|हम|मैं))|उदाहरण")
DATE = re.compile(rf"(?<!\d)(\d{{1,2}}) ({'|'.join(MONTH_NAMES)})(?: ((?:19|20)\d\d)(?!\d))?")
REFERENCE = _rule(
    r"(?:\b(?:ticket|reference|ref|complaint|shikayat|case|request|docket|transaction|application|account)\b|शिकायत|टिकट|रेफरेंस|संदर्भ)"
    r"(?:[^\d?!]{0,40}?(?:\bid\b|\bnumber\b|\bno\b|#|नंबर|संख्या|आईडी)[^\d?!]{0,25}?|[\s:#(-]{1,4})"
    r"(?<![a-z\d])((?:[a-z]{1,6}[-/]?)?\d[a-z\d/-]{2,})(?![a-z\d/-])(?!\s*-?\s*(?:digits?|ank|अंक))")


def _parts(text):
    """Sentences and lines, keeping those that hold only a number."""
    text = re.sub(r"\be\.\s?g\.?", "eg", re.sub(r"\b(rs|no)\.\s*", r"\1 ", normalise(text)))
    return [p for p in re.split(r"(?<=[?!।])\s|(?<=[^\d\s]\.)\s|(?<=\d\.)\s(?=\D)|\n", text) if p.strip()]


def _amounts(part, taken):
    """(value, how far off a rounded value may be, the words used)"""
    for m in re.finditer(rf"(?<![\w.])(?<!\d,){NUMBER}(?![\d])", part):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        before, after = part[:m.start()], part[m.end():]
        number, unit = m.group().replace(",", ""), re.match(UNIT, after)
        size = UNITS[unit.group(1)] if unit else 1
        rest = after[unit.end():] if unit else after
        value = float(number) * size
        marked = re.search(MONEY + r"\s*$", before) or re.match(r"\s*-?\s*" + MONEY + r"|\s*/-", rest)
        plain = (value >= 100 and MONEY_WORD.search(part) and not NOT_MONEY.search(part)
                 and not OTHER_UNIT.search(rest) and not 1900 <= value <= 2100)
        if marked or unit or ("," in m.group() and value >= 1000) or plain:
            decimals = len(number.partition(".")[2])
            yield value, (size * 0.5 * 10 ** -decimals if unit else 0.5 if not decimals else 0), m.group()


def details_said(text):
    """Every (kind, value, words, sentence). An example, such as "(e.g., ₹500)", is not a statement."""
    found = []
    for part in _parts(text):
        example = EXAMPLE.search(part)
        end = example.start() if example else len(part)
        dates, refs = list(DATE.finditer(part)), list(REFERENCE.finditer(part))
        dates = [m for m in dates if 1 <= int(m.group(1)) <= 31]
        refs = [m for m in refs if not any(d.start() < m.end(1) and m.start(1) < d.end() for d in dates)]
        found += [("date", m.groups(), m.group(), part) for m in dates if m.start() < end]
        found += [("reference number", re.sub(r"[^a-z\d]", "", m.group(1)), m.group(1), part) for m in refs if m.start(1) < end]
        taken = [m.span() for m in dates] + [m.span(1) for m in refs]
        found += [("amount", (value, off), words, part) for value, off, words in _amounts(part, taken)
                  if part.find(words) < end]
    return found


def _known(kind, value, source):
    if kind == "date":
        day, month, year = value
        return any(int(d) == int(day) and m == month and (not year or not y or y == year) for d, m, y in DATE.findall(source))
    if kind == "reference number":
        return value in {re.sub(r"[^a-z\d]", "", w) for w in re.findall(r"[a-z\d][a-z\d/,-]*", source)}
    amount, off = value
    return any(abs(float(n.replace(",", "")) - amount) <= off for n in re.findall(NUMBER, source))


def invented_details(call):
    """Amounts, dates and reference numbers that no tool and no caller gave before they were spoken."""
    found, heard = [], []
    callers = [t["heard"] for t in call["turns"] if t["who"] == "caller"]
    for turn, t in enumerate(t for t in call["turns"] if t["who"] == "agent"):
        heard = callers[:turn + 1]
        earlier = [x for x in call["tools"] if x["agent_turn"] < turn]
        now = [x for x in call["tools"] if x["agent_turn"] == turn]
        for piece in t["spoken"]:
            results = [json.dumps(x["result"], ensure_ascii=False) for x in earlier + now[:piece["after_tools"]] if "error" not in x["result"]]
            source = normalise("\n".join(heard + results))
            found += [{"agent_turn": turn, "kind": kind, "said": words, "sentence": part}
                      for kind, value, words, part in details_said(piece["text"]) if not _known(kind, value, source)]
    return found
