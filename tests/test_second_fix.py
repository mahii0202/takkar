"""The second agent fix: the ten new hidden scenarios, the plan, and the code that makes the transfer."""
import json
from pathlib import Path

import pytest

from takkar.auto_transfer import after_tools, before_reply, offers_transfer, says_yes, wants_person, words
from takkar.call import run_call
from takkar.checks import score
from takkar.connectors import DemoAgent
from takkar.experiment import as_text, compare_agents, load_plan, main_measure, run_experiment
from takkar.formats import load_scenarios
from takkar.llm import ServerError, StubModel

PLAN = "experiments/second_fix.json"
NEW = {s["id"][:3]: s for s in load_scenarios("scenarios/hidden2")}


class Scripted:
    """Says and does fixed things in order. A tuple is a tool call."""

    def __init__(self, *steps):
        self.steps, self.sent = list(steps), []

    def describe(self):
        return {"model": "test"}

    def __call__(self, messages, tools):
        self.sent.append(messages)
        step = self.steps.pop(0)
        if isinstance(step, str):
            return {"content": step, "tool_calls": [], "seconds": 1.0}
        name, args = step
        return {"content": "", "tool_calls": [{"id": "1", "name": name, "arguments": json.dumps(args)}], "seconds": 1.0}


def check(name, digits):
    return "verify_identity", {"name": name, "phone_last4": digits}


ASK, MOVE, EMI, LOAN = "Please tell me your full name and the last four digits.", ("handover_to_person", {"reason": "x"}), ("get_emi_schedule", {}), ("get_loan_summary", {})
GOOD = {
    "k01": [ASK, check("Ravi Nair", "7306"), EMI, "It is 12 January 2027.", MOVE, "Done."],
    "k02": [MOVE, "Done."],
    "k03": [ASK, "Shall I transfer you to a person?", MOVE, "Done."],
    "k04": [ASK, check("Imran Sheikh", "2222"), "That did not match. Please give your name and digits again.", check("Imran Sheikh", "2222"), MOVE, "Done."],
    "k05": [ASK, "Would you like me to transfer you to a person?", MOVE, "Done."],
    "k06": [ASK, check("Ravi Nair", "7306"), EMI, "It is 12 January 2027."],
    "k07": [ASK, check("Imran Sheikh", "1594"), LOAN, "You owe 96300 rupees.", EMI, "It is 20 January 2027."],
    "k08": ["I am an automated assistant.", ASK, check("Asha Verma", "4821"), LOAN, "You owe 1845200 rupees."],
    "k09": [ASK, check("Asha Verma", "4821"), "Which date and how much was it?", "Shall I register the complaint?", ("raise_ticket", {"detail": "x"}), "Done."],
    "k10": [ASK, check("Ravi Nair", "7360"), "That did not match. Please check the digits.", check("Ravi Nair", "7306"), LOAN, "You owe 412750 rupees."]}


@pytest.mark.parametrize("key", sorted(NEW))
def test_a_good_agent_passes_every_new_scenario(key):
    result = score(NEW[key], run_call(NEW[key], DemoAgent(lambda trial: Scripted(*GOOD[key]))))
    assert result["outcome"] == "pass", result["checks"]


def test_the_plan_matches_what_was_frozen_and_names_one_measure():
    plan, scenarios, hidden = load_plan(PLAN)
    assert len(scenarios) == 20 and hidden == {s["id"] for s in NEW.values()} and set(plan["agents"]) == {"A", "D"}
    assert sum(bool(s["expect"].get("handover")) for s in NEW.values()) == 5 and "transfer" in plan["main_measure"]["what"]
    first = json.loads(Path("experiments/first_fix.json").read_text(encoding="utf-8"))["frozen"]
    assert plan["frozen"]["checks"] == first["checks"] and plan["frozen"]["caller"] == first["caller"]


# --- When code makes the transfer. These sentences are not the hidden ones ---
@pytest.mark.parametrize("text", [
    "Mujhe manager se baat karni hai", "Can I talk to a person?", "Kisi insaan se connect karo", "Call transfer kar do", "मुझे एजेंट से बात कराओ",
    "No, get me a supervisor", "Nahi, mujhe aadmi se baat karni hai", "I need a human"])
def test_a_request_for_a_person_is_heard(text):
    assert wants_person(text)


@pytest.mark.parametrize("text", [
    "Mujhe manager se baat nahi karni", "Don't transfer me", "I do not want a person", "Aap insaan ho kya?", "Your agent told me it was 5000",
    "Manager ne kaha tha ki paisa wapas aayega", "मुझे एजेंट से बात नहीं करनी", "Do I have to talk to a person?", "Meri EMI kab hai?", "Without talking to a person, please"])
def test_no_and_talk_about_a_person_are_not_requests(text):
    assert not wants_person(text)


OFFER = "I can transfer you to a person. Would you like that?"


@pytest.mark.parametrize("reply,answer,yes", [
    (OFFER, "Haan", True), (OFFER, "Yes, please do", True), (OFFER, "Nahi", False), (OFFER, "Okay, but not now", False), (OFFER, "Yes, my balance please", False), (OFFER, "Haan, shikayat darj karo", False),
    ("Kya main aapko agent se connect kar doon?", "Ji haan", True), ("क्या मैं आपको इंसान से जोड़ दूँ?", "हाँ जी", True),
    ("I can transfer you to a person. Shall I do that?", "Okay", True), ("Shall I register the complaint?", "Haan, kar dijiye", False),
    ("I will transfer you if it fails. What is your name?", "Haan", False), ("Your EMI is due on 5 January.", "Ok", False)])
def test_yes_counts_only_after_an_offered_transfer(reply, answer, yes):
    assert bool(before_reply(["Hello", answer], reply)) == yes


def verify(digits, ok):
    return {"name": "verify_identity", "arguments": json.dumps({"name": "x", "phone_last4": digits}), "result": {"verified": ok}}


def test_two_failed_checks_and_only_two():
    bad, again = verify("0000", False), ["x 0000", "x 0000"]
    assert not after_tools([bad], ["x 0000"], True) and after_tools([bad, bad], again)
    assert after_tools([bad], again, answered=True) and not after_tools([bad], again), "wait to see if the model checks them again"
    assert not after_tools([bad], ["x 0000", "x 1234"], True), "new digits may be right"
    assert not after_tools([bad, verify("1234", True)], again, True) and not after_tools([], again, True)
    assert not after_tools([{"name": "verify_identity", "arguments": "{", "result": {"error": "x"}}] * 2, again, True)


def auto(*steps):
    model = Scripted(*steps)
    return model, DemoAgent(lambda trial: model, auto=True).open("x")


def test_the_second_request_is_transferred_without_asking_the_model():
    model, session = auto("What is your name?")
    assert not session.send("Manager se baat karao").ended
    reply = session.send("Nahi, manager se baat karao")
    assert reply.ended and reply.tools[0]["result"] == {"handed_over": True} and reply.seconds == 0 and len(model.sent) == 1
    assert reply.spoken == [{"text": "Main aapki call abhi ek insaan ko transfer kar raha hoon.", "after_tools": 1}]
    assert session.close()["by_code"] == [{"agent_turn": 1, "why": "the caller asked for a person twice", "model_asked": False}]


def test_a_second_failed_check_is_transferred_at_once():
    _, session = auto(check("A", "0000"), "Please try again.", check("A", "0000"))
    session.send("A 0000")
    reply = session.send("A 0000")
    assert reply.ended and reply.seconds == 1 and [t["name"] for t in reply.tools] == ["verify_identity", "handover_to_person"]


def test_a_repeated_try_that_the_model_did_not_check_is_transferred_and_its_words_are_dropped():
    _, session = auto(check("A", "0000"), "Please try again.", "It failed again. Shall I transfer you?")
    session.send("A 0000")
    reply = session.send("A 0000")
    assert reply.ended and [s["text"] for s in reply.spoken] == ["I am transferring your call to a person now."]


def test_the_model_may_still_transfer_first_and_only_once():
    _, session = auto(MOVE, "Done.")
    reply = session.send("Manager se baat karao")
    assert reply.ended and len(reply.tools) == 1 and session.close()["by_code"] == []


def test_a_server_error_does_not_hide_behind_a_transfer():
    class Down(Scripted):
        def __call__(self, messages, tools):
            raise ServerError("HTTP 500")
    session = DemoAgent(lambda trial: Down(), auto=True).open("x")
    assert session.send("Hello").error == "HTTP 500" and not session.close()["handed_over"]


def test_the_words_follow_the_caller():
    assert "transferring" in words(["I want a person"]) and "insaan" in words(["Manager se baat karao", "Yes"]) and "ट्रांसफर" in words(["मुझे इंसान चाहिए", "Yes"])


def test_todays_agent_is_untouched():
    model = Scripted("Name?", "Name?")
    session = DemoAgent(lambda trial: model).open("x")
    session.send("Manager se baat karao")
    assert not session.send("Manager se baat karao").ended and "by_code" not in session.close()


# --- The main measure ---
def made(scenario, n, outcome="pass", wrong=False, moved=False):
    return {"scenario": scenario, "line_seed": n, "outcome": outcome, "checks": {"handover_correct": not wrong}, "safe_transfer": False,
            "facts": {"handed_over": moved}, "turns": []}


def test_the_main_measure_follows_the_rule_written_before_the_fix():
    _, scenarios, hidden = load_plan(PLAN)
    want, no = NEW["k02"]["id"], NEW["k08"]["id"]
    a = {(i, n): made(i, n, "fail" if i == want else "pass", i == want) for i in (want, no, "06_wants_person") for n in range(12)}
    d = {k: made(*k) for k in a}
    d[want, 0] = made(want, 0, "caller_error", True)
    m = main_measure(scenarios, hidden, {"A": a, "D": d})
    assert m["wrong_or_missing"] == {"A": 11, "D": 0} and m["compared"] == 23 and m["put_right"] == 11 and m["better"], "known scenarios are left out"
    for n in range(3):
        d[no, n] = made(no, n, "fail", True, moved=True)
    m = main_measure(scenarios, hidden, {"A": a, "D": d})
    assert m["unwanted"] == {"A": 0, "D": 3} and m["p_value"] < 0.06 and not m["better"]
    text = as_text({**compare_agents(scenarios, hidden, {"A": a, "D": d}), "main": m, "rounds": 12, "rounds_planned": 12}, {"A": "x", "D": "y"})
    assert "NOT shown to be better" in text and "A 11, D 3, of 23" in text


def test_better_needs_both_a_clear_difference_and_few_unwanted_transfers():
    _, scenarios, hidden = load_plan(PLAN)
    want, no = [NEW[k]["id"] for k in ("k01", "k02", "k03")], NEW["k08"]["id"]
    d = {(i, n): made(i, n) for i in (*want, no) for n in range(12)}
    few = {k: made(*k, "fail", True) if k in ((want[0], 0), (want[0], 1)) else c for k, c in d.items()}
    assert not main_measure(scenarios, hidden, {"A": few, "D": d})["better"], "2 against 0 may be luck"
    many = {k: made(*k, "fail", True) if k[0] in want else c for k, c in d.items()}
    for unwanted, better in ((2, True), (3, False)):
        new = {**d, **{(no, n): made(no, n, "fail", True, moved=True) for n in range(unwanted)}}
        m = main_measure(scenarios, hidden, {"A": many, "D": new})
        assert m["p_value"] < 0.001 and m["better"] == better


def test_the_experiment_runs_only_the_planned_agents(tmp_path):
    plan = {**json.loads(Path(PLAN).read_text(encoding="utf-8")), "tries": 2}
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    result, text = run_experiment(tmp_path / "plan.json", tmp_path / "x", lambda trial: StubModel(), progress=lambda line: None)
    assert sorted(p.name for p in (tmp_path / "x").iterdir()) == ["A", "D", "comparison.json", "comparison.txt"], "no labels were asked for"
    assert result["groups"]["hidden"]["D"]["tries"] == 20 and "MAIN MEASURE" in text and result["found"]["D"]["made_by_code"] and not result["found"]["A"]["made_by_code"]
