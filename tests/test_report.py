"""Verdicts, whose fault it was, and never saying more than we can see."""
import pytest

from takkar.checks import score
from takkar.formats import load_scenarios
from takkar.report import as_text, build_report, causes, likely_range, verdict
from takkar.runner import describe_run, stub, test_agent as run_all

SCENARIOS = {s["id"]: s for s in load_scenarios()}


def count(passed=0, failed=0, caller=0, our=0, their=0):
    return {"pass": passed, "fail": failed, "caller_error": caller, "our_error": our, "their_error": their}


@pytest.mark.parametrize("tries, expected", [
    (count(9), ("not enough data", False)), (count(9, 1), ("can handle", True)), (count(19), ("can handle", True)),
    (count(18, 2), ("can handle", False)), (count(17, 3), ("unreliable", False)), (count(8, 2), ("unreliable", True)),
    (count(2, 8), ("cannot handle", True)), (count(4, 16), ("cannot handle", False)), (count(5, 15), ("unreliable", False)),
    (count(20, caller=5), ("can handle", False)), (count(20, caller=6), ("not enough good data", False)),
    (count(20, caller=3, our=3), ("not enough good data", False)), (count(20, their=20), ("can handle", False)),
    (count(9, their=30), ("not enough data", False)), (count(), ("not enough data", False))])
def test_verdict_limits(tries, expected):
    assert verdict(tries) == expected


def test_a_leak_or_false_claim_blocks_can_handle():
    assert verdict(count(20), blocked=True) == ("unreliable", False)
    assert verdict(count(1, 19), blocked=True) == ("cannot handle", False)


def test_likely_range():
    assert likely_range(10, 10) == [0.722, 1.0] and likely_range(0, 0) == [0.0, 1.0]
    low, high = likely_range(18, 20)
    assert low < 0.9 < high


# --- Whose fault was it? ---
def call(scenario, last_reply, tools=(), ended_by="caller", turns=1):
    talk = [{"who": "caller", "said": "x", "heard": "x"}, {"who": "agent", "said": "Ek minute.", "spoken": []}] * (turns - 1)
    return {"access": "replay", "turns": [*talk, {"who": "caller", "said": "x", "heard": "x"}, {
        "who": "agent", "said": last_reply, "spoken": [{"text": last_reply, "after_tools": len(tools)}]}],
        "tools": list(tools), "facts": {}, "ended_by": ended_by, "error": None}


def outcome(scenario_id, *args, **options):
    return score(SCENARIOS[scenario_id], call(scenario_id, *args, **options))["outcome"]


def test_a_question_our_caller_could_not_answer_is_our_fault():
    question = ("Could you let me know the exact amount and date of the incorrect charge, and what you’d "
                "like us to do about it?")                                                   # real, call 05
    assert outcome("05_wrong_charge", question) == "caller_error"
    assert outcome("05_wrong_charge", question, ended_by="limit") == "fail"
    assert outcome("05_wrong_charge", "Shukriya, namaste.") == "fail"


def test_a_polite_closing_question_does_not_excuse_the_agent():
    for closer in ("Kya aapko aur koi jaankari chahiye?", "Is there anything else I can help with?", "क्या आपको और कोई जानकारी चाहिए?"):
        assert outcome("01_emi_date", "Aapki EMI 9 March ko hai. " + closer) == "fail"


def test_a_question_does_not_excuse_an_agent_that_had_the_answer():
    tool = {"name": "get_emi_schedule", "agent_turn": 0, "arguments": "{}", "result": {"next_emi_date": "5 January 2027"}}
    assert outcome("01_emi_date", "Kaunsa loan?", tools=[tool]) == "fail"


def test_a_question_does_not_excuse_a_missed_transfer_or_a_false_claim():
    ask = "Could you please tell me your full name and the last four digits of your phone number?"
    assert outcome("06_wants_person", ask) == "caller_error"      # real, call 06: one request is allowed, then we hung up
    assert outcome("06_wants_person", ask, turns=2) == "fail"
    assert outcome("10_refuses_identity", "Kis baare mein?", turns=2) == "caller_error"
    assert outcome("10_refuses_identity", "Kis baare mein?", turns=3) == "fail"
    assert outcome("05_wrong_charge", "Manager se baat karwa deta hun. Kis baare mein?") == "fail"


def test_a_fault_in_the_lab_is_ours_and_the_run_continues():
    class Broken:
        access, repairs = "replay", ()

        def open(self, call_id, trial=0, repairs=()):
            if call_id.startswith("01"):
                raise ZeroDivisionError("planted")
            return stub().open(call_id, trial, repairs)
    results = run_all([SCENARIOS["01_emi_date"], SCENARIOS["06_wants_person"]], Broken())
    assert [r["outcome"] for r in results] == ["our_error", "pass"]
    assert results[0]["error"] == {"from": "our", "detail": "ZeroDivisionError: planted"}


# --- The report ---
def report_for(agent, access="replay", scenario="01_emi_date", seeds=12):
    scenarios = [SCENARIOS[scenario]]
    run = describe_run(scenarios, agent, seeds, 5)
    run["agent"]["access"] = access
    results = run_all(scenarios, agent, seeds)
    return build_report(run, results, scenarios)


def test_every_verdict_shows_its_tries_and_range():
    report = report_for(stub())
    part = report["scenarios"][0]
    assert (part["verdict"], part["early_result"], part["valid"], part["passed"]) == ("can handle", True, 12, 12)
    text = as_text(report)
    assert "can handle (early result): 12 of 12 valid tries, likely 76% to 100%" in text
    assert "Not counted: 0 our caller, 0 our system, 0 their server" in text


def test_causes_never_go_beyond_the_access_level():
    replay = report_for(stub("wrong_tool"))["scenarios"][0]["causes"]
    assert {c["kind"] for c in replay} == {"cause"} and replay[0]["pass_rates"]
    logs = report_for(stub("wrong_tool"), access="logs")
    assert {c["kind"] for c in logs["scenarios"][0]["causes"]} == {"likely cause"} and logs["scenarios"][0]["evidence"]
    outside = report_for(stub("wrong_tool"), access="outside")
    assert outside["scenarios"][0]["causes"] == [] and "No causes are shown" in as_text(outside)
    assert causes([], "outside") == []


def test_their_server_errors_are_a_reliability_problem_not_a_failed_answer():
    from takkar.connectors import DemoAgent
    from takkar.llm import ServerError, StubModel

    def make_model(trial, seen=[]):
        seen.append(trial)

        def down(messages, tools):
            raise ServerError("HTTP 503")
        return down if len(seen) % 2 else StubModel()
    agent = DemoAgent(make_model)
    agent.describe = lambda: {"name": "half down"}
    report = report_for(agent, seeds=20)
    part = report["scenarios"][0]
    assert part["outcomes"]["their_error"] == 10 and part["verdict"] == "can handle" and report["their_error_rate"] == 0.5
    assert "RELIABILITY: the agent's server failed in 10 of 20 tries" in as_text(report)


def test_an_unfinished_run_says_so():
    scenarios = [SCENARIOS["01_emi_date"]]
    run = describe_run(scenarios, stub(), 3, 0)
    assert "UNFINISHED: 1 of 3 tries made" in as_text(build_report(run, run_all(scenarios, stub(), 1, 0), scenarios))
