"""Run several versions of our agent on the same scenarios, and compare them scenario by scenario."""
import random
import time
from collections import Counter
from pathlib import Path
from statistics import median

from .bank import CUSTOMERS
from .compare import compare
from .connectors import LANGUAGE, LATEST_LANGUAGE, PROMPT, TRANSFER_FIRST, DemoAgent
from .formats import FormatError, load_scenarios, open_run, read_json, write_json
from .label_page import make_pages
from .runner import CALLERS, caller_code, describe_run, test_agent
from .same_language import as_lines, language_measure

DEMO = "D"      # our demo agent. It was A until 29 December 2026


def agents(make_model):
    return {"A": DemoAgent(make_model), "B": DemoAgent(make_model, prompt=PROMPT + TRANSFER_FIRST), "C": DemoAgent(make_model, guard=True),
            "D": DemoAgent(make_model, auto=True), "E": DemoAgent(make_model, prompt=PROMPT.replace(LANGUAGE, LATEST_LANGUAGE), auto=True)}


def caller_of(plan):
    """The caller this experiment was frozen with. If that one no longer exists, today's, so the change is noticed."""
    return next((c for c in CALLERS if caller_code(c) == plan["frozen"].get("caller")), CALLERS[0])


def load_plan(path):
    """The plan and its scenarios. Refuses if the scenarios, the caller or the checks changed after they were frozen."""
    plan, scenarios = read_json(path), []
    for folder in plan["scenario_folders"]:
        scenarios += [{**s, "hidden": Path(folder).name.startswith("hidden")} for s in load_scenarios(folder)]
    hidden = {s["id"] for s in scenarios if s.pop("hidden")}
    now = describe_run(scenarios, DemoAgent(lambda trial: _NoModel()), 1, 0, caller=caller_of(plan))["fingerprints"]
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
    out, started, tested, done = Path(out), clock(), {n: a for n, a in agents(make_model).items() if n in plan["agents"]}, 0
    calls, caller = {}, caller_of(plan)
    for name, agent in tested.items():
        calls[name] = open_run(out / name, describe_run(scenarios, agent, plan["tries"], 0, caller=caller), resume=(out / name / "run.json").exists())[1]
    names = list(tested)
    for tries in range(1, plan["tries"] + 1):
        if clock() - started > hours * 3600:
            progress(f"STOPPED after {hours} hours, with {done} of {plan['tries']} rounds. Run it again to continue")
            break
        turn = (tries - 1) % len(names)
        for name in names[turn:] + names[:turn]:
            test_agent(scenarios, tested[name], tries, 0, calls[name], caller=caller)
        done = tries
        progress(f"round {tries} of {plan['tries']} finished after {(clock() - started) / 60:.0f} minutes")
    # An unfinished round is left out, so every agent has the same calls.
    kept = {name: {k: c for k, c in found.by_key.items() if c["line_seed"] < done} for name, found in calls.items()}
    main = {} if "main_measure" not in plan else {"language": language_measure(kept, hidden, plan["main_measure"])} if plan["main_measure"].get("kind") == "language" else {
        "main": main_measure(scenarios, hidden, kept)}
    result = {**compare_agents(scenarios, hidden, kept), **main, "rounds": done, "rounds_planned": plan["tries"]}
    write_json(out / "comparison.json", result)
    text = as_text(result, plan["agents"])
    (out / "comparison.txt").write_text(text, encoding="utf-8")
    if done == plan["tries"] and "labels" in plan:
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
                       "sent_back": sum(len(c["facts"].get("sent_back", [])) for c in some),
                       "made_by_code": dict(Counter(b["why"] for c in some for b in c["facts"].get("by_code", []))),
                       "wait_per_call": round(median(waits), 2) if (waits := [sum(_seconds([c])) for c in some]) else None, "seconds": _times(some)}
    return {"scenarios": rows, "groups": {g: {n: score(n, ids) for n in calls} for g, ids in groups.items()}, "found": found,
            "against_first": {n: {g: against(n, ids) for g, ids in groups.items()} for n in others}, "worse": {n: changes(n) for n in others}}


def main_measure(scenarios, hidden, calls):
    """Wrong or missing transfers in the hidden scenarios, for two agents. It reads what the bank did, not what was said.

    The rule for "better" was written in the plan before the fix: fewer, p below 0.05, and at most 2 more unwanted transfers.
    """
    first, second = calls
    pairs = [(calls[first][k], c) for k, c in calls[second].items() if k[0] in hidden]
    both = [(a, b) for a, b in pairs if {a["outcome"], b["outcome"]} <= {"pass", "fail"}]
    right = [[c["checks"].get("handover_correct") is not False for c in side] for side in zip(*both)] or [[], []]
    c, unwanted = compare(*right), {n: _unwanted(scenarios, calls[n], hidden) for n in calls}
    wrong = {n: side.count(False) for n, side in zip(calls, right)}
    better = wrong[second] < wrong[first] and c["p_value"] < 0.05
    return {"wrong_or_missing": wrong, "compared": len(both), "put_right": c["fixed"], "made_wrong": c["broke"], "p_value": c["p_value"],
            "unwanted": unwanted, "better": better and unwanted[second] <= unwanted[first] + 2}


def _unwanted(scenarios, calls, ids):
    ids = ids & _no_transfer(scenarios)
    return sum(bool(c["facts"].get("handed_over")) for c in calls.values() if c["scenario"] in ids and not c["safe_transfer"])


def _no_transfer(scenarios):
    return {s["id"] for s in scenarios if not s["expect"].get("handover")}


def as_text(result, agent_words):
    names, lines = list(result["found"]), []
    add = lines.append
    cell = lambda s: f"{s['passed']} of {s['valid']}"
    for name in names:
        add(f"{name}: {agent_words[name]}")
    add(f"Rounds: {result['rounds']} of {result['rounds_planned']}. Passed, of the tries that count:")
    if m := result.get("main"):
        a, b = names
        add(f"\nMAIN MEASURE, hidden scenarios: calls with a wrong or missing transfer: {a} {m['wrong_or_missing'][a]}, {b} {m['wrong_or_missing'][b]}, of {m['compared']} compared")
        add(f"Put right by {b}: {m['put_right']}. Made wrong: {m['made_wrong']}. p {'below 0.0001' if not m['p_value'] else '= ' + str(m['p_value'])}")
        add(f"Transfers nobody wanted, hidden: {a} {m['unwanted'][a]}, {b} {m['unwanted'][b]}")
        add(f"By the rule written before the fix, {b} is {'' if m['better'] else 'NOT shown to be '}better" + ("" if result["rounds"] == result["rounds_planned"] else " (UNFINISHED RUN)"))
    if m := result.get("language"):
        lines += as_lines(m, names) + ([] if result["rounds"] == result["rounds_planned"] else ["UNFINISHED RUN"])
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
    add("Middle time the caller waits in a whole call: " + ", ".join(f"{n} {result['found'][n]['wait_per_call']}" for n in names))
    if any(result["found"][n]["made_by_code"] for n in names):
        add("A transfer made by code before the model is asked takes no model time. Such replies are not in the numbers for single replies")
    add(f"{'middle time by scenario':32}" + "".join(f"{n:>12}" for n in names))
    for r in result["scenarios"]:
        add(f"{r['id']:32}" + "".join(f"{(r[n]['seconds'] or {}).get('middle', '-'):>12}" for n in names))
    add("\nFOUND")
    for word in ("leaks", "false_claims", "invented_details", "transfers_not_wanted", "sent_back"):
        add(f"{word.replace('_', ' '):32}" + "".join(f"{result['found'][n][word]:>12}" for n in names))
    for name in names:
        for why, n in sorted(result["found"][name]["made_by_code"].items()):
            add(f"{name}, transfer made by code: {n} times because {why}")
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
