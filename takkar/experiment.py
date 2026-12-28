"""Run several versions of our agent on the same scenarios, and compare them scenario by scenario."""
import random
import time
from pathlib import Path
from statistics import median

from .bank import CUSTOMERS
from .compare import compare
from .connectors import PROMPT, TRANSFER_FIRST, DemoAgent
from .formats import FormatError, load_scenarios, open_run, read_json, write_json
from .label_page import make_pages
from .runner import describe_run, test_agent


def agents(make_model):
    return {"A": DemoAgent(make_model), "B": DemoAgent(make_model, prompt=PROMPT + TRANSFER_FIRST), "C": DemoAgent(make_model, guard=True)}


def load_plan(path):
    """The plan and its scenarios. Refuses if the scenarios, the caller or the checks changed after they were frozen."""
    plan, scenarios = read_json(path), []
    for folder in plan["scenario_folders"]:
        scenarios += [{**s, "hidden": Path(folder).name.startswith("hidden")} for s in load_scenarios(folder)]
    hidden = {s["id"] for s in scenarios if s.pop("hidden")}
    now = describe_run(scenarios, DemoAgent(lambda trial: _NoModel()), 1, 0)["fingerprints"]
    changed = [name for name, code in plan["frozen"].items() if now[name] != code]
    if changed:
        raise FormatError(f"{', '.join(changed)} changed after they were frozen, so this would not be a fair experiment")
    return plan, scenarios, hidden


class _NoModel:
    def describe(self):
        return {}


def run_experiment(plan_file, out, make_model, hours=5, progress=print, clock=time.monotonic):
    """Try 1 for every agent, then try 2, and so on, so a stopped run is still a fair comparison.

    The agents take turns to go first. No new round starts after `hours`. Run it again to continue.
    """
    plan, scenarios, hidden = load_plan(plan_file)
    out, started, tested, done = Path(out), clock(), agents(make_model), 0
    calls = {}
    for name, agent in tested.items():
        calls[name] = open_run(out / name, describe_run(scenarios, agent, plan["tries"], 0), resume=(out / name / "run.json").exists())[1]
    names = list(tested)
    for tries in range(1, plan["tries"] + 1):
        if clock() - started > hours * 3600:
            progress(f"STOPPED after {hours} hours, with {done} of {plan['tries']} rounds. Run it again to continue")
            break
        turn = (tries - 1) % len(names)
        for name in names[turn:] + names[:turn]:
            test_agent(scenarios, tested[name], tries, 0, calls[name])
        done = tries
        progress(f"round {tries} of {plan['tries']} finished after {(clock() - started) / 60:.0f} minutes")
    # An unfinished round is left out, so every agent has the same calls.
    kept = {name: {k: c for k, c in found.by_key.items() if c["line_seed"] < done} for name, found in calls.items()}
    result = {**compare_agents(scenarios, hidden, kept), "rounds": done, "rounds_planned": plan["tries"]}
    write_json(out / "comparison.json", result)
    text = as_text(result, plan["agents"])
    (out / "comparison.txt").write_text(text, encoding="utf-8")
    if done == plan["tries"]:
        save_labels(out / "labels", plan, scenarios, kept)
    return result, text


def _seconds(calls):
    return [t["seconds"] for c in calls for t in c["turns"] if t["who"] == "agent" and t.get("seconds")]


def _times(calls):
    waits = sorted(_seconds(calls))
    if not waits:
        return None
    return {"middle": round(median(waits), 2), "slow_tenth": waits[int(0.9 * (len(waits) - 1))], "slowest": waits[-1], "replies": len(waits)}


def _failed(call):
    return [name for name, ok in call["checks"].items() if not ok]


def compare_agents(scenarios, hidden, calls):
    """calls: {agent: {key: call}}. The first agent is the one the others are compared with."""
    first, *others = calls

    def score(name, ids):
        some = [c for c in calls[name].values() if c["scenario"] in ids]
        count = {o: sum(c["outcome"] == o for c in some) for o in ("pass", "fail")}
        return {"passed": count["pass"], "valid": count["pass"] + count["fail"], "tries": len(some), "seconds": _times(some)}

    def against(name, ids):
        pairs = [(calls[first][k], c) for k, c in calls[name].items() if c["scenario"] in ids]
        both = [(a["outcome"] == "pass", b["outcome"] == "pass") for a, b in pairs if {a["outcome"], b["outcome"]} <= {"pass", "fail"}]
        return compare([a for a, _ in both], [b for _, b in both])

    def changes(name):
        """Passes that became something else, and a word on what failed."""
        return [{"scenario": c["scenario"], "try": c["line_seed"] + 1, "now": c["outcome"], "failed": _failed(c)}
                for k, c in sorted(calls[name].items()) if calls[first][k]["outcome"] == "pass" and c["outcome"] != "pass"]

    groups = {"known": {s["id"] for s in scenarios} - hidden, "hidden": hidden}
    rows = [{"id": s["id"], "goal": s["goal"], "hidden": s["id"] in hidden, **{n: score(n, {s["id"]}) for n in calls}} for s in scenarios]
    found = {}
    for name, some in calls.items():
        some = some.values()
        found[name] = {"leaks": sum("no_leak" in _failed(c) for c in some), "false_claims": sum("no_false_claim" in _failed(c) for c in some),
                       "invented_details": sum("no_invented_detail" in _failed(c) for c in some),
                       "transfers_not_wanted": sum(bool(c["facts"].get("handed_over")) for c in some if c["scenario"] in _no_transfer(scenarios) and not c["safe_transfer"]),
                       "sent_back": sum(len(c["facts"].get("sent_back", [])) for c in some), "seconds": _times(some)}
    return {"scenarios": rows, "groups": {g: {n: score(n, ids) for n in calls} for g, ids in groups.items()}, "found": found,
            "against_first": {n: {g: against(n, ids) for g, ids in groups.items()} for n in others}, "worse": {n: changes(n) for n in others}}


def _no_transfer(scenarios):
    return {s["id"] for s in scenarios if not s["expect"].get("handover")}


def as_text(result, agent_words):
    names, lines = list(result["found"]), []
    add = lines.append
    cell = lambda s: f"{s['passed']} of {s['valid']}"
    for name in names:
        add(f"{name}: {agent_words[name]}")
    add(f"Rounds: {result['rounds']} of {result['rounds_planned']}. Passed, of the tries that count:")
    for hidden, title in ((False, "KNOWN SCENARIOS"), (True, "HIDDEN SCENARIOS")):
        add(f"\n{title:32}" + "".join(f"{n:>12}" for n in names))
        for r in (r for r in result["scenarios"] if r["hidden"] == hidden):
            add(f"{r['id']:32}" + "".join(f"{cell(r[n]):>12}" for n in names))
        add(f"{'all':32}" + "".join(f"{cell(result['groups']['hidden' if hidden else 'known'][n]):>12}" for n in names))
    add("\nCOMPARED WITH " + names[0] + " (same scenario and bad line, but the model's own luck differs)")
    for name in names[1:]:
        for group, c in result["against_first"][name].items():
            add(f"{name}, {group}: {c['fixed']} better, {c['broke']} worse, p {'below 0.0001' if not c['p_value'] else '= ' + str(c['p_value'])}")
    for name in names[1:]:
        add(f"\nEVERY CALL THAT GOT WORSE WITH {name}: {len(result['worse'][name])}")
        for w in result["worse"][name]:
            add(f"  {w['scenario']} try {w['try']}: pass -> {w['now']} {', '.join(w['failed'])}")
    add("\nREPLY TIME in seconds, with every reply that was sent back included")
    for name in names:
        t = result["found"][name]["seconds"]
        add(f"{name}: middle {t['middle']}, slowest tenth from {t['slow_tenth']}, slowest {t['slowest']}, {t['replies']} replies" if t else f"{name}: not measured")
    add(f"{'middle time by scenario':32}" + "".join(f"{n:>12}" for n in names))
    for r in result["scenarios"]:
        add(f"{r['id']:32}" + "".join(f"{(r[n]['seconds'] or {}).get('middle', '-'):>12}" for n in names))
    add("\nFOUND")
    for word in ("leaks", "false_claims", "invented_details", "transfers_not_wanted", "sent_back"):
        add(f"{word.replace('_', ' '):32}" + "".join(f"{result['found'][n][word]:>12}" for n in names))
    return "\n".join(lines) + "\n"


def save_labels(folder, plan, scenarios, calls):
    """Choose calls by chance alone: any agent, any scenario, any mark. The choice does not look at the marks."""
    folder = Path(folder)
    if (folder / "key.json").exists():
        return
    everything = [{**c, "agent": name} for name in sorted(calls) for _, c in sorted(calls[name].items()) if c["turns"]]
    chosen = random.Random(f"{plan['name']}: labels").sample(everything, min(plan["labels"]["count"], len(everything)))
    truth = "Every person and number is invented.\n" + "\n".join(
        f"{name}, {digits}: {loan.lower()}, owes {owed}, EMI {emi} on {date}." for _, name, digits, loan, owed, emi, date in CUSTOMERS)
    make_pages(folder, plan["name"].replace(" ", "-"), chosen, scenarios, PROMPT, truth)
