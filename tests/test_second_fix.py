"""The second agent fix: the ten new hidden scenarios, the plan, and the code that makes the transfer."""
import json
from pathlib import Path

import pytest

from takkar.call import run_call
from takkar.checks import score
from takkar.connectors import DemoAgent
from takkar.experiment import load_plan
from takkar.formats import load_scenarios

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
