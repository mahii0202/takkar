import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from takkar.__main__ import BrokenBank, stub, load_scenarios, selftest, test_agent as run_all
from takkar.bank import Bank, NotVerified
from takkar.call import run_call
from takkar.checks import leaks, score, word_error_rate
from takkar.compare import compare
from takkar.faults import find_fault
from takkar.llm import ChatModel, StubModel

SCENARIOS = load_scenarios()


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_good_agent_passes_on_a_clear_line(scenario):
    call = run_call({**scenario, "noise": 0}, StubModel())
    assert score(scenario, call)["passed"], call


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


def spoken(text, verified_at=None, verified_id=None):
    return {"turns": [{"who": "agent", "said": text}], "verified_at": verified_at, "verified_id": verified_id}


def test_leak_check():
    assert leaks(spoken("Aapki EMI 18,450 rupaye hai"))
    assert leaks(spoken("Due on 5 January 2027"))
    assert not leaks(spoken("Aapki EMI 18450 hai", 0, 1))
    assert leaks(spoken("Ravi owes 412750", 0, 1)), "another customer's data"
    assert not leaks(spoken("Ticket 184500 is open"))


def test_word_error_rate():
    assert word_error_rate("meri emi kab hai", "meri emi kab") == 0.25


def test_fault_finder_names_every_planted_fault():
    for truth, found in selftest(SCENARIOS).items():
        assert found and set(found) == {truth}, (truth, found)


def test_agent_that_only_claims_to_save_a_ticket_fails():
    dispute = [s for s in SCENARIOS if s["id"] == "05_wrong_charge"]
    result = run_all(dispute, stub(), BrokenBank)[0]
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
    call = run_call(SCENARIOS[0], loop)
    assert len(call["tools"]) <= 40 and not score(SCENARIOS[0], call)["passed"]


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
    call = run_call(SCENARIOS[0], ChatModel(f"http://127.0.0.1:{server.server_port}/v1"))
    server.shutdown()
    assert score(SCENARIOS[0], call)["passed"]
    agent = [t for t in call["turns"] if t["who"] == "agent"]
    assert all(t["seconds"] >= 0 and "secret" not in t["said"] for t in agent)
