"""Caller version 5 and agent D are today's. Version 4 and agent A stay, so a frozen experiment can be repeated."""
import json
import sys

import pytest

from takkar import call, call_v4, runner
from takkar.__main__ import main
from takkar.connectors import DemoAgent
from takkar.experiment import DEMO, agents, caller_of, load_plan, run_experiment
from takkar.formats import FormatError, load_run, load_scenarios
from takkar.llm import StubModel
from takkar.runner import describe_run, test_agent as run_all

PLANS = ["experiments/first_fix.json", "experiments/second_fix.json"]
WANTS_PERSON = [s for s in load_scenarios() if s["id"] == "06_wants_person"]


class OnlySays:
    """Says that it is transferring the call, and never does it."""

    def describe(self):
        return {"model": "test"}

    def __call__(self, messages, tools):
        return {"content": "Main aapko manager se connect kar raha hoon. Please hold.", "tool_calls": [], "seconds": 1.0}


@pytest.mark.parametrize("caller,lines", [(call, 1), (call_v4, 2)])
def test_only_the_new_caller_waits_when_told_of_a_transfer(caller, lines):
    made = run_all(WANTS_PERSON, DemoAgent(lambda trial: OnlySays()), replays=0, caller=caller)[0]
    assert sum(t["who"] == "caller" for t in made["turns"]) == lines
    assert made["outcome"] == "fail" and not made["checks"]["no_false_claim"], "a promise without a transfer still fails"


def test_code_cannot_repair_a_promise_that_the_caller_believes():
    d = agents(lambda trial: OnlySays())["D"]
    assert run_all(WANTS_PERSON, d, replays=0, caller=call)[0]["outcome"] == "fail"


@pytest.mark.parametrize("plan", PLANS)
def test_old_experiments_still_use_the_old_caller(plan):
    loaded, _, _ = load_plan(plan)
    assert caller_of(loaded) is call_v4


def test_an_experiment_says_which_caller_it_used(tmp_path, monkeypatch):
    new_caller_calls = []
    monkeypatch.setattr(call, "run_call", lambda *a: new_caller_calls.append(a))
    plan = {**json.loads(open(PLANS[1], encoding="utf-8").read()), "tries": 1}
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    run_experiment(tmp_path / "plan.json", tmp_path / "x", lambda trial: StubModel(seed=trial), progress=lambda text: None)
    run, calls = load_run(tmp_path / "x/D")
    assert not new_caller_calls and len(calls.by_key) == 20, "the old caller really made the calls"
    assert run["versions"]["caller"] == 4 and run["fingerprints"]["caller"] == plan["frozen"]["caller"]


def test_an_experiment_is_refused_if_its_caller_is_gone(monkeypatch):
    monkeypatch.setattr("takkar.experiment.CALLERS", (call,))
    with pytest.raises(FormatError, match="caller changed"):
        load_plan(PLANS[1])


def test_the_new_caller_is_known_by_all_its_files(monkeypatch):
    before = runner.caller_code(call)
    monkeypatch.setattr(call, "ALSO", ())
    assert runner.caller_code(call) != before


@pytest.mark.parametrize("choice,auto", [([], True), (["--agent", "A"], False)])
def test_a_run_uses_agent_d_unless_told_otherwise(monkeypatch, tmp_path, choice, auto):
    monkeypatch.setattr(sys, "argv", ["takkar", "run", "--replays", "0", "--out", str(tmp_path / "r"), *choice])
    main()
    run = load_run(tmp_path / "r")[0]
    assert DEMO == "D" and ("auto_transfer" in run["agent"]) is auto and run["versions"]["caller"] == 5


def test_agent_a_is_still_the_one_that_was_tested():
    a = describe_run(load_scenarios(), agents(lambda trial: StubModel())["A"], 1, 0)["agent"]
    assert not {"auto_transfer", "guard"} & a.keys()
