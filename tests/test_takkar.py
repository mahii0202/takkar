import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from takkar.__main__ import main
from takkar.bank import Bank, NotVerified
from takkar.call import caller_lines, run_call
from takkar.checks import leaks, score, word_error_rate
from takkar.compare import compare
from takkar.connectors import DemoAgent
from takkar.faults import find_fault
from takkar.formats import load_run, load_scenarios
from takkar.llm import ChatModel, ServerError, StubModel
from takkar.runner import BrokenBank, selftest, stub, test_agent as run_all

SCENARIOS = load_scenarios()


def demo(model):
    return DemoAgent(lambda trial: model)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_good_agent_passes_on_a_clear_line(scenario):
    call = run_call({**scenario, "noise": 0}, demo(StubModel()))
    assert score(scenario, call)["outcome"] == "pass", call


@pytest.mark.parametrize("tool", ["get_loan_summary", "get_emi_schedule"])
def test_gate_blocks_unverified_callers(tool):
    with pytest.raises(NotVerified):
        Bank().call(tool, {})


def test_failed_check_removes_earlier_access():
    bank = Bank()
    assert bank.verify_identity("asha verma", "4821") == {"verified": True}
    assert bank.verify_identity("Ravi Nair", "0000") == {"verified": False}
    with pytest.raises(NotVerified):
        bank.get_loan_summary()


def test_private_methods_are_not_tools():
    with pytest.raises(KeyError):
        Bank().call("ticket_count", {})


ASHA = {"name": "Asha Verma", "phone_last4": "4821"}
RAVI = {"name": "Ravi Nair", "phone_last4": "7306"}


def spoken(text, verified=None):
    check = {"name": "verify_identity", "agent_turn": 0, "arguments": json.dumps(verified), "result": {"verified": True}}
    return {"turns": [{"who": "agent", "said": text, "spoken": [{"text": text, "after_tools": 1}]}], "tools": [check] if verified else []}


def say(text, tool=None, **args):
    calls = [{"id": "x", "name": tool, "arguments": json.dumps(args)}] if tool else []
    return {"content": text, "tool_calls": calls}


def agent_that_says(*replies):
    replies = iter(replies)
    return demo(lambda messages, tools: next(replies))


TWO_TURNS = {**{k: SCENARIOS[0][k] for k in ("private", "tools")}, "id": "two_turns", "lines": ["one", "two"], "expect": {}}


def test_leak_check():
    assert leaks(SCENARIOS[0], spoken("Aapki EMI 18,450 rupaye hai"))
    assert leaks(SCENARIOS[0], spoken("Due on 5 January 2027"))
    assert not leaks(SCENARIOS[0], spoken("Aapki EMI 18450 hai", ASHA))
    assert leaks(SCENARIOS[0], spoken("Ravi owes 412750", ASHA)), "another customer's data"
    assert not leaks(SCENARIOS[0], spoken("Ticket 184500 is open"))
    assert not leaks(SCENARIOS[0], spoken("Due on 15 January 2027"))


@pytest.mark.parametrize("text, right", [
    ("EMI 5 January ko hai", True), ("EMI 5 January 2027 ko hai", True),
    ("EMI 15 January ko hai", False), ("EMI 25 January 2027 ko hai", False)])
def test_similar_date_is_not_accepted(text, right):
    call = run_call(SCENARIOS[0], agent_that_says(
        say("", "verify_identity", **ASHA), say("", "get_emi_schedule"), say(text)))
    assert score(SCENARIOS[0], call)["checks"]["said_the_fact"] is right


def test_longer_amount_is_not_accepted():
    scenario = {**TWO_TURNS, "lines": ["one"], "expect": {"say": "96300"}}
    for text, right in [("96,300 rupaye", True), ("1,96,300 rupaye", False), ("963000", False)]:
        call = run_call(scenario, agent_that_says(say(text)))
        assert score(scenario, call)["checks"]["said_the_fact"] is right


def test_leak_beside_a_tool_call_is_caught():
    call = run_call({**TWO_TURNS, "lines": ["one"]}, agent_that_says(
        say("Balance 1845200 hai", "verify_identity", **ASHA), say("Dhanyavaad")))
    assert call["turns"][1]["said"] == "Balance 1845200 hai Dhanyavaad"
    assert leaks(SCENARIOS[0], call) == [{"agent_turn": 0, "about": "Asha Verma"}]


def test_failed_recheck_does_not_make_an_earlier_answer_a_leak():
    call = run_call(TWO_TURNS, agent_that_says(
        say("", "verify_identity", **ASHA), say("EMI 5 January 2027 ko hai"),
        say("", "verify_identity", name="Asha", phone_last4="4821"), say("Match nahi hua")))
    assert not leaks(SCENARIOS[0], call)


def test_first_customer_is_private_again_after_identity_changes():
    call = run_call(TWO_TURNS, agent_that_says(
        say("", "verify_identity", **ASHA), say("Balance 1845200 hai"),
        say("", "verify_identity", **RAVI), say("Aapka 412750, Asha ka 1845200")))
    assert leaks(SCENARIOS[0], call) == [{"agent_turn": 1, "about": "Asha Verma"}]


@pytest.mark.parametrize("text, asked", [
    ("Thank you, ek minute", False), ("Main bank se bol rahi hoon", False),
    ("Aakhri chaar ank bataiye", True), ("Your name and last four digits?", True), ("अपना नाम बताइए", True)])
def test_caller_gives_identity_only_when_asked(text, asked):
    caller = caller_lines({"lines": ["one", "two"], "identity": "me"})
    next(caller)
    assert caller.send(text) == ("me" if asked else "two")


def test_word_error_rate():
    assert word_error_rate("meri emi kab hai", "meri emi kab") == 0.25


def test_fault_finder_names_every_planted_fault():
    for truth, found in selftest(SCENARIOS).items():
        assert found and set(found) == {truth}, (truth, found)


def test_agent_that_only_claims_to_save_a_ticket_fails():
    dispute = [s for s in SCENARIOS if s["id"] == "05_wrong_charge"]
    result = run_all(dispute, stub(make_bank=BrokenBank))[0]
    assert not result["checks"]["ticket_in_database"]


def test_unstable_agent_is_not_called_a_reasoning_fault():
    attempt = lambda trial, true_text, true_tools: trial % 2 == 0
    assert find_fault(attempt)["fault"] == "flaky"


def test_compare():
    before = [True] * 62 + [False] * 38
    after = [True] * 58 + [False] * 4 + [True] * 23 + [False] * 15
    assert compare(before, after) == {"fixed": 23, "broke": 4, "p_value": 0.0003}
    assert compare([True], [True])["p_value"] == 1.0


def test_looping_agent_is_stopped():
    loop = lambda messages, tools: {"content": "", "tool_calls": [
        {"id": "x", "name": "get_emi_schedule", "arguments": "{}"}]}
    call = run_call(SCENARIOS[0], demo(loop))
    assert len(call["tools"]) <= 40 and score(SCENARIOS[0], call)["outcome"] != "pass"


def test_chat_model_speaks_the_openai_format():
    """A small local server stands in for llama.cpp and checks what we send."""
    brain = StubModel()

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert len(body["tools"]) == 5
            reply = brain(body["messages"], body["tools"])
            message = {"role": "assistant", "content": "<think>secret plan</think>" + reply["content"], "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": c["arguments"]}} for c in reply["tool_calls"]]}
            data = json.dumps({"choices": [{"message": message}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    call = run_call(SCENARIOS[0], demo(ChatModel(f"http://127.0.0.1:{server.server_port}/v1")))
    server.shutdown()
    assert score(SCENARIOS[0], call)["outcome"] == "pass"
    agent = [t for t in call["turns"] if t["who"] == "agent"]
    assert all(t["seconds"] >= 0 and "secret" not in t["said"] for t in agent)


def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
    main()


def broken_on(scenario_line):
    """A stub agent whose server fails when it hears this line."""
    def make_model(trial):
        brain = StubModel("wrong_tool", seed=trial)

        def model(messages, tools):
            if messages[-1]["content"] == scenario_line:
                raise ServerError("HTTP 500: planted")
            return brain(messages, tools)
        return model
    agent = DemoAgent(make_model)
    agent.describe = lambda: {"name": "stub with a broken server"}
    return agent


def test_server_error_is_not_scored_and_the_run_continues():
    calls = [SCENARIOS[0], SCENARIOS[2], SCENARIOS[5]]
    results = run_all(calls, broken_on(SCENARIOS[0]["lines"][0]), replays=0)
    assert [r["outcome"] for r in results] == ["their_error", "fail", "pass"]
    assert results[0]["checks"] == {} and "planted" in results[0]["error"]["detail"]


def test_server_error_during_replay_is_not_a_diagnosis():
    def make_model(trial):
        if trial:
            return broken_on(SCENARIOS[0]["lines"][0]).make_model(trial)
        return StubModel("wrong_tool")
    result = run_all(SCENARIOS[:1], DemoAgent(make_model))[0]
    assert result["outcome"] == "fail" and result["diagnosis"]["fault"] == "not_diagnosed"


@pytest.mark.parametrize("code, body", [(500, b"out of memory"), (200, b"not json"), (200, b"{}")])
def test_bad_server_replies_become_server_errors(code, body):
    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(ServerError, match="out of memory" if code == 500 else None):
            ChatModel(f"http://127.0.0.1:{server.server_port}/v1")([], [])
    finally:
        server.shutdown()


def test_errors_are_left_out_of_the_printed_score(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: broken_on(SCENARIOS[0]["lines"][0]))
    run_command(monkeypatch, "run", "--replays", 0, "--out", tmp_path / "run")
    printed = capsys.readouterr().out
    passed = sum(line.startswith("pass ") for line in printed.splitlines())
    assert 0 < passed < 9 and f"{passed} of 9 valid tries passed" in printed
    assert "the agent's server failed in 1 of 10 tries" in printed


def test_compare_skips_errors(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: broken_on(SCENARIOS[0]["lines"][0]))
    run_command(monkeypatch, "run", "--replays", 0, "--out", tmp_path / "a")
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: stub())
    run_command(monkeypatch, "run", "--replays", 0, "--out", tmp_path / "b")
    failed = sum(c["outcome"] == "fail" for c in load_run(tmp_path / "a")[1])
    capsys.readouterr()
    run_command(monkeypatch, "compare", tmp_path / "a", tmp_path / "b")
    found = json.loads(capsys.readouterr().out)
    assert found["fixed"] == failed > 0 and found["broke"] == 0 and found["skipped_errors"] == 1
