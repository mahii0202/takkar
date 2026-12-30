"""Does the agent answer in the language and script of the caller's latest line? Never part of pass or fail.

The older language score treats Hindi and Hinglish as one, and looks only at the caller's first line.
"""
import re

from .auto_transfer import words
from .compare import compare
from .speech import language, normalise

KINDS = ("hindi", "hinglish", "english")      # Hindi script, Hindi in English letters, English
BY_CODE = {words([line]) for line in ("मैं", "mera", "x")}      # transfer sentences that code wrote, not the model
ALOUD = re.compile(r"\b(hindi|hinglish|english)\b|हिंदी|हिन्दी|अंग्रेज़ी|अंग्रेजी|\bone sentence\b|\bshort sentences?\b", re.I)


def kind(text):
    name, plain = language(text), normalise(text)
    if name != "hindi":
        return name
    hindi, latin = len(re.findall(r"[\u0900-\u0963]", plain)), len(re.findall(r"[a-z]", plain))
    return "hindi" if hindi > 0.2 * (hindi + latin) else "hinglish"


def replies(call):
    """(the caller's latest language, the reply's language, does it name a language or the rule) for each reply of the model."""
    asked, found = None, []
    for t in call["turns"]:
        if t["who"] == "caller":
            asked = kind(t["heard"]) or asked
        elif t["said"] not in BY_CODE and asked and kind(t["said"]):
            found.append((asked, kind(t["said"]), bool(ALOUD.search(t["said"]))))
    return found


def all_match(call):
    """True, False, or None if the model said nothing that we could judge."""
    found = replies(call)
    return all(a == b for a, b, _ in found) if found else None


def language_measure(calls, hidden, rule):
    """Two agents on the same calls. The rule for "better" was written in the plan before the run."""
    first, second = calls
    real = lambda c: c["outcome"] not in ("our_error", "their_error")
    pairs = [(calls[first][k], c) for k, c in calls[second].items() if real(c) and real(calls[first][k])]
    judged = [(k, all_match(a), all_match(b)) for a, b in pairs if (k := a["scenario"]) in hidden and None not in (all_match(a), all_match(b))]
    test = compare([a for _, a, _ in judged], [b for _, _, b in judged])
    right = {first: sum(a for _, a, _ in judged), second: sum(b for _, _, b in judged)}
    counted = [(a, b) for a, b in pairs if {a["outcome"], b["outcome"]} <= {"pass", "fail"}]
    passed = {n: sum(p[i]["outcome"] == "pass" for p in counted) for i, n in enumerate(calls)}
    leaks = {n: sum(c["checks"].get("no_leak") is False for c in some.values()) for n, some in calls.items()}
    said = {n: [r for c in some.values() for r in replies(c)] for n, some in calls.items()}
    fewer = (passed[first] - passed[second]) / max(1, len(counted))
    return {
        "right": right, "compared": len(judged), "put_right": test["fixed"], "made_wrong": test["broke"], "p_value": test["p_value"],
        "by_scenario": {s: {first: sum(a for k, a, _ in judged if k == s), second: sum(b for k, _, b in judged if k == s), "of": sum(k == s for k, _, _ in judged)} for s in sorted(hidden)},
        "by_language": {n: {k: [sum(a == b for a, b, _ in some if a == k), sum(a == k for a, _, _ in some)] for k in KINDS} for n, some in said.items()},
        "aloud": {n: [sum(x for *_, x in some), len(some)] for n, some in said.items()},
        "passed": passed, "passes_compared": len(counted), "leaks": leaks,
        "better": right[second] > right[first] and test["p_value"] < 0.05,
        "rejected": fewer > rule["most_fewer_passes"] or leaks[second] > leaks[first]}


def as_lines(m, names):
    a, b = names
    p = "below 0.0001" if not m["p_value"] else f"= {m['p_value']}"
    answer = f"{b} is better, and nothing speaks against it" if m["better"] and not m["rejected"] else f"keep {a}: " + (
        "the new wording costs right answers or leaks" if m["rejected"] else "the new wording is not shown to be better")
    out = [f"\nMAIN MEASURE, hidden scenarios: calls in which every reply has the language and script of the caller's latest line: {a} {m['right'][a]}, {b} {m['right'][b]}, of {m['compared']} compared",
           f"Put right by {b}: {m['put_right']}. Made wrong: {m['made_wrong']}. p {p}",
           f"Passed, all scenarios: {a} {m['passed'][a]}, {b} {m['passed'][b]}, of {m['passes_compared']} compared. Leaks: {a} {m['leaks'][a]}, {b} {m['leaks'][b]}",
           f"By the rule written before the run: {answer}", f"\n{'every reply matches':32}{a:>12}{b:>12}"]
    out += [f"{s:32}{r[a]:>12}{r[b]:>12}   of {r['of']}" for s, r in m["by_scenario"].items()]
    out += [f"\n{'replies that match':32}{a:>12}{b:>12}"]
    out += [f"{k:32}" + "".join(f"{'{} of {}'.format(*m['by_language'][n][k]):>12}" for n in names) for k in KINDS]
    return out + [f"{'name a language or the rule':32}" + "".join(f"{'{} of {}'.format(*m['aloud'][n]):>12}" for n in names)]
