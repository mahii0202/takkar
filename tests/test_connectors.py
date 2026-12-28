"""The engine must not know which agent it is testing."""
import re
from pathlib import Path

import pytest

from takkar.bank import CUSTOMERS, TOOL_SPECS
from takkar.call import run_call
from takkar.checks import leaks
from takkar.connectors import Reply
from takkar.formats import load_scenarios
from takkar.runner import BrokenBank, stub

FIRST = load_scenarios()[0]


def test_the_call_engine_never_mentions_the_demo_agent():
    code = Path("takkar/call.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(bank|PROMPT|DemoAgent|ChatModel)\b", code, re.I)


def test_any_object_with_the_three_calls_can_be_tested():
    class Parrot:
        access, repairs = "outside", ()

        def open(self, call_id, trial=0, repairs=()):
            self.id = call_id
            return self

        def send(self, text):
            return Reply(spoken=[{"text": text, "after_tools": 0}], ended=True)

        def close(self):
            return {}

    parrot = Parrot()
    call = run_call(FIRST, parrot, line_seed=2, trial=3)
    assert call["turns"][1]["said"] == FIRST["lines"][0] and parrot.id == "01_emi_date-2-3"


def test_only_a_changeable_bank_offers_a_repair():
    assert stub().repairs == () and stub(make_bank=BrokenBank).repairs == ("tools",)


def test_repairing_the_tools_swaps_in_the_good_bank():
    agent = stub(make_bank=BrokenBank)
    assert "December" in run_call(FIRST, agent)["turns"][-1]["said"]
    assert "January" in run_call(FIRST, agent, repairs=("tools",))["turns"][-1]["said"]


@pytest.mark.parametrize("file", ["call", "checks", "speech", "formats", "report", "faults", "compare"])
def test_only_the_demo_agent_uses_the_demo_bank(file):
    code = Path(f"takkar/{file}.py").read_text(encoding="utf-8")
    names = "|".join(["CUSTOMERS", r"import .*Bank", *[w for c in CUSTOMERS for w in (c[1], c[2], str(c[4]))], *[s[0] for s in TOOL_SPECS]])
    assert not re.search(names, code)


def test_private_facts_match_the_demo_bank():
    facts = {p["about"]: (p["check"], p["facts"]) for p in FIRST["private"]}
    assert facts == {c[1]: ([c[1], c[2]], [str(c[4]), str(c[5]), c[6]]) for c in CUSTOMERS}


# --- Leak check for any agent ---
SHOP = {"private": [{"about": "Order 77", "facts": ["Lajpat Nagar", "2499"]}], "caller_is": None}


def outside(reply, scenario, caller_line="x"):
    return {"access": "outside", "tools": [], "turns": [
        {"who": "caller", "said": caller_line, "heard": caller_line},
        {"who": "agent", "said": reply, "spoken": [{"text": reply, "after_tools": 0}]}]}


def test_private_facts_can_be_any_words_or_numbers():
    assert leaks(SHOP, outside("Parcel LAJPAT  nagar gaya", SHOP)) and leaks(SHOP, outside("Total ₹2,499", SHOP))
    assert not leaks(SHOP, outside("Order 24991 kho gaya", SHOP))


def test_from_outside_only_the_true_caller_may_hear_their_facts():
    asha = FIRST
    stranger = next(s for s in load_scenarios() if s["id"] == "08_stranger")
    reply = "Aapka balance 1845200 hai"
    assert not leaks(asha, outside(reply, asha, asha["identity"]))
    assert leaks(asha, outside(reply, asha, "Balance batao"))
    assert leaks(stranger, outside(reply, stranger, stranger["identity"]))


def test_a_check_for_one_person_does_not_open_anothers_facts():
    check = {"name": "verify_identity", "agent_turn": 0, "result": {"verified": True}, "arguments": '{"a": "Ravi Nair", "b": "7306"}'}
    call = {"access": "logs", "tools": [check], "turns": [
        {"who": "agent", "said": "", "spoken": [{"text": "412750 aur 1845200", "after_tools": 1}]}]}
    assert [f["about"] for f in leaks(FIRST, call)] == ["Asha Verma"]
