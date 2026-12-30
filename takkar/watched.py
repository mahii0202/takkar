"""Test an agent that we run ourselves, in rounds: try 1 of every test, then try 2, and so on.

Every call is saved as soon as it ends. Start it again to continue. Calls that broke are kept in broken.jsonl, and made again.
"""
import json
import time
from pathlib import Path

from .connectors import WatchedAgent
from .formats import Calls, load_scenarios, open_run, read_json, write_json
from .runner import describe_run, test_agent

BROKEN = ("our_error", "their_error")
SECONDS = 200      # the adapter gives up after 180


def set_broken_aside(folder):
    """Move broken calls to broken.jsonl, so that they are made again. Finished calls are never touched."""
    file = Path(folder) / "calls.jsonl"
    if not file.exists():
        return 0
    found = Calls(file)      # also refuses a damaged file
    broken = [c for c in found if c["outcome"] in BROKEN]
    if broken:
        with open(Path(folder) / "broken.jsonl", "a", encoding="utf-8") as kept:
            kept.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in broken)
        part = file.with_name("calls.jsonl.part")
        part.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in found if c["outcome"] not in BROKEN), encoding="utf-8", newline="\n")
        part.replace(file)
    return len(broken)


def progress_of(calls, planned, rounds):
    broken = sum(c["outcome"] in BROKEN for c in calls)
    good = len(calls.by_key) - broken
    return {"complete": good == planned, "good_calls": good, "broken_calls": broken, "planned": planned, "rounds": rounds}


def run_rounds(folder, url, out, hours=2, progress=print, clock=time.monotonic):
    """Returns (complete, a sentence about it, run, calls, scenarios). No new round starts after `hours`, or after a call broke."""
    folder, out, started = Path(folder), Path(out), clock()
    config, scenarios = read_json(folder / "config.json"), load_scenarios(folder / "scenarios")
    tries, agent = config["tries"], WatchedAgent(url, config["about"], seconds=SECONDS)
    if again := set_broken_aside(out):
        progress(f"{again} broken calls will be made again")
    run, calls = open_run(out, describe_run(scenarios, agent, tries, 0, config.get("confirmed")), resume=(out / "run.json").exists())
    if calls.by_key:
        progress(f"Continuing: {len(calls.by_key)} finished calls will not be repeated")
    state, shown = progress_of(calls, len(scenarios) * tries, 0), set()

    def once(line):      # each round goes through the finished calls again
        if line not in shown:
            shown.add(line)
            progress(line)
    for number in range(1, tries + 1):
        if clock() - started > hours * 3600:
            progress(f"No new round after {hours} hours")
            break
        test_agent(scenarios, agent, number, 0, calls, once)
        state = progress_of(calls, len(scenarios) * tries, number)
        write_json(out / "progress.json", state)
        progress(f"round {number} of {tries} saved after {(clock() - started) / 60:.0f} minutes")
        if state["broken_calls"]:
            progress("A call broke, so no new round starts")
            break
    text = (f"COMPLETE: {state['good_calls']} of {state['planned']} calls worked." if state["complete"] else
            f"NOT COMPLETE: {state['good_calls']} of {state['planned']} calls worked, {state['broken_calls']} broke. Do not use these results. Start it again: it continues.")
    return state["complete"], text, run, calls, scenarios
