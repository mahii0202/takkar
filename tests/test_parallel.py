"""Running calls at the same time may change the speed, never the result."""
import json
import random
import sys
import threading
import time

import pytest

from takkar.__main__ import main
from takkar.connectors import DemoAgent
from takkar.formats import Calls, FormatError, load_scenarios, open_run
from takkar.llm import ServerError, StubModel
from takkar.runner import BrokenBank, describe_run, stub, test_agent as run_all
from takkar.speed import Stopwatch, as_table, compare_speed

SCENARIOS = load_scenarios()


class Uneven:
    """A demo agent whose replies take a random short time, so calls finish out of order."""

    def __init__(self, agent, longest=0.004):
        self.agent, self.longest = agent, longest
        self.access, self.repairs, self.describe = agent.access, agent.repairs, agent.describe
        self.now, self.most, self.lock = 0, 0, threading.Lock()

    def open(self, call_id, trial=0, repairs=()):
        session, outer = self.agent.open(call_id, trial, repairs), self

        class Slow:
            def send(self, text):
                with outer.lock:
                    outer.now += 1
                    outer.most = max(outer.most, outer.now)
                time.sleep(random.random() * outer.longest)
                with outer.lock:
                    outer.now -= 1
                return session.send(text)
            close = session.close
        return Slow()


def some_down(trial):
    """Fails for one kind of call, so that errors are compared too."""
    brain = StubModel("sometimes", seed=trial)

    def model(messages, tools):
        if "insaan" in messages[-1]["content"]:
            raise ServerError("HTTP 503")
        return brain(messages, tools)
    return model


AGENTS = {"good": stub, "wrong tool": lambda: stub("wrong_tool"), "unstable": lambda: stub("sometimes"),
          "never gives up": lambda: stub("never_gives_up"), "bad bank": lambda: stub(make_bank=BrokenBank),
          "server down": lambda: DemoAgent(some_down)}


@pytest.mark.parametrize("name", AGENTS)
def test_results_are_identical_at_1_2_and_4(name, tmp_path):
    results = {}
    for level in (1, 2, 4):
        agent = Uneven(AGENTS[name](), 0.004 if level > 1 else 0)      # one at a time cannot get out of order
        calls = Calls(tmp_path / f"{level}.jsonl")
        results[level] = run_all(SCENARIOS, agent, 3, 5, calls, parallel=level)
        assert agent.most <= level and (level == 1 or agent.most > 1), "the level must really be used"
        assert Calls(tmp_path / f"{level}.jsonl").by_key == calls.by_key, "every saved line is whole"
    assert results[1] == results[2] == results[4]


def test_more_at_once_is_faster():
    def seconds(level):
        started = time.perf_counter()
        run_all(SCENARIOS, Uneven(stub(), 0.04), 2, 0, parallel=level)
        return time.perf_counter() - started
    assert seconds(4) < 0.6 * seconds(1)


class PowerCut(BaseException):
    pass


@pytest.mark.parametrize("stop_after", [1, 7, 20])
def test_a_stopped_parallel_run_continues_to_the_same_result(tmp_path, stop_after):
    agent = Uneven(stub("wrong_tool"))
    planned = describe_run(SCENARIOS, agent, 2, 5, parallel=4)
    whole = run_all(SCENARIOS, stub("wrong_tool"), 2, 5)
    opened, opened_after_stop, stopped = [], [], threading.Event()
    real_open, lock = agent.open, threading.Lock()

    def open_until_cut(call_id, trial=0, repairs=()):
        with lock:
            if stopped.is_set():
                opened_after_stop.append(call_id)
            if len(opened) == stop_after:
                stopped.set()
                raise PowerCut
            opened.append(call_id)
        return real_open(call_id, trial, repairs)
    agent.open = open_until_cut
    _, calls = open_run(tmp_path / "run", planned)
    with pytest.raises(PowerCut):
        run_all(SCENARIOS, agent, 2, 5, calls, parallel=4)
    assert len(opened_after_stop) <= 4, "almost nothing starts after the stop"
    saved = set(Calls(tmp_path / "run/calls.jsonl").by_key)
    assert len(saved) == stop_after, "calls already being made are finished and saved"

    again = []
    agent.open = lambda call_id, trial=0, repairs=(): (again.append(call_id), real_open(call_id, trial, repairs))[1]
    _, calls = open_run(tmp_path / "run", planned, resume=True)
    assert run_all(SCENARIOS, agent, 2, 5, calls, parallel=4) == whole
    assert len(again) + stop_after == len(calls.by_key), "no call is repeated"


@pytest.mark.parametrize("attempt", range(5))
def test_a_full_disk_stops_the_run_with_its_reason_and_the_run_can_continue(tmp_path, monkeypatch, attempt):
    agent, writes = Uneven(stub("wrong_tool")), []
    planned = describe_run(SCENARIOS, agent, 1, 5, parallel=4)

    class HalfWritten:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.file.close()

        def write(self, line):
            self.file.write(line[:len(line) // 2])
            self.file.flush()
            raise OSError("No space left on device")

    def full_after_five(path, mode="r", *args, **more):
        file = open(path, mode, *args, **more)
        if mode != "ab":
            return file
        writes.append(path)
        return HalfWritten(file) if len(writes) == 6 else file
    _, calls = open_run(tmp_path / "run", planned)
    monkeypatch.setattr("takkar.formats.open", full_after_five, raising=False)
    with pytest.raises(OSError, match="No space left"):
        run_all(SCENARIOS, agent, 1, 5, calls, parallel=4)
    assert len(writes) == 6, "nothing is written after the broken line"
    monkeypatch.undo()
    _, calls = open_run(tmp_path / "run", planned, resume=True)
    assert len(calls.by_key) == 5 and calls.dropped
    assert run_all(SCENARIOS, agent, 1, 5, calls, parallel=4) == run_all(SCENARIOS, stub("wrong_tool"), 1, 5)


def test_a_run_cannot_continue_with_a_different_number_at_once(tmp_path):
    open_run(tmp_path / "run", describe_run(SCENARIOS, stub(), 1, 5, parallel=1))
    with pytest.raises(FormatError, match="settings changed"):
        open_run(tmp_path / "run", describe_run(SCENARIOS, stub(), 1, 5, parallel=4), resume=True)


# --- Speed ---
def test_the_highest_gpu_memory_is_kept():
    readings = iter([100, 900, 300])
    with Stopwatch(lambda: next(readings, 200), every=0.01) as watch:
        time.sleep(0.1)
    assert watch.memory == 900 and 0.1 <= watch.seconds < 1
    with Stopwatch(lambda: None) as watch:
        pass
    assert watch.memory is None


def test_speed_table_counts_changed_outcomes():
    def run(level, outcomes, wait, seconds):
        calls = [{"scenario": "a", "line_seed": n, "trial": 0, "outcome": o, "turns": [{"seconds": wait}]} for n, o in enumerate(outcomes)]
        return {}, calls, {"parallel": level, "calls": 3, "seconds": seconds, "gpu_memory_mb": None}
    rows = compare_speed([run(1, ["pass", "fail", "pass"], 1.0, 60), run(4, ["pass", "pass", "pass"], 2.5, 20)])
    assert [r["calls a minute"] for r in rows] == [3.0, 9.0] and [r["reply middle s"] for r in rows] == [1.0, 2.5]
    assert [r["different outcome"] for r in rows] == [0, 1] and "not measured" in as_table(rows)


def test_command_line_runs_and_compares_levels(monkeypatch, tmp_path, capsys):
    def command(*args):
        monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
        main()
    for level in (1, 2, 4):
        command("run", "--tries", 2, "--parallel", level, "--out", tmp_path / str(level))
    reports = [json.loads((tmp_path / str(n) / "report.json").read_text(encoding="utf-8")) for n in (1, 2, 4)]
    for r in reports:
        r.pop("started")
    assert reports[0] == reports[1] == reports[2]
    capsys.readouterr()
    command("speed", *[tmp_path / str(n) for n in (1, 2, 4)])
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 5 and all(line.endswith("| 0 |") for line in lines[2:])
