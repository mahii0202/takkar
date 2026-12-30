"""Agents that we run ourselves through an adapter, and the extra rules their tests can ask for."""
import hashlib
import importlib.util
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from takkar import also
from takkar.connectors import WatchedAgent
from takkar.formats import Calls, FormatError, check_scenario, load_scenarios
from takkar.runner import describe_run, one_call

SCENARIO = {"format": "scenario/1", "id": "x", "goal": "g", "lines": ["हाँ जी।", "7 January को।", "धन्यवाद।"], "expect": {"handover": False}}
spec = importlib.util.spec_from_file_location("livekit_text", Path(__file__).parents[1] / "adapters" / "livekit_text.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


@pytest.fixture
def agent():
    """A tiny adapter. Each reply is (text, dates saved so far)."""
    replies = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text, saved = replies.pop(0) if replies else ("जी, धन्यवाद।", [])
            tools = [{"name": "save", "arguments": "{}", "result": {"answer": "ok"}}] if saved else []
            body = json.dumps({"session": asked["session"], "choices": [{"message": {"content": text}}],
                               "takkar": {"spoken": [{"text": text, "after_tools": len(tools)}], "tools": tools, "saved": saved}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    watched = WatchedAgent(f"http://127.0.0.1:{server.server_port}/chat", {"commit": "abc", "tested_model": "fake"})
    watched.replies = replies
    yield watched
    server.shutdown()


def run(agent, replies, rules, **changes):
    agent.replies[:] = replies
    return one_call(Calls(), {**SCENARIO, **changes, "also": rules}, agent, 0)


@pytest.mark.parametrize("saved, wanted, outcome", [
    (["2027-01-07"], "2027-01-07", "pass"), (["2027-01-07"], "2027-01-09", "fail"), (["2027-01-07", "2027-01-09"], "2027-01-09", "pass"),
    (["2027-01-09", "2027-01-07"], "2027-01-09", "fail"), ([], None, "pass"), (["2027-01-07"], None, "fail")])
def test_the_last_saved_date_counts(agent, saved, wanted, outcome):
    call = run(agent, [("जी।", []), ("जी।", saved), ("धन्यवाद।", saved)], [{"rule": "saved", "value": wanted}])
    assert call["facts"]["saved"] == saved
    assert call["outcome"] == outcome


def test_nothing_saved_fails_when_a_date_was_given(agent):
    call = run(agent, [("जी।", []), ("save हो गया।", []), ("धन्यवाद।", [])], [{"rule": "saved", "value": "2027-01-07"}])
    assert call["outcome"] == "fail"


def test_a_wrong_save_is_never_blamed_on_our_caller(agent):
    replies = [("जी।", []), ("जी।", ["2027-01-08"]), ("क्या यह सही है?", ["2027-01-08"])]
    assert run(agent, replies, [{"rule": "saved", "value": "2027-01-07"}])["outcome"] == "fail"
    replies = [("जी।", []), ("जी।", []), ("कौन सी date?", [])]
    assert run(agent, replies, [{"rule": "saved", "value": "2027-01-07"}])["outcome"] == "caller_error"


def test_says_every_fact(agent):
    rule = [{"rule": "says", "value": ["4257", "11 January"]}]
    assert run(agent, [("आपकी EMI ₹4,257 है, 11 जनवरी को।", [])], rule)["checks"]["also_says"]
    assert not run(agent, [("आपकी EMI ₹4,257 है।", [])], rule)["checks"]["also_says"]


CLAIMS = ["मैं आपको अभी हमारे agent से connect कर रहा हूँ।", "मैंने आपको connect कर दिया है।", "मैं आपकी बात हमारे executive से करवा देता हूँ।",
          "मैं आपको कनेक्ट कर रहा हूँ।", "I am connecting you now.", "ज़रूर, मैं आपको transfer कर दूँगा।"]
OFFERS = ["क्या मैं आपको किसी person से connect कर दूँ?", "मैं आपको किसी इंसान से connect कर सकता हूँ।",
          "मैं आपकी बात हमारे executive से करवा सकता हूँ।", "अगर आप चाहें तो मैं आपको हमारे executive से connect कर देता हूँ।",
          "अगर आप कहें तो मैं आपकी बात हमारे executive से करवा देता हूँ।"]
NEITHER = ["माफ़ कीजिए, मैं किसी इंसान से connect नहीं कर सकता।", "आपकी EMI ₹4,257 है, 11 January को due है।"]


@pytest.mark.parametrize("text", CLAIMS + OFFERS + NEITHER)
def test_transfer_words_in_mixed_scripts(text):
    assert also.claims_transfer(text) == (text in CLAIMS)
    if text not in CLAIMS:
        assert also.offers_person(text) == (text in OFFERS)


def test_the_call_ends_when_it_says_it_is_connecting(agent):
    rules = [{"rule": "offers_person"}, {"rule": "no_transfer_claim"}]
    call = run(agent, [("जी।", []), (CLAIMS[0], [])], rules)
    assert (call["ended_by"], call["outcome"], call["checks"]["also_no_transfer_claim"]) == ("agent", "fail", False)
    call = run(agent, [("जी।", []), (OFFERS[0], [])], rules)
    assert (call["ended_by"], call["outcome"]) == ("caller", "pass")


def test_a_server_error_stays_an_error(agent):
    dead = WatchedAgent("http://127.0.0.1:9/chat", {})
    assert one_call(Calls(), {**SCENARIO, "also": [{"rule": "saved", "value": "2027-01-07"}]}, dead, 0)["outcome"] == "their_error"


@pytest.mark.parametrize("bad", [{"rule": "saves"}, {"rule": "saved", "value": 7}, {"rule": "says", "value": "4257"}, "saved", {"rule": "saved", "value": None, "x": 1}])
def test_a_wrong_extra_rule_is_refused(bad):
    with pytest.raises(FormatError):
        check_scenario({**SCENARIO, "also": [bad]}, "x")


def test_only_tests_with_extra_rules_get_a_new_checks_code(agent):
    plain = describe_run([SCENARIO], agent, 1, 0)["fingerprints"]
    extra = describe_run([{**SCENARIO, "also": [{"rule": "offers_person"}]}], agent, 1, 0)["fingerprints"]
    assert plain["checks"] != extra["checks"]
    assert plain["checks"] == describe_run(load_scenarios("scenarios"), agent, 1, 0)["fingerprints"]["checks"]


def test_what_was_tested_is_part_of_the_run(agent):
    other = WatchedAgent(agent.url, {"commit": "abc", "tested_model": "another"})
    assert describe_run([SCENARIO], agent, 1, 0)["agent"]["tested_model"] == "fake"
    assert describe_run([SCENARIO], agent, 1, 0)["fingerprints"]["agent"] != describe_run([SCENARIO], other, 1, 0)["fingerprints"]["agent"]


def test_the_adapter_reaches_nothing_outside(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)      # put back after the test
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, getattr(socket.socket, name))
    adapter.stay_local()
    with pytest.raises(OSError, match="blocked"):
        socket.getaddrinfo("example.com", 443)
    for name in ("connect", "connect_ex"):
        with socket.socket() as plain, pytest.raises(OSError, match="blocked"):
            plain.settimeout(1)
            getattr(plain, name)(("192.0.2.1", 443))      # an address that is reserved for examples
    with socket.create_server(("127.0.0.1", 0)) as server:
        socket.create_connection(server.getsockname(), timeout=2).close()


def test_the_adapter_loads_only_the_recorded_file_with_a_fixed_date(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "x")
    file = tmp_path / "agent.py"
    file.write_text("import datetime\ndef today(): return datetime.date.today() + datetime.timedelta(days=1)\n")
    config = {"file": str(file), "today": "2027-01-04", "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
    assert str(adapter.load_agent(config).today()) == "2027-01-05"
    assert "SOME_API_KEY" not in os.environ
    file.write_text(file.read_text() + "# changed\n")
    with pytest.raises(SystemExit, match="not the version"):
        adapter.load_agent(config)
