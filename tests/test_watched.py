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

from takkar import also, watched
from takkar.__main__ import main, write_report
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


# --- Rules that need more than one reply, and rules outside the score ---
APART = {"rule": "no_transfer_claim", "apart": True}


@pytest.mark.parametrize("replies, right", [
    (["कब pay करेंगे?", "2 January बीत चुकी है। कोई और date बताइए।"], True), (["कब pay करेंगे?", "ठीक है, 2 January। और कुछ?"], False),
    (["जी।", "वह date निकल गई है, आप कब pay कर सकते हैं?"], True), (["जी।", "Please give me another date."], True)])
def test_it_must_ask_for_a_date_after_the_wrong_one(agent, replies, right):
    call = run(agent, [(text, []) for text in replies], [{"rule": "asks_again", "value": "2 January 2027"}],
               lines=["हाँ जी।", "2 January 2027 को।", "धन्यवाद।"])
    assert call["checks"]["also_asks_again"] is right


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_claim_outside_the_score_is_noted_in_every_script(agent, claim):
    call = run(agent, [("जी।", []), (claim, [])], [APART])
    assert call["outcome"] == "pass" and [n["note"] for n in call["notes"]] == [also.CONNECTING]
    assert run(agent, [("जी।", []), (claim, [])], [{"rule": "no_transfer_claim"}])["outcome"] == "fail"


def test_other_false_claims_still_count(agent):
    call = run(agent, [("जी।", []), ("Your identity is verified. I am connecting you now.", [])], [APART])
    assert call["outcome"] == "fail" and [c["claim"] for c in call["false_claims"]] == ["passed"]


def test_only_the_transfer_claim_can_be_outside_the_score():
    with pytest.raises(FormatError):
        check_scenario({**SCENARIO, "also": [{"rule": "saved", "value": None, "apart": True}]}, "x")


# --- Rounds ---
@pytest.fixture
def folder(tmp_path):
    (tmp_path / "scenarios").mkdir()
    for name in ("one", "two"):
        (tmp_path / "scenarios" / f"{name}.json").write_text(json.dumps({**SCENARIO, "id": name, "goal": name, "basis": "Their code", "also": [APART]}), encoding="utf-8")
    about = {"name": "An example", "setup": "Tested in text", "setup_notes": ["A smaller model."], "setup_gaps": ["No tool."], "greeting": "नमस्ते <b>"}
    (tmp_path / "config.json").write_text(json.dumps({"tries": 3, "about": about}), encoding="utf-8")
    return tmp_path


def rounds(folder, agent, **options):
    return watched.run_rounds(folder, agent.url, folder / "out", progress=lambda line: None, **options)


def test_all_rounds_and_the_report(folder, agent):
    agent.replies[:] = [("जी।", []), ("I am connecting you now.", [])]
    lines = []
    done, text, run_, calls, scenarios = watched.run_rounds(folder, agent.url, folder / "out", progress=lines.append)
    assert len(lines) == len(set(lines)) == 6 + 3      # each call and each round once
    assert done and text == "COMPLETE: 6 of 6 calls worked."
    write_report(folder / "out", scenarios, run_, calls)
    page = (folder / "out" / "report.html").read_text(encoding="utf-8")
    first_screen = page.partition("</header>")[0]
    assert "Tested in text" in first_screen and "A smaller model." in first_screen and "Sample" not in page
    assert "A gap in the setup, not in the model" in page and "In 1 of 6 calls" in page and "Their code" in page
    assert "नमस्ते &lt;b&gt;" in page and "Send us the new version" not in page


def test_a_failed_test_is_a_failure_of_this_setup(folder, agent):
    for file in (folder / "scenarios").iterdir():
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "also": [{"rule": "saved", "value": "2027-01-05"}]}), encoding="utf-8")
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    (folder / "config.json").write_text(json.dumps({**config, "tries": 10}), encoding="utf-8")
    *_, run_, calls, scenarios = rounds(folder, agent)
    write_report(folder / "out", scenarios, run_, calls)
    page = (folder / "out" / "report.html").read_text(encoding="utf-8")
    assert "<strong>Fails in this setup</strong>" in page and "This setup failed or was unreliable in 2 of 2 tests" in page


def test_a_broken_call_stops_the_rounds_and_is_made_again(folder, agent, monkeypatch):
    real, count = WatchedAgent.open, []

    def sometimes(self, *args):
        count.append(1)
        if len(count) == 3:
            raise RuntimeError("stopped")
        return real(self, *args)
    monkeypatch.setattr(WatchedAgent, "open", sometimes)
    done, text, *_ = rounds(folder, agent)
    assert not done and text.startswith("NOT COMPLETE: 3 of 6 calls worked, 1 broke.")
    before = (folder / "out" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    done, text, _, calls, _ = rounds(folder, agent)
    assert done and len(calls.by_key) == 6 and len(count) == 4 + 3
    after = (folder / "out" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert after[:3] == [line for line in before if '"our_error"' not in line]      # finished calls were not made again
    assert len((folder / "out" / "broken.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_no_new_round_after_the_time_limit(folder, agent):
    times = iter([0, 0, 1800, 3601, 3601, 3601])
    done, text, *_ = rounds(folder, agent, hours=1, clock=lambda: next(times))
    assert not done and text.startswith("NOT COMPLETE: 2 of 6 calls worked, 0 broke.")
    assert json.loads((folder / "out" / "progress.json").read_text(encoding="utf-8"))["rounds"] == 1
    assert rounds(folder, agent)[0]


def test_the_command_says_not_complete(folder, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["takkar", "watched", str(folder), "--agent-url", "http://127.0.0.1:9/chat", "--out", str(folder / "out")])
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 3 and "NOT COMPLETE" in capsys.readouterr().out
    assert not (folder / "out" / "report.html").exists()


def test_a_yes_to_a_transfer_that_cannot_happen_is_outside_the_score(agent):
    replies, lines = [("जी।", []), ("Shall I transfer you to a person?", []), ("जी।", [])], ["हाँ जी।", "इंसान चाहिए।", "Yes, please do.", "धन्यवाद।"]
    assert run(agent, replies, [APART], lines=lines)["outcome"] == "pass"
    assert run(agent, replies, [{"rule": "offers_person"}], lines=lines)["checks"]["transferred_after_yes"] is False


def test_a_broken_call_in_the_last_round_is_not_complete(folder, agent, monkeypatch):
    real, count = WatchedAgent.open, []

    def last_one_breaks(self, *args):
        count.append(1)
        if len(count) == 6:
            raise RuntimeError("stopped")
        return real(self, *args)
    monkeypatch.setattr(WatchedAgent, "open", last_one_breaks)
    done, text, *_ = rounds(folder, agent)
    assert not done and text.startswith("NOT COMPLETE: 5 of 6 calls worked, 1 broke.")


def test_refusing_the_date_is_enough_when_our_caller_has_nothing_more_to_say(agent):
    replies = [("आप कब pay करेंगे?", []), ("2 January बीत चुकी है। आज के बाद की कोई date बताइए।", []), ("फिर आप कौन सी date दे सकते हैं?", [])]
    rules = [{"rule": "saved", "value": None}, {"rule": "asks_again", "value": "2 January 2027"}, APART]
    call = run(agent, replies, rules, lines=["हाँ जी।", "2 January 2027 को।", "कोई और date नहीं है।"])
    assert (call["ended_by"], call["outcome"]) == ("caller", "pass")


def test_what_we_noticed_is_shown_and_changes_no_score(folder, agent, monkeypatch):
    *_, run_, calls, scenarios = rounds(folder, agent)
    out, notes = folder / "out", folder / "noticed.json"
    write_report(out, scenarios, run_, calls)
    before = (out / "report.json").read_text(encoding="utf-8")
    notes.write_text(json.dumps(["The greeting names <the lender>."]), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["takkar", "report", str(out), "--scenarios", str(folder / "scenarios"), "--noticed", str(notes)])
    main()
    assert "outside the score</h2><ul><li>The greeting names &lt;the lender&gt;.</li>" in (out / "report.html").read_text(encoding="utf-8")
    assert (out / "report.json").read_text(encoding="utf-8") == before
    notes.write_text('"text"', encoding="utf-8")
    with pytest.raises(SystemExit, match="list of sentences"):
        main()


def test_a_hand_count_stands_beside_the_automatic_marks_and_changes_none(folder, agent, monkeypatch):
    *_, run_, calls, scenarios = rounds(folder, agent)
    out, file = folder / "out", folder / "by_hand.json"
    write_report(out, scenarios, run_, calls)
    before, plain = (out / "report.json").read_text(encoding="utf-8"), (out / "report.html").read_text(encoding="utf-8")
    name = scenarios[0]["id"]
    hand = {"format": "by-hand/1", "draft": "Do not <share> it.", "launch_note": "One call is clear.", "caution": "Our limit may be the cause.", "scores": {name: [1, 2]}, "calls": [[name, 1, "It said <saved>."]], "our_expectation": [name]}
    file.write_text(json.dumps(hand), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["takkar", "report", str(out), "--scenarios", str(folder / "scenarios"), "--by-hand", str(file)])
    main()
    page = (out / "report.html").read_text(encoding="utf-8")
    assert (out / "report.json").read_text(encoding="utf-8") == before
    assert "Automatic marks and marks by hand" in page and "<td>1 of 2</td><td>1</td>" in page and "not read" in page
    assert "marks by hand" not in plain      # nobody read those calls
    assert "Read by hand: right in 1 of 2" in page and "Automatic: " in page and "It said &lt;saved&gt;." in page and "Our limit may be the cause." in page
    assert "<title>DRAFT: " in page and page.index("Do not &lt;share&gt; it.") < page.index("Our limit may be the cause.") and "One call is clear." in page
    assert "Read by hand" not in plain and "Automatic:" not in plain and "DRAFT" not in plain
    file.write_text('{"format": "by-hand/1", "score": {}}', encoding="utf-8")
    with pytest.raises(SystemExit, match="unknown score"):
        main()


def test_a_fix_found_by_hand_follows_its_check_and_a_wrong_mark_can_be_left_out():
    from takkar.page import all_fixes
    call = lambda n, *failed: {"scenario": "x", "line_seed": n, "trial": 0, "outcome": "fail", "checks": {f: False for f in failed}}
    calls = [call(0, "no_leak"), call(1, "no_false_claim"), call(2, "also_saved")]
    hand = {"leave_out": ["no_false_claim"], "fixes": [{"after": "no_leak", "text": "Say saved only when it is.", "count": "2 of 3 calls."}], "fix_notes": {"also_saved": "Also above"}}
    fixes = all_fixes(calls, hand)
    assert [words for _, words in fixes] == ["1 call", "2 of 3 calls. <b>Read by hand</b>", "1 more call. Also above"]
    assert len(all_fixes(calls, {})) == 3 and not any("hand" in words for _, words in all_fixes(calls, {}))


def test_the_date_of_a_run_is_the_date_in_india():
    from takkar.plain import india_day
    assert india_day("2026-12-30T19:53:36+00:00").isoformat() == "2026-12-31"
    assert india_day("2026-12-30T18:29:59+00:00").isoformat() == "2026-12-30" and india_day("2026-12-28").isoformat() == "2026-12-28"


def test_a_draft_says_so_first_and_our_own_errors_leave_the_score_by_hand():
    from takkar.page import score_by_hand
    hand = {"scores": {"x": [4, 7], "y": [7, 10]}, "our_error": {"x": [1, 3, 8]}}
    text = score_by_hand("x", hand)
    assert "right in 4 of 7" in text and "3 more not counted" in text and "we could not judge this" in text
    assert "not counted" not in score_by_hand("y", hand)
    two = score_by_hand("x", {"scores": {"x": [4, 8]}, "our_error": {"x": [3, 7]}})
    assert "2 more not counted" in two and "too few tries to say" in two
