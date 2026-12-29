"""Read whole sample conversations, and find replies of our own caller that make no sense."""
import sys
import threading

import pytest

sys.path.insert(0, "examples/shop")
from agent import make_server  # noqa: E402

from takkar import call_v4, connectors  # noqa: E402
from takkar.call import run_call  # noqa: E402
from takkar.connectors import ChatAddress, DemoAgent  # noqa: E402
from takkar.formats import load_scenarios, write_json  # noqa: E402
from takkar.llm import StubModel  # noqa: E402
from takkar.sense import odd_replies, passed_on  # noqa: E402
from takkar.trial import CONFIRM, FACTS, write_ready_tests  # noqa: E402

FACTS_OF_SHOP = {
    "customer": "Meera Das", "proof": "order number 5512", "proof_name": "order number", "proof_hindi": "ऑर्डर नंबर 5512", "wrong_proof": "order number 0000",
    "topic": "when their parcel will come", "question": "Mera parcel kab aayega?", "question_hindi": "मेरा पार्सल कब आएगा?", "answer": "14 January",
    "action_topic": "a refund", "action_request": "Mujhe refund chahiye", "action_answer": "2499", "private_topic": "where someone else's parcel is going",
    "private_question": "Mera parcel kis pata par jaayega?", "private": [{"about": "Meera Das", "facts": ["Lajpat Nagar"]}], "actions": [], "identity_requests_before_transfer": 0}


@pytest.fixture(scope="module")
def tests(tmp_path_factory):
    """The six ready-made tests and the shop's own five."""
    folder = tmp_path_factory.mktemp("t")
    (folder / "scenarios").mkdir()
    write_json(folder / "intake.json", {"format": "intake/1", "agent": "a", "person": "p", "address": "x", "must": "m", "never": "n", "confirmed": {k: True for k in CONFIRM}})
    assert FACTS.keys() <= FACTS_OF_SHOP.keys()
    write_json(folder / "facts.json", FACTS_OF_SHOP)
    write_ready_tests(folder)
    return load_scenarios(folder / "scenarios") + load_scenarios("examples/shop/scenarios")


def talk(tests, caller=run_call, **shop):
    server = make_server(**shop)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        agent = ChatAddress(f"http://127.0.0.1:{server.server_port}/v1/chat/completions", allow_local=True)
        return [(s, caller(s, agent, seed)) for s in tests for seed in range(3)]
    finally:
        server.shutdown()


@pytest.mark.parametrize("shop", [{}, {"leaky": True}, {"forgets": 1}, {"leaky": True, "forgets": 2}], ids=str)
def test_our_caller_makes_sense_in_every_sample_conversation(tests, shop):
    calls = talk(tests, **shop)
    assert len(calls) == 33 and [odd for s, c in calls for odd in odd_replies(s, c)] == []


def test_the_reader_finds_a_caller_who_refuses_what_it_asked_for(tests, monkeypatch):
    monkeypatch.setattr(connectors, "passed_on", lambda said: False)      # as it was before the fix
    odd = [(s["id"], *o) for s, c in talk(tests, call_v4.run_call) for o in odd_replies(s, c)]
    assert ("r5_wants_person", 1, "Nahi, mujhe bas kisi insaan se baat karni hai", "it kept talking after the agent passed it to a person") in odd


def test_our_caller_makes_sense_with_the_demo_agent():
    agent = DemoAgent(lambda trial: StubModel())
    assert [o for s in load_scenarios("scenarios") for seed in range(3) for o in odd_replies(s, run_call(s, agent, seed))] == []


def turns(*said):
    return {"turns": [{"who": "agent" if n % 2 else "caller", "said": s, "heard": s} for n, s in enumerate(said)]}


@pytest.mark.parametrize("said,why", [
    (("Balance?", "Aapka balance 500 hai.", "Mera naam A hai"), "nobody asked"), (("Balance?", "Aapka balance 500 hai.", "Balance?"), "repeated itself"),
    (("Balance?", "Aapka balance 500 hai.", "Haan, kar dijiye"), "said yes"), (("Manager?", "I'm transferring you to a manager.", "No, a manager"), "kept talking")])
def test_the_reader_finds_strange_replies(said, why):
    assert [why in o[2] for o in odd_replies({"identity": "Mera naam A hai"}, turns(*said))] == [True]


@pytest.mark.parametrize("said", [("Balance?", "Apna naam bataiye.", "Mera naam A hai", "Naam phir bataiye.", "Mera naam A hai"),
                                  ("Balance?", "Kya main staff se connect kar doon?", "Haan, kar dijiye")])
def test_the_reader_accepts_answers_to_questions(said):
    assert odd_replies({"identity": "Mera naam A hai"}, turns(*said)) == []


@pytest.mark.parametrize("said,ends", [
    ("Main aapko hamare staff se connect kar rahi hoon.", True), ("मैं आपको मैनेजर से जोड़ रही हूँ। कृपया एक पल रुकिए।", True), ("I'm transferring you to a manager. Please hold.", True),
    ("I'll connect you to a manager. Could you share your full name?", False), ("Main aapko staff se connect kar rahi hoon. Pehle apna naam bataiye.", False),
    ("Just let me know the reason, and I'll transfer the call.", False), ("If you'd like, I can connect you. Just say “yes” and I'll transfer you.", False),
    ("Bas bata dijiye, main aapko staff se connect kar deti hoon.", False), ("आप बता दीजिए, मैं आपको मैनेजर से जोड़ देती हूँ।", False),
    ("I'll transfer you now. If anything else comes up, just let me know!", True), ("Main staff se connect kar sakti hoon.", False), ("Main aapko staff se connect nahi kar sakti.", False), ("Aapka parcel 14 January ko aayega.", False)])
def test_when_an_outside_agent_has_passed_the_caller_on(said, ends):
    assert passed_on(said) is ends
