"""The fault finder must not mistake luck for a cause."""
import json
import random
import sys
from collections import Counter

import pytest

from takkar.__main__ import main
from takkar.connectors import DemoAgent
from takkar.faults import NotEnoughReplays, find_fault
from takkar.formats import Calls, load_run, load_scenarios
from takkar.llm import ServerError, StubModel
from takkar.runner import BrokenBank, stub, test_agent as run_all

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
        if result["outcome"] == "fail":
            found[result["diagnosis"]["fault"]] += 1
            passed += sum(r["outcome"] == "pass" for r in result["replays"])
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


def test_every_replay_is_saved_with_its_conversation_and_score(tmp_path):
    calls = Calls(tmp_path / "calls.jsonl")
    result = run_all(NOISY, stub("never_gives_up"), calls=calls)[0]
    assert [(r["trial"], r["true_text"]) for r in result["replays"]] == [
        *[(i, False) for i in range(1, 6)], *[(i, True) for i in range(1, 6)]]
    saved = list(Calls(tmp_path / "calls.jsonl"))
    assert len(saved) == 11 and all(c["turns"] and c["checks"] for c in saved)


def test_replay_that_hits_a_server_error_is_saved_too():
    def make_model(trial):
        def broken(messages, tools):
            raise ServerError("HTTP 500: planted")
        return broken if trial == 3 else StubModel("wrong_tool")
    result = run_all(CLEAR, DemoAgent(make_model))[0]
    assert [r["outcome"] for r in result["replays"]] == ["fail", "fail", "their_error"]
    assert result["diagnosis"]["fault"] == "not_diagnosed"


def test_replays_our_caller_broke_do_not_count():
    marks = iter([None, None, True, True, True])
    assert find_fault(lambda **_: next(marks))["pass_rates"] == {"unchanged": 1}
    marks = iter([None, None, None, True, True])
    with pytest.raises(NotEnoughReplays):
        find_fault(lambda **_: next(marks))


def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
    main()


def run_on_a_bad_line(monkeypatch, tmp_path, out):
    folder = tmp_path / "scenarios"
    folder.mkdir()
    (folder / "02.json").write_text(json.dumps(NOISY[0]), encoding="utf-8")
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: stub("never_gives_up"))
    run_command(monkeypatch, "run", "--out", out, "--scenarios", folder)
    return folder


def test_rescore_marks_replays_and_diagnoses_again(monkeypatch, tmp_path):
    raw, new = tmp_path / "raw", tmp_path / "new"
    folder = run_on_a_bad_line(monkeypatch, tmp_path, raw)
    file = raw / "calls.jsonl"
    before = file.read_text(encoding="utf-8")
    file.write_text(before.replace('"outcome": "pass"', '"outcome": "fail"'), encoding="utf-8")      # an older check was wrong
    wrong = file.read_bytes()
    run_command(monkeypatch, "rescore", raw, new, "--scenarios", folder)
    assert file.read_bytes() == wrong, "the raw run is never changed"
    assert (new / "calls.jsonl").read_text(encoding="utf-8") == before
    report = json.loads((new / "report.json").read_text(encoding="utf-8"))
    assert report["scenarios"][0]["causes"][0]["stage"] == "hearing"
    with pytest.raises(SystemExit, match="raw result"):
        run_command(monkeypatch, "rescore", raw, new, "--scenarios", folder)


def test_report_admits_when_replays_are_missing(monkeypatch, tmp_path):
    raw = tmp_path / "raw"
    folder = run_on_a_bad_line(monkeypatch, tmp_path, raw)
    lines = (raw / "calls.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
    (raw / "calls.jsonl").write_text("".join(x for x in lines if '"true_text": true' not in x), encoding="utf-8")
    run_command(monkeypatch, "report", raw, "--scenarios", folder)
    report = json.loads((raw / "report.json").read_text(encoding="utf-8"))
    assert report["scenarios"][0]["causes"][0]["stage"] == "not_diagnosed"


def test_selftest_fails_loudly_when_a_fault_is_not_tested(monkeypatch):
    monkeypatch.setattr("takkar.__main__.selftest", lambda scenarios: {"hearing": {}, "flaky": {"flaky": 2}})
    with pytest.raises(SystemExit, match="hearing"):
        run_command(monkeypatch, "selftest")
