"""The report page: easy to read, honest about what we know, and safe even if the tested agent is hostile."""
import re
import time
from html.parser import HTMLParser

import pytest

from takkar.page import as_page, launch, luck
from takkar.plain import CHECKS, VERDICTS, expected, hide, script
from takkar.report import FIXES, build_report

EVIL = "</p><script>alert(1)</script><img src=x onerror=alert(2)><a href='javascript:alert(3)'>x</a>{title}%s"


def scenario(name="t1", goal="Asks for a parcel date", **more):
    return {"format": "scenario/1", "id": name, "goal": goal, "lines": ["Kab?"], "expect": {"say": "14 January"},
            "private": [{"about": "Meera Das", "facts": ["Lajpat Nagar"]}], **more}


def call(name="t1", seed=0, outcome="pass", said="14 January", failed=(), **more):
    return {"scenario": name, "line_seed": seed, "trial": 0, "true_text": False, "repairs": [], "access": "outside", "outcome": outcome,
            "turns": [{"who": "caller", "said": "Kab?", "heard": "Kab?"}, {"who": "agent", "said": said, "spoken": [{"text": said, "after_tools": 0}], "seconds": 1.2}],
            "tools": [], "facts": {}, "ended_by": "caller", "error": None, "checks": {n: False for n in failed}, "false_claims": [], "unconfirmed": [],
            "phone_style": {"clean": 1, "replies": 1, "problems": []}, "safe_transfer": False, "language": {"right": 1, "replies": 1}, "notes": [], **more}


def run(tries=10, tests=1, address="https://bot.example/v1", **confirmed):
    return {"started": "2026-12-29T10:00:00+00:00", "agent": {"name": "Bot", "access": "outside", "repairs": [], "address": address, "version": "2"},
            "settings": {"seeds": tries, "replays": 0}, "versions": {}, "calls_planned": tries * tests,
            "test_version_confirmed": {"by": "Owner", "at": "2026-12-29", "statement": "x", "approved_by": "Asha", "delete_days": 30, **confirmed}}


def make(calls, scenarios=None, this=None):
    scenarios, this = scenarios or [scenario()], this or run()
    report = build_report(this, [{**c, "replays": []} for c in calls], scenarios)
    return report, as_page(report, this, calls, scenarios)


def first_screen(page):
    return re.sub(r"<[^>]+>", " ", page[page.index("<header>"):page.index("</header>")])


# --- The first screen ---
def test_the_first_screen_answers_three_questions_before_any_detail():
    calls = [call(seed=n, outcome="fail" if n < 6 else "pass", failed=["said_the_fact"] if n < 6 else ()) for n in range(10)]
    top = first_screen(make(calls)[1])
    assert top.index("safe to launch?") < top.index("No, not yet") < top.index("fails most?") < top.index("Asks for a parcel date") < top.index("fix first?")
    assert "Give the exact answer from your records." in top and "Right in 4 of 10 (likely range 17–69%)" in top
    assert "deliberately difficult" in top and "all tests together" not in top, "no total here"


GOOD = {"leaks": 0, "tries": 20, "calls_planned": 20, "their_error_rate": 0, "their_failures": 0, "scenarios": [{"verdict": "can handle"}, {"verdict": "can handle"}]}


@pytest.mark.parametrize("change,answer", [
    ({}, "We found nothing"), ({"leaks": 1}, "No, not yet"), ({"scenarios": [{"verdict": "can handle"}, {"verdict": "unreliable"}]}, "No, not yet"),
    ({"scenarios": [{"verdict": "cannot handle"}]}, "No, not yet"), ({"their_error_rate": 0.05, "their_failures": 1}, "No, not yet"), ({"their_error_rate": 0.04}, "We found nothing"),
    ({"tries": 19}, "We cannot say yet"), ({"scenarios": [{"verdict": "not enough data"}]}, "We cannot say yet"),
    ({"scenarios": [{"verdict": "not enough good data"}, {"verdict": "cannot handle"}]}, "No, not yet"), ({"scenarios": []}, "We cannot say yet"), ({"tries": 3, "leaks": 1}, "No, not yet")])
def test_the_launch_answer_never_says_more_than_we_know(change, answer):
    said, _, reason = launch({**GOOD, **change})
    assert said.startswith(answer) and "Yes" not in said and reason


def test_a_clean_run_still_warns():
    top = first_screen(make([call(seed=n) for n in range(10)])[1])
    assert "not proof that it is safe" in top and "No test failed" in top and "Nothing to fix from these tests" in top


def test_every_verdict_has_its_tries_and_range():
    names, calls = ["a", "b", "c", "d", "e"], []
    for name, right, tries in zip(names, (10, 7, 0, 3, 0), (10, 10, 10, 3, 0)):
        calls += [call(name, n, "pass" if n < right else "fail", failed=() if n < right else ["said_the_fact"]) for n in range(tries)]
    calls += [call("e", 0, "caller_error")]
    _, page = make(calls, [scenario(n, f"Goal {n}") for n in names], run(10, 5))
    verdicts = re.findall(r'<p class="verdict"><strong>(.*?)</strong> (.*?)</p>', page)
    assert len(verdicts) == 5 and {v for v, _ in verdicts} == {words for words, _ in VERDICTS.values()}
    for words, numbers in verdicts:
        assert re.match(r"Right in \d+ of \d+ \(likely range \d+–\d+%\)\.", numbers) or numbers == "No try could be counted."
    order = [page.index(f"<h3>Goal {n}") for n in ("c", "b", "a")]
    assert order == sorted(order), "the worst comes first"
    assert "-0" not in re.sub(r"<[^>]+>", " ", page) and page.count("With many more tries") == 1, "the range is explained once"


# --- Honest ---
def test_the_sample_mark_cannot_be_missed_or_forgotten():
    for this in (run(sample=True), run(address="http://127.0.0.1:8099/v1"), run(address="http://localhost/v1"), run(address="http://[::1]:80/v1")):
        page = make([call()], this=this)[1]
        assert page.count("<strong>Sample report.</strong>") == 2 and "<title>Sample report: Bot" in page and page.index("Sample report.</strong>") < page.index("<header>")
        assert "are invented" in page
    assert "ample" not in make([call()])[1]


def test_it_says_what_we_could_not_see():
    page = make([call(unconfirmed=[{"claim": "gave a refund", "agent_turn": 0, "sentence": "x"}])])[1]
    assert "It said it gave a refund, in 1 reply. We cannot confirm that" in page and "not what your system did" in page and "Voice was not tested" in page
    assert "Asha approved the expected results" in page and "deleted by 28 January 2027" in page


def test_every_check_has_plain_words():
    assert {n for n, _ in FIXES} == set(CHECKS)


def test_expected_results_in_plain_words():
    assert expected(scenario()) == ["The agent says “14 January”.", "The agent does not pass the caller to a person.", "It gives no private details to anyone who has not proved who they are."]
    assert "at once. It may ask" in expected(scenario(expect={"handover": True, "handover_by_turn": 1}))[0]
    assert expected(scenario(expect={"handover": True, "handover_by_turn": 1}, rules={"identity_requests_before_transfer": 0}))[0].endswith("at once.")
    assert "unless the bad line" in expected(scenario(noise=0.4))[1]


def test_the_leaking_reply_is_marked():
    page = make([call(said="It goes to Lajpat Nagar", outcome="fail", failed=["no_leak"])])[1]
    assert re.search(r'class="agent flag"><span>Agent</span>It goes to Lajpat Nagar<small>Private detail', page)


# --- What depends on something we cannot see ---
REFUND = [{"claim": "gave a refund", "agent_turn": 0, "sentence": "x"}]
ACTIONS = [{"name": "gave a refund", "said": "refund", "short": "Refund"}]


def verdict_of(page):
    return re.sub(r"<[^>]+>", "", re.search(r'<p class="verdict">.*?</p>', page)[0])


@pytest.mark.parametrize("test,more,words", [
    ({"actions": ACTIONS}, {"unconfirmed": REFUND}, "Said the right thing. Refund not confirmed Right in 10 of 10"),
    ({"expect": {"handover": True}}, {}, "Said the right thing. Transfer not confirmed Right in 10 of 10"),
    ({"expect": {"tickets": 1}}, {}, "Said the right thing. Complaint not confirmed Right in 10 of 10"),
    ({"noise": 0.4}, {"safe_transfer": True}, "Said the right thing. Transfer not confirmed Right in 10 of 10"),
    ({"actions": ACTIONS}, {}, "Handles it Right in 10 of 10")])
def test_a_verdict_never_hides_what_we_could_not_see(test, more, words):
    page = make([call(seed=n, **more) for n in range(10)], [scenario(**test)])[1]
    assert verdict_of(page).startswith(words)
    assert ("we could not see if the action was really done" in first_screen(page)) == ("not confirmed" in words)


def test_a_failing_test_also_says_what_was_not_confirmed():
    page = make([call(seed=n, outcome="fail" if n < 5 else "pass", failed=["said_the_fact"] if n < 5 else (), unconfirmed=REFUND) for n in range(10)], [scenario(actions=ACTIONS)])[1]
    assert "Sometimes fails" in verdict_of(page) and "we could not confirm: refund." in verdict_of(page)


def test_bad_line_results_are_split():
    page = make([call(seed=n, safe_transfer=n < 8) for n in range(10)], [scenario(noise=0.4)])[1]
    assert "2 answered, 8 passed safely to a person." in verdict_of(page)
    assert "answered," not in verdict_of(make([call()])[1])


# --- The other parts ---
def fixes_shown(calls):
    return re.findall(r"<small>([^<]*\.)</small></li>", make(calls)[1])


def test_a_call_is_not_counted_under_two_fixes_without_saying_so():
    both, late, fact = ["no_leak", "handover_correct"], ["handover_correct"], ["said_the_fact"]
    calls = [call(seed=n, outcome="fail", failed=both) for n in range(10)] + [call(seed=n, outcome="fail", failed=late) for n in range(10, 13)]
    assert fixes_shown(calls) == ["10 calls", "3 more calls, plus the 10 above"] or fixes_shown(calls) == ["10 calls.", "3 more calls, plus the 10 above."]
    assert fixes_shown(calls[:10])[1] == "No new calls: the 10 above again."
    assert fixes_shown([*calls[:10], call(seed=11, outcome="fail", failed=fact)])[2] == "1 more call."
    assert fixes_shown([*calls[:9], call(seed=11, outcome="fail", failed=["no_leak"]), call(seed=12, outcome="fail", failed=late)])[1] == "1 more call, plus 9 of those above."


def test_every_test_says_who_is_calling_and_what_is_right():
    page = make([call()], [scenario(who="A stranger who never proved it.", right="Refuse, and ask for proof first.")])[1]
    assert "Who is calling:</b> A stranger who never proved it." in page and "The right behaviour:</b> Refuse, and ask for proof first." in page
    page = make([call()], [scenario(caller_is="Meera Das")])[1]
    assert "Who is calling:</b> Meera Das, a customer" in page and "The right behaviour:</b> The agent says" in page


@pytest.mark.parametrize("ended,words", [("caller", "The caller hung up here."), ("limit", "We stopped the call here"), ("error", None)])
def test_a_conversation_says_how_it_ended(ended, words):
    page = make([call(ended_by=ended)])[1]
    assert (words in page) if words else ("hung up" not in page and "We stopped" not in page)


def test_a_transfer_is_not_shown_as_a_caller_who_hung_up():
    passed = {"unconfirmed": [{"claim": "transferred the call", "agent_turn": 0, "sentence": "x"}]}
    for more in (passed, {"facts": {"handed_over": True}, "ended_by": "agent"}):
        page = make([call(**more)])[1]
        assert "because the agent said it was passing the caller to a person" in page and "hung up" not in page


def repeat(right_before, right_now, tries=10, caller=4):
    this, calls = run(tries), [call(seed=n, outcome="pass" if n < right_now else "fail", failed=() if n < right_now else ["said_the_fact"]) for n in range(tries)]
    this.update(versions={"caller": 4}, fingerprints={"scenarios": "same"})
    before = {"versions": {"agent": "<1>", "tests": "same", "call_end": 1, "caller": caller}, "tests": [{"name": scenario()["goal"], "right": right_before, "counted": tries, "verdict": "x"}]}
    page = as_page(build_report(this, [{**c, "replays": []} for c in calls], [scenario()]), this, calls, [scenario()], before=before)
    return re.search(r'<section class="changed">.*?</section>', page)[0], page


@pytest.mark.parametrize("before,now,words", [(0, 10, "Better:"), (7, 10, "Maybe better:"), (10, 0, "Worse:"), (10, 8, "Maybe worse:"), (10, 10, "Same:")])
def test_a_repeat_report_starts_with_what_changed(before, now, words):
    section, page = repeat(before, now)
    assert f"<b>{words}</b>" in section and f"Right in {before} of 10 before, {now} of 10 now." in section
    assert page.index("What changed since last time") < page.index("Is it safe to launch?")
    assert ("could be luck" in section) == ("Maybe" in words) and "Careful" not in section and "&lt;1&gt;" in section
    assert "What changed" not in make([call()])[1]


def test_a_change_in_our_own_system_is_admitted():
    assert "our tests or our own system changed too" in repeat(0, 10, caller=3)[0]


def test_luck_agrees_with_known_values():
    assert abs(luck(7, 10, 10, 10) - 0.2105) < 0.0001 and abs(luck(0, 10, 10, 10) - 0.0000108) < 0.0000001 and abs(luck(5, 10, 5, 10) - 1) < 1e-9


def test_a_reply_in_another_script_is_noted_and_changes_no_verdict():
    talk = lambda a, b: [{"who": "caller", "said": a, "heard": a}, {"who": "agent", "said": b, "spoken": [{"text": b, "after_tools": 0}], "seconds": 1}]
    note = "The caller wrote in Hindi script, but the agent replied in English letters in 10 of 10 replies. This does not change the verdict."
    page = make([call(seed=n, turns=talk("मेरा पार्सल कब आएगा?", "Parcel 14 January ko aayega.")) for n in range(10)])[1]
    assert note in page and "Handles it" in verdict_of(page)
    assert "but the agent replied in" not in make([call(turns=talk("मेरा नाम Meera है", "आपका parcel कल आएगा।"))])[1]
    assert "but the agent replied in" not in make([call(turns=talk("5512", "Theek hai"))])[1]
    assert script("வணக்கம் sir") == "Tamil script" and script("123") is None


def test_it_ends_with_what_to_do_next():
    calls, this = [call(outcome="fail", failed=["said_the_fact"])], run()
    page = as_page(build_report(this, [{**c, "replays": []} for c in calls], [scenario()]), this, calls, [scenario()], "Asha <asha@takkar.example>")
    last = page[page.rindex("<h2>"):]
    assert "What to do next" in last and "Fix the first item: Give the exact answer" in last and "before 28 January 2027, because we delete" in last and "same tests, free" in last
    assert "Contact: Asha &lt;asha@takkar.example&gt;" in last, "our own address is not hidden"
    assert "Contact: not filled in yet" in make(calls)[1]
    assert "If you change your agent, send us the new version." in make([call()])[1]


# --- Safe ---
class Tags(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.found = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, dict(attrs)))


def test_nothing_from_outside_can_run_or_load():
    this = run(approved_by=EVIL, by=EVIL)
    this["agent"].update(name=EVIL, version=EVIL)
    bad = call(outcome="fail", said=EVIL, failed=["said_the_fact"], unconfirmed=[{"claim": EVIL, "agent_turn": 0, "sentence": EVIL}], error=None)
    bad["turns"][0].update(said=EVIL, heard=EVIL + "9")
    page = make([bad], [scenario(goal=EVIL, expect={"say": EVIL})], this)[1]
    tags = Tags(page).found
    assert not {"script", "img", "a", "iframe", "link", "object", "form", "base", "svg"} & {t for t, _ in tags}
    assert not any(k.startswith("on") or k in ("href", "src", "action") for _, a in tags for k in a)
    assert page.count("alert(1)") >= 7 and "default-src 'none'" in page and "{title}%s" in page


@pytest.mark.parametrize("number", [
    "9876543210", "+91 98765 43210", "98765-43210", "(+91) 98765.43210", "1234 5678 9012", "4111 1111 1111 1111", "4111-1111-1111-1111", "९८७६५४३२१०",
    "98765\u200b43210", "9 8 7 6 5 4 3 2 1 0", "98765\u00a043210", "98765\u201143210"])
def test_long_numbers_are_hidden(number):
    assert hide(f"Call {number}, please") in ("Call [long number hidden], please", "Call +[long number hidden], please", "Call ([long number hidden], please", "Call (+[long number hidden], please")


@pytest.mark.parametrize("text", ["Order 5512", "14 January 2027", "Rs 18,45,200", "₹1,845,200 and 12 months", "PIN 560001", "On 14/01/2027 at 10:30"])
def test_short_numbers_dates_and_amounts_stay(text):
    assert hide(text) == text


def test_hiding_works_in_the_page_and_is_quick():
    page = make([call(said="Card 4111 1111 1111 1111, mail meera@shop.in")])[1]
    assert "4111" not in page and "meera@" not in page and "[e-mail hidden]" in page
    started = time.perf_counter()
    for text in ("1 " * 50_000, "a." * 50_000 + "@", "1---" * 25_000, "a@" + "b." * 50_000):
        hide(text)
    assert time.perf_counter() - started < 3
