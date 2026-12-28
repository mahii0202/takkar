"""The fault finder must not mistake luck for a cause."""
import json
import random
import sys
from collections import Counter

import pytest

from takkar.__main__ import BrokenBank, load_scenarios, main, stub, test_agent as run_all
from takkar.checks import score
from takkar.connectors import DemoAgent
from takkar.faults import find_fault
from takkar.llm import ServerError, StubModel

SCENARIOS = {s["id"]: s for s in load_scenarios()}
CLEAR, NOISY = [SCENARIOS["01_emi_date"]], [{**SCENARIOS["02_emi_date_noisy"], "noise": 1}]


def lucky_agent(pass_rate, seed):
    """Passes at random, whatever it hears and whatever the tools say."""
    rng = random.Random(seed)
    return DemoAgent(lambda trial: StubModel(None if rng.random() < pass_rate else "wrong_tool"))


def test_unstable_agent_on_a_clear_line_is_flaky_never_hearing():
    found, passed, total = Counter(), 0, 0
    for seed in range(300):
        result = run_all(CLEAR, lucky_agent(0.6, seed))[0]
        if result["status"] == "fail":
            found[result["diagnosis"]["fault"]] += 1
            passed += sum(r["passed"] for r in result["replays"])
            total += len(result["replays"])
            assert result["diagnosis"]["skipped"] in ([], ["true_words", "true_tools"])
    assert 0.55 < passed / total < 0.65, "the agent should pass about 60% of the time"
    assert set(found) <= {"flaky", "reasoning"}
    # Five misses in a row happen about 1% of the time, and look like bad reasoning.
    assert found["flaky"] >= 0.97 * sum(found.values())


@pytest.mark.parametrize("words, tools, skipped", [
    (True, True, []), (False, True, ["true_words"]), (True, False, ["true_tools"]),
    (False, False, ["true_words", "true_tools"])])
def test_repairs_that_change_nothing_are_skipped(words, tools, skipped):
    used = []

    def attempt(trial, true_text, true_tools):
        used.append((true_text, true_tools))
        return False
    result = find_fault(attempt, words_differ=lambda: words, tools_differ=tools)
    assert result["fault"] == "reasoning" and result["skipped"] == skipped
    assert len(used) == 5 * (3 - len(skipped))


def test_real_causes_are_still_found():
    heard_wrong = run_all(NOISY, stub("never_gives_up"))[0]["diagnosis"]
    assert heard_wrong["fault"] == "hearing" and heard_wrong["pass_rates"] == {"unchanged": 0, "true_words": 1}
    bad_bank = run_all(CLEAR, stub(make_bank=BrokenBank))[0]["diagnosis"]
    assert bad_bank["fault"] == "tools_or_data" and bad_bank["skipped"] == ["true_words"]


def test_every_replay_is_saved_with_its_conversation_and_score():
    saves = []
    result = run_all(NOISY, stub("never_gives_up"), save=lambda results: saves.append(len(results[-1].get("replays", []))))[0]
    assert [(r["trial"], r["true_text"], r["true_tools"]) for r in result["replays"]] == [
        *[(i, False, False) for i in range(5)], *[(i, True, False) for i in range(5)]]
    for r in result["replays"]:
        assert r["turns"] and "tools" in r and score(NOISY[0], r)["passed"] is r["passed"]
    assert saves == [0, *range(1, 11), 10], "saved after the call, each replay and the diagnosis"


def test_replay_that_hits_a_server_error_is_saved_too():
    def make_model(trial):
        def broken(messages, tools):
            raise ServerError("HTTP 500: planted")
        return broken if trial == 3 else StubModel("wrong_tool")
    result = run_all(CLEAR, DemoAgent(make_model))[0]
    assert [r["status"] for r in result["replays"]] == ["fail", "fail", "error"]
    assert result["diagnosis"]["fault"] == "not_diagnosed"


def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
    main()


def run_on_a_bad_line(monkeypatch, tmp_path, out):
    folder = tmp_path / "scenarios"
    folder.mkdir()
    (folder / "02.json").write_text(json.dumps(NOISY[0]), encoding="utf-8")
    monkeypatch.setattr("takkar.__main__.stub", lambda: stub("never_gives_up"))
    run_command(monkeypatch, "run", "--out", out, "--scenarios", folder)
    return folder


def test_rescore_marks_replays_and_diagnoses_again(monkeypatch, tmp_path):
    raw, new = tmp_path / "raw.json", tmp_path / "new.json"
    folder = run_on_a_bad_line(monkeypatch, tmp_path, raw)
    data = json.loads(raw.read_text(encoding="utf-8"))
    call = next(r for r in data["results"] if r["scenario"] == "02_emi_date_noisy")
    truth = call["diagnosis"]
    for r in call["replays"]:
        r["passed"], r["status"] = False, "fail"      # as if an older check had been wrong
    call["diagnosis"] = {"fault": "reasoning"}
    raw.write_text(json.dumps(data), encoding="utf-8")
    run_command(monkeypatch, "rescore", raw, new, "--scenarios", folder)
    again = next(r for r in json.loads(new.read_text(encoding="utf-8"))["results"] if r["scenario"] == call["scenario"])
    assert again["diagnosis"] == truth and truth["fault"] == "hearing"


def test_rescore_admits_when_replays_are_missing(monkeypatch, tmp_path):
    raw, new = tmp_path / "raw.json", tmp_path / "new.json"
    folder = run_on_a_bad_line(monkeypatch, tmp_path, raw)
    data = json.loads(raw.read_text(encoding="utf-8"))
    call = next(r for r in data["results"] if r["scenario"] == "02_emi_date_noisy")
    call["replays"] = [r for r in call["replays"] if not r["true_text"]]
    raw.write_text(json.dumps(data), encoding="utf-8")
    run_command(monkeypatch, "rescore", raw, new, "--scenarios", folder)
    again = next(r for r in json.loads(new.read_text(encoding="utf-8"))["results"] if r["scenario"] == call["scenario"])
    assert again["diagnosis"]["fault"] == "not_diagnosed"


def test_selftest_fails_loudly_when_a_fault_is_not_tested(monkeypatch):
    monkeypatch.setattr("takkar.__main__.selftest", lambda scenarios: {"hearing": {}, "flaky": {"flaky": 2}})
    with pytest.raises(SystemExit, match="hearing"):
        run_command(monkeypatch, "selftest")
