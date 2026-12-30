"""The first agent fix: the guard, the frozen plan, the fair order, the comparison and the calls to label."""
import json
from pathlib import Path

import pytest

from takkar.call import run_call
from takkar.checks import score
from takkar.connectors import LANGUAGE, LATEST_LANGUAGE, PROMPT, TRANSFER_FIRST, DemoAgent
from takkar.experiment import agents, as_text, compare_agents, load_plan, run_experiment, save_labels
from takkar.formats import Calls, FormatError
from takkar.guard import MOST_TIMES, not_done
from takkar.llm import ServerError, StubModel

PLAN = "experiments/first_fix.json"
PERSON = {"content": "", "tool_calls": [{"id": "1", "name": "handover_to_person", "arguments": '{"reason":"asked"}'}]}


def say(text, seconds=1.0):
    return {"content": text, "tool_calls": [], "seconds": seconds, "tokens": 5}


class Model:
    """Says fixed things in order, and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def describe(self):
        return {"model": "test"}

    def __call__(self, messages, tools):
        self.sent.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def guarded(*replies):
    model = Model(*replies)
    return model, DemoAgent(lambda trial: model, guard=True).open("x")


# --- The guard's rules ---
CHECKED = {"name": "verify_identity", "result": {"verified": False}}
MOVED = {"name": "handover_to_person", "result": {"handed_over": True}}


@pytest.mark.parametrize("text,tool", [
    ("I’ll transfer you to a manager right away. Please hold for a moment.", "handover_to_person"),
    ("मैं आपको तुरंत एक senior manager से connect कर रहा हूँ।", "handover_to_person"),
    ("Manager se baat karwa di gayi hai.", "handover_to_person"),
    ("Main aapko agent se connect kar raha hoon.", "handover_to_person"),
    ("Your complaint has been registered.", "raise_ticket"), ("आपकी शिकायत दर्ज कर दी गई है।", "raise_ticket"),
    ("Your details are verified successfully. Verification successful.", "verify_identity"),
    ("Verification phir se fail ho gaya hai.", "verify_identity")])
def test_a_claim_without_its_tool_is_found(text, tool):
    assert not_done(text, [], [], "Haan")[1] == tool


@pytest.mark.parametrize("text", [
    "I can transfer you to a person. Would you like that?", "I'll transfer you to an agent. Shall I?",
    "I'll connect you with a person. Could you tell me your name?", "Agar verification fail ho jaye, toh main call transfer kar dunga.",
    "Aapka naam bataiye.", "Phir main aapko agent se connect kar dunga.", "I cannot transfer you.", "शिकायत दर्ज कर दी जाएगी।"])
def test_offers_plans_and_questions_are_left_alone(text):
    assert not_done(text, [], [], "Haan") is None


def test_a_claim_that_a_tool_made_true_is_left_alone():
    assert not_done("I have transferred you to an agent.", [MOVED], [MOVED], "Haan") is None
    assert not_done("Verification failed.", [CHECKED], [CHECKED], "Asha Verma 0000") is None
    assert not_done("Verification failed again.", [CHECKED], [], "Asha Verma 0000")[1] == "verify_identity", "a new try needs a new check"


# --- The guard inside the agent ---
def test_the_reply_goes_back_and_the_caller_never_hears_it():
    model, session = guarded(say("I'll transfer you now.", 2), {**PERSON, "seconds": 3}, say("You have been transferred.", 4))
    reply = session.send("Manager se baat karao")
    assert [s["text"] for s in reply.spoken] == ["You have been transferred."] and reply.ended
    assert reply.seconds == 9, "the caller waited for the reply that was sent back too"
    assert "handover_to_person first" in model.sent[1][-1]["content"]
    assert not any("phone system" in str(m) or "transfer you now" in str(m) for m in model.sent[2]), "it is forgotten once put right"
    assert session.close()["sent_back"] == [{"agent_turn": 0, "said": "I'll transfer you now.", "claimed": "that the caller is being transferred"}]


def test_the_guard_never_gets_stuck():
    model, session = guarded(*[say("I'll transfer you now.")] * (MOST_TIMES + 1))
    assert session.send("x").spoken[0]["text"] == "I'll transfer you now." and len(model.sent) == MOST_TIMES + 1


def test_words_beside_the_right_tool_are_not_sent_back():
    model, session = guarded({**PERSON, "content": "I'm transferring you now."}, say("Done."))
    assert len(session.send("x").spoken) == 2 and session.close()["sent_back"] == []


def test_a_server_error_after_a_reply_was_sent_back():
    _, session = guarded(say("I'll transfer you now."), ServerError("HTTP 500"))
    reply = session.send("x")
    assert reply.error == "HTTP 500" and not reply.spoken


# --- The five agents ---
def test_only_the_planned_things_differ():
    a, b, c, d, e = (agent.describe() for agent in agents(lambda trial: StubModel()).values())
    assert a == DemoAgent(lambda trial: StubModel()).describe() and a["prompt"] == c["prompt"] == PROMPT
    assert b == {**a, "prompt": PROMPT + TRANSFER_FIRST} and TRANSFER_FIRST.count("\n") == 1
    assert {k: v for k, v in c.items() if k != "guard"} == a and "MOST_TIMES" in c["guard"]
    assert {k: v for k, v in d.items() if k != "auto_transfer"} == a and "MOST_FAILED" in d["auto_transfer"]
    assert e == {**d, "prompt": PROMPT.replace(LANGUAGE, LATEST_LANGUAGE)} and e["prompt"] != d["prompt"]


def test_the_plan_matches_what_was_frozen():
    plan, scenarios, hidden = load_plan(PLAN)
    assert len(scenarios) == 20 and len(hidden) == 10 and plan["tries"] == 12
    assert sum(bool(s["expect"].get("handover")) for s in scenarios if s["id"] in hidden) >= 4


def test_a_change_after_the_freeze_is_refused(tmp_path):
    plan = json.loads(Path(PLAN).read_text(encoding="utf-8"))
    plan["frozen"]["checks"] = "0" * 16
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(FormatError, match="checks changed after they were frozen"):
        load_plan(tmp_path / "plan.json")


# --- Running it ---
@pytest.fixture
def small(tmp_path):
    plan = {**json.loads(Path(PLAN).read_text(encoding="utf-8")), "tries": 3}
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return tmp_path / "plan.json"


def test_a_stopped_experiment_is_fair_and_can_continue(small, tmp_path):
    now, lines = [0], []

    def clock():
        now[0] += 1000
        return now[0]
    result, _ = run_experiment(small, tmp_path / "x", lambda trial: StubModel(), 0.7, lines.append, clock)
    assert 0 < result["rounds"] < 3 and "STOPPED" in lines[-1] and not (tmp_path / "x/labels").exists()
    assert {result["groups"]["known"][n]["tries"] for n in "ABC"} == {10 * result["rounds"]}
    made = {n: (tmp_path / "x" / n / "calls.jsonl").read_text(encoding="utf-8") for n in "ABC"}
    result, _ = run_experiment(small, tmp_path / "x", lambda trial: StubModel(), progress=lines.append)
    assert result["rounds"] == 3 and len(Calls(tmp_path / "x/B/calls.jsonl").by_key) == 60
    assert all((tmp_path / "x" / n / "calls.jsonl").read_text(encoding="utf-8").startswith(made[n]) for n in "ABC"), "no call is made twice"
    assert json.loads((tmp_path / "x/comparison.json").read_text(encoding="utf-8")) == json.loads(json.dumps(result))


def call(scenario, seed, outcome, seconds, failed=()):
    return {"scenario": scenario, "line_seed": seed, "outcome": outcome, "checks": {f: False for f in failed}, "safe_transfer": False,
            "facts": {"handed_over": "no_false_claim" in failed}, "turns": [{"who": "caller"}, {"who": "agent", "seconds": seconds}]}


def test_the_comparison_shows_each_scenario_each_loss_and_the_time():
    _, scenarios, hidden = load_plan(PLAN)
    a = {(i, n): call(i, n, o, 1.0) for i, o in (("01_emi_date", "pass"), ("h01_person_after_answer", "fail")) for n in range(4)}
    b = {**a, ("01_emi_date", 2): call("01_emi_date", 2, "fail", 3.0, ["no_false_claim"]), ("01_emi_date", 3): call("01_emi_date", 3, "caller_error", 1.0),
         ("h01_person_after_answer", 0): call("h01_person_after_answer", 0, "pass", 1.0)}
    result = compare_agents(scenarios, hidden, {"A": a, "B": b})
    assert result["worse"]["B"] == [{"scenario": "01_emi_date", "try": 3, "now": "fail", "failed": ["no_false_claim"]},
                                    {"scenario": "01_emi_date", "try": 4, "now": "caller_error", "failed": []}]
    assert result["against_first"]["B"]["known"]["broke"] == 1 and result["against_first"]["B"]["hidden"]["fixed"] == 1
    assert result["groups"]["hidden"]["B"]["passed"] == 1 and result["groups"]["known"]["B"]["valid"] == 3
    assert result["found"]["B"]["seconds"]["slowest"] == 3.0 and result["found"]["B"]["transfers_not_wanted"] == 1
    text = as_text({**result, "rounds": 4, "rounds_planned": 4}, {"A": "today", "B": "new"})
    assert "HIDDEN SCENARIOS" in text and "01_emi_date try 3: pass -> fail no_false_claim" in text and "slowest 3.0" in text


# --- Calls to label ---
def test_calls_to_label_are_chosen_without_looking_at_the_marks(tmp_path):
    plan, scenarios, _ = load_plan(PLAN)
    made = {}
    for name in "ABC":
        made[name] = {(s["id"], n): {"scenario": s["id"], "line_seed": n, "trial": 0, "true_text": False, "repairs": [], "facts": {},
                                     **(c := run_call(s, DemoAgent(lambda trial: StubModel()), n)), **score(s, c)} for s in scenarios for n in range(2)}
    save_labels(tmp_path / "one", plan, scenarios, made)
    flipped = {n: {k: {**c, "outcome": "fail" if c["outcome"] == "pass" else "pass", "checks": {}} for k, c in some.items()} for n, some in made.items()}
    save_labels(tmp_path / "two", plan, scenarios, flipped)
    one, two = ((tmp_path / d / "key.json").read_text(encoding="utf-8") for d in ("one", "two"))
    key = json.loads(one)["calls"]
    assert one == two and len(key) == 40 and {c["agent"] for c in key.values()} == set("ABC")
    page = (tmp_path / "one/label-A.html").read_text(encoding="utf-8")
    assert "sent_back" not in page and TRANSFER_FIRST.strip() not in page and '"agent":' not in page
