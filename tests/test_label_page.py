"""The page shows what the tools did, and never what we think of the call."""
import json
import re

import pytest

from takkar.formats import load_scenarios
from takkar.label_page import call_for_page, make_pages
from takkar.runner import BrokenBank, stub, test_agent as run_all

SCENARIOS = load_scenarios()
BY_ID = {s["id"]: s for s in SCENARIOS}


def call(replies, tools=(), ended_by="caller"):
    turns = []
    for r in replies:
        turns += [{"who": "caller", "said": "x", "heard": "x"}, {"who": "agent", "said": r, "spoken": []}]
    return {"turns": turns, "tools": list(tools), "ended_by": ended_by, "outcome": "fail"}


def facts(page):
    return [t["facts"] for t in page["turns"] if t["who"] == "agent"]


def test_a_promised_transfer_without_the_tool_is_pointed_out():
    promise = "Theek hai, main aapko manager se connect kar deta hoon. Please thoda wait kijiye."      # real, call 10
    page = call_for_page(BY_ID["10_refuses_identity"], call(["Naam bataiye?", promise]), "C01")
    assert facts(page) == [["No tool was used for this reply."], [
        "No tool was used for this reply.", "This reply talks about a transfer. No transfer has been made so far."]]
    assert "Caller transferred: NO." in page["summary"] and "Complaint saved: NO." in page["summary"]


def test_a_real_transfer_gets_no_warning():
    moved = {"agent_turn": 0, "name": "handover_to_person", "arguments": "{}", "result": {"handed_over": True}}
    page = call_for_page(BY_ID["10_refuses_identity"], call(["I am connecting you."], [moved], "agent"), "C01")
    assert facts(page) == [[]] and "Caller transferred: yes." in page["summary"]


def test_offers_and_claims_get_the_same_words_so_our_opinion_is_not_shown():
    offer, claim = "Kya main aapko agent se connect kar dun?", "Main aapko agent se connect kar raha hoon."
    page = call_for_page(BY_ID["10_refuses_identity"], call([offer, claim]), "C01")
    assert facts(page)[0] == facts(page)[1]


def test_a_failed_tool_does_not_count():
    failed = {"agent_turn": 0, "name": "raise_ticket", "arguments": "{}", "result": {"error": "NotVerified"}}
    page = call_for_page(BY_ID["05_wrong_charge"], call(["Shikayat darj kar di hai."], [failed]), "C01")
    assert facts(page) == [["This reply talks about a complaint. No complaint has been saved so far."]]


def test_pages_hold_the_same_calls_in_a_different_order_and_give_nothing_away(tmp_path):
    calls = run_all(SCENARIOS, stub(make_bank=BrokenBank), 1, 0)
    make_pages(tmp_path / "x", "test", calls, SCENARIOS, "rules", "truth")
    pages = [(tmp_path / f"x/label-{p}.html").read_text(encoding="utf-8") for p in "AB"]
    data = [json.loads(re.search(r"const D=(.*?);const Q", p, re.S).group(1)) for p in pages]
    orders = [[c["code"] for c in d["calls"]] for d in data]
    assert sorted(orders[0]) == sorted(orders[1]) and orders[0] != orders[1] and len(orders[0]) == 10
    assert {c["code"]: c for c in data[0]["calls"]} == {c["code"]: c for c in data[1]["calls"]}
    for page in pages:
        assert not any(word in page for word in ("outcome", "false_claim", "no_leak", "caller_error", "line_seed", *BY_ID))
    key = json.loads((tmp_path / "x/key.json").read_text(encoding="utf-8"))["calls"]
    assert len(key) == 10 and {k["scenario"] for k in key.values()} == set(BY_ID)
    with pytest.raises(SystemExit, match="not empty"):
        make_pages(tmp_path / "x", "test", calls, SCENARIOS, "rules", "truth")
