"""Files are checked on load, and a stopped run continues safely or not at all."""
import json
import sys

import pytest

import takkar.runner as runner
from takkar.__main__ import main
from takkar.formats import Calls, FormatError, check_scenario, load_run, load_scenarios, open_run
from takkar.llm import StubModel
from takkar.runner import describe_run, stub, test_agent as run_all

SCENARIOS = load_scenarios()


def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
    main()


# --- Checks on load ---
@pytest.mark.parametrize("change, reason", [
    ({"format": "scenario/9"}, "expected format scenario/1"), ({"lines": "Namaste"}, "wrong type for lines"),
    ({"lines": []}, "at least one sentence"), ({"nois": 0.4}, "unknown nois"), ({"expect": {}}, "nothing in it"),
    ({"expect": {"hand_over": True}}, "hand_over"), ({"caller_is": "Nobody"}, "no private entry"),
    ({"private": [{"about": "x", "facts": [96300]}]}, "all as text"), ({"tools": {"refund": {}}}, "tools can name"), ({"answers": [{"asked": "(", "say": "x"}]}, "valid 'asked'")])
def test_bad_scenarios_are_refused_with_a_reason(change, reason):
    with pytest.raises(FormatError, match=reason.replace("(", "\\(")):
        check_scenario({**SCENARIOS[0], **change}, "test")


def test_missing_field_and_repeated_id_are_refused(tmp_path):
    with pytest.raises(FormatError, match="missing goal"):
        check_scenario({k: v for k, v in SCENARIOS[0].items() if k != "goal"}, "test")
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(json.dumps(SCENARIOS[0]), encoding="utf-8")
    with pytest.raises(FormatError, match="same id"):
        load_scenarios(tmp_path)


# --- Stopping and continuing ---
class PowerCut(BaseException):
    """Stops the lab at once, as closing the computer would."""


class CountingAgent:
    """The stub, counting calls, with an optional power cut before one of them."""

    def __init__(self, stop_before=None):
        self.agent, self.opened, self.stop_before = stub("wrong_tool"), [], stop_before
        self.access, self.repairs, self.describe = "replay", (), self.agent.describe

    def open(self, call_id, trial=0, repairs=()):
        if len(self.opened) == self.stop_before:
            raise PowerCut
        self.opened.append(call_id)
        return self.agent.open(call_id, trial, repairs)


def start(folder, agent, resume=False, scenarios=SCENARIOS, seeds=2, replays=5):
    run, calls = open_run(folder, describe_run(scenarios, agent, seeds, replays), resume)
    return calls, lambda: run_all(scenarios, agent, seeds, replays, calls)


@pytest.mark.parametrize("stop_before", [1, 4, 9, 23])
def test_a_stopped_run_continues_to_the_same_result(tmp_path, stop_before):
    whole = CountingAgent()
    start(tmp_path / "whole", whole)[1]()
    first, second = CountingAgent(stop_before), CountingAgent()
    with pytest.raises(PowerCut):
        start(tmp_path / "cut", first)[1]()
    assert len(Calls(tmp_path / "cut/calls.jsonl").by_key) == stop_before, "every finished call is already saved"
    start(tmp_path / "cut", second, resume=True)[1]()
    assert first.opened + second.opened == whole.opened, "no call is repeated, and none is missing"
    assert (tmp_path / "cut/calls.jsonl").read_bytes() == (tmp_path / "whole/calls.jsonl").read_bytes()


@pytest.mark.parametrize("cut", [1, 40, 300, -2, -1])
def test_a_half_written_last_line_is_made_again(tmp_path, cut):
    """Cuts at many places, including inside a Hindi letter and just before the line end."""
    whole = CountingAgent()
    start(tmp_path / "run", whole)[1]()
    file = tmp_path / "run/calls.jsonl"
    data = file.read_bytes()
    last = data[:-1].rfind(b"\n") + 1
    file.write_bytes(data[:last] + data[last:][:cut])
    calls, go = start(tmp_path / "run", CountingAgent(), resume=True)
    assert calls.dropped and len(calls.by_key) == len(whole.opened) - 1
    go()
    assert file.read_bytes() == data


def test_a_cut_inside_a_hindi_letter_is_survived(tmp_path):
    call = {**next(iter(run_all(SCENARIOS[:1], stub()))), "ended_by": "caller"}
    call = {k: v for k, v in call.items() if k not in ("replays", "diagnosis")}
    call["turns"][1]["said"] = "नमस्ते"
    file = tmp_path / "calls.jsonl"
    Calls(file).add(call)
    line = file.read_bytes()
    file.write_bytes(line + line[:line.index("मस्ते".encode()) + 1])
    calls = Calls(file)
    assert len(calls.by_key) == 1 and calls.dropped
    calls.drop_half_line()
    assert file.read_bytes() == line


def test_reading_a_run_never_changes_it(tmp_path):
    start(tmp_path / "run", CountingAgent())[1]()
    file = tmp_path / "run/calls.jsonl"
    file.write_bytes(file.read_bytes()[:-5])
    before = file.read_bytes()
    load_run(tmp_path / "run")
    assert file.read_bytes() == before


def test_damage_in_the_middle_is_refused(tmp_path):
    start(tmp_path / "run", CountingAgent())[1]()
    file = tmp_path / "run/calls.jsonl"
    lines = file.read_bytes().splitlines(keepends=True)
    file.write_bytes(b"".join([lines[0], b"{oops}\n", *lines[1:]]))
    with pytest.raises(FormatError, match="line 2: damaged"):
        start(tmp_path / "run", CountingAgent(), resume=True)


def test_continuing_needs_permission(tmp_path):
    start(tmp_path / "run", CountingAgent())
    with pytest.raises(FormatError, match="--resume"):
        start(tmp_path / "run", CountingAgent())


@pytest.mark.parametrize("what", ["agent", "scenarios", "settings", "checks", "caller"])
def test_continuing_is_refused_if_anything_changed(tmp_path, monkeypatch, what):
    start(tmp_path / "run", CountingAgent())
    agent, options = CountingAgent(), {}
    if what == "agent":
        agent.describe = lambda: {**CountingAgent().describe(), "prompt": "A new prompt"}
    if what == "scenarios":
        options["scenarios"] = [{**SCENARIOS[0], "noise": 0.1}, *SCENARIOS[1:]]
    if what == "settings":
        options["replays"] = 3
    if what in ("checks", "caller"):
        monkeypatch.setattr(*((runner.call, "CALLER_VERSION") if what == "caller" else (runner, "CHECKS_VERSION")), 99)
    with pytest.raises(FormatError, match=f"{what} changed"):
        start(tmp_path / "run", agent, resume=True, **options)


def test_the_real_model_settings_are_part_of_the_agent():
    from takkar.connectors import DemoAgent
    from takkar.llm import ChatModel
    codes = {describe_run(SCENARIOS, DemoAgent(lambda trial: ChatModel("http://x/v1", m, temperature=t)), 1, 0)["fingerprints"]["agent"]
             for m, t in [("a", 0.5), ("b", 0.5), ("a", 0.6)]}
    assert len(codes) == 3


def test_command_line_stops_and_continues(monkeypatch, tmp_path, capsys):
    class Stops(StubModel):
        def __call__(self, messages, tools):
            if messages[-1]["content"] == SCENARIOS[2]["lines"][0]:
                raise KeyboardInterrupt
            return super().__call__(messages, tools)

    from takkar.connectors import DemoAgent
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: DemoAgent(lambda trial: Stops()))
    with pytest.raises(KeyboardInterrupt):
        run_command(monkeypatch, "run", "--out", tmp_path / "run")
    monkeypatch.setattr("takkar.__main__.our_agent", lambda args: stub())
    run_command(monkeypatch, "run", "--out", tmp_path / "run", "--resume")
    printed = capsys.readouterr().out
    assert "2 finished calls will not be repeated" in printed and "10 of 10 valid tries passed" in printed


# --- Runs that may be compared ---
@pytest.mark.parametrize("part", ["caller", "checks"])
def test_compare_refuses_different_versions(monkeypatch, tmp_path, part):
    for name in ("a", "b"):
        run_command(monkeypatch, "run", "--replays", 0, "--out", tmp_path / name)
    file = tmp_path / "a/run.json"
    run = json.loads(file.read_text(encoding="utf-8"))
    run["versions"][part] = 1
    file.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(SystemExit, match=f"{part} version"):
        run_command(monkeypatch, "compare", tmp_path / "a", tmp_path / "b")


def test_old_result_files_can_still_be_read(tmp_path):
    old = {"agent": "x", "mode": "text", "caller_version": 2, "checks_version": 3, "calls_planned": 1, "results": [{
        "scenario": "a", "line_seed": 0, "turns": [{"who": "caller", "said": "hi", "heard": "hi"}], "tools": [],
        "tickets": 0, "handed_over": False, "error": "HTTP 500", "status": "error", "passed": None, "checks": {},
        "word_error_rate": None}]}
    (tmp_path / "old.json").write_text(json.dumps(old))
    run, calls = load_run(tmp_path / "old.json")
    call = next(iter(calls))
    assert run["versions"] == {"caller": 2, "checks": 3}
    assert call["outcome"] == "their_error" and call["error"] == {"from": "their", "detail": "HTTP 500"}
