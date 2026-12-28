"""The engine must not know which agent it is testing."""
import re
from pathlib import Path

from takkar.__main__ import BrokenBank, load_scenarios, stub
from takkar.call import run_call
from takkar.connectors import Reply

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
            return Reply(spoken=[{"text": text, "verified_id": None}], ended=True)

        def close(self):
            return {"tickets": 0, "handed_over": False}

    parrot = Parrot()
    call = run_call(FIRST, parrot, line_seed=2, trial=3)
    assert call["turns"][1]["said"] == FIRST["lines"][0] and parrot.id == "01_emi_date-2-3"


def test_only_a_changeable_bank_offers_a_repair():
    assert stub().repairs == () and stub(make_bank=BrokenBank).repairs == ("tools",)


def test_repairing_the_tools_swaps_in_the_good_bank():
    agent = stub(make_bank=BrokenBank)
    assert "December" in run_call(FIRST, agent)["turns"][-1]["said"]
    assert "January" in run_call(FIRST, agent, repairs=("tools",))["turns"][-1]["said"]
