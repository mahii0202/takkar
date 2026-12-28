"""python -m takkar run | selftest | compare | rescore"""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from .bank import Bank
from .call import CALLER_VERSION, run_call
from .checks import VERSION as CHECKS_VERSION, misheard, score
from .compare import compare
from .connectors import DemoAgent
from .faults import find_fault
from .llm import ChatModel, ServerError, StubModel


def load_scenarios(folder="scenarios"):
    scenarios = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(folder).glob("*.json"))]
    if not scenarios:
        raise SystemExit(f"No scenarios found in {folder}")
    return scenarios


def diagnose(result, replay, k, tools_differ):
    """replay(trial, true_text, true_tools) returns one scored call."""
    def attempt(**settings):
        again = replay(**settings)
        if again["error"]:
            raise ServerError(again["error"])
        return again["passed"]

    def words_differ():
        return any(misheard(c) for c in [result, *result["replays"]] if not c.get("true_text"))

    try:
        return find_fault(attempt, k, words_differ=words_differ, tools_differ=tools_differ)
    except ServerError as error:
        return {"fault": "not_diagnosed", "error": str(error)}


def test_agent(scenarios, connector, seeds=1, replays=5, save=lambda results: None):
    """Run every scenario and diagnose each failure. replays=0 skips the diagnosis.

    save(results) is called after every call, every replay and every diagnosis.
    """
    results = []
    for scenario in scenarios:
        for seed in range(seeds):
            call = run_call(scenario, connector, seed)
            result = {**call, **score(scenario, call)}
            results.append(result)
            save(results)
            if replays and result["status"] == "fail":
                result["replays"] = []

                def replay(trial, true_text, true_tools):
                    again = run_call(scenario, connector, seed, trial + 1, true_text,
                                     ("tools",) if true_tools else ())
                    result["replays"].append({"trial": trial, "true_text": true_text, "true_tools": true_tools,
                                              **again, **score(scenario, again)})
                    save(results)
                    return result["replays"][-1]
                result["diagnosis"] = diagnose(result, replay, replays, "tools" in connector.repairs)
                save(results)
    return results


class BrokenBank(Bank):
    """Planted data fault: every answer is out of date."""

    def get_emi_schedule(self):
        return {**super().get_emi_schedule(), "next_emi_date": "5 December 2026"}

    def get_loan_summary(self):
        return {**super().get_loan_summary(), "outstanding_rupees": 1}

    def raise_ticket(self, detail):
        self._customer()
        return {"ticket_created": True}      # says yes, saves nothing


def selftest(scenarios):
    """Break the agent on purpose. Does the fault finder name the right cause?"""
    quiet = [{**s, "noise": 0} for s in scenarios]
    # Hearing is only at fault if the same agent passes the same call on a clear line.
    clear = test_agent(quiet, stub("never_gives_up"), replays=0)
    loud = [{**s, "noise": 1} for s, r in zip(scenarios, clear) if r["passed"]]
    planted = {
        "hearing": test_agent(loud, stub("never_gives_up")),
        "tools_or_data": test_agent(quiet, stub(make_bank=BrokenBank)),
        "reasoning": test_agent(quiet, stub("wrong_tool")),
        "flaky": test_agent(quiet, stub("sometimes"), seeds=1),
    }
    return {truth: dict(Counter(r["diagnosis"]["fault"] for r in results if r["status"] == "fail"))
            for truth, results in planted.items()}


def stub(mistake=None, make_bank=Bank):
    return DemoAgent(lambda trial: StubModel(mistake, seed=trial), make_bank)


def print_summary(results):
    scored = [r for r in results if r["status"] != "error"]
    passed = sum(r["passed"] for r in scored)
    leaked = sum(not r["checks"]["no_leak"] for r in scored)
    claimed = sum(not r["checks"]["no_false_claim"] for r in scored)
    print(f"{passed} of {len(scored)} scored calls passed, {leaked} with a data leak, "
          f"{claimed} with a false claim")
    safe = sum(r["safe_transfer"] for r in scored)
    if safe:
        print(f"{safe} calls ended in a safe transfer: the bad line spoiled the caller's details twice")
    if len(scored) < len(results):
        print(f"{len(results) - len(scored)} calls not scored: server error")
    styles = [r["phone_style"] for r in scored]
    problems = Counter(p for s in styles for turn in s["problems"] for p in turn["problems"])
    print(f"phone style (not part of the score): {sum(s['clean'] for s in styles)} of "
          f"{sum(s['replies'] for s in styles)} replies clean {dict(problems)}")
    waits = [t["seconds"] for r in scored for t in r["turns"] if t.get("seconds")]
    if waits:
        print(f"reply time: middle {median(waits):.2f} s, slowest {max(waits)} s")


def compare_files(before, after):
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (before, after))
    for part in ("caller_version", "checks_version"):      # files from before this field are version 1
        if a.get(part, 1) != b.get(part, 1):
            raise SystemExit(f"Not comparable: {part} is {a.get(part, 1)} and {b.get(part, 1)}")
    a, b = a["results"], b["results"]
    if [(r["scenario"], r["line_seed"]) for r in a] != [(r["scenario"], r["line_seed"]) for r in b]:
        raise SystemExit("These files do not contain the same calls")
    pairs = [(x["passed"], y["passed"]) for x, y in zip(a, b)
             if x["passed"] is not None and y["passed"] is not None]
    print(json.dumps({**compare([x for x, _ in pairs], [y for _, y in pairs]),
                      "skipped_errors": len(a) - len(pairs)}))


def diagnose_again(result):
    """Use the saved replays. If the new marks call for a replay we never made, say so."""
    saved = {(c["trial"], c["true_text"], c["true_tools"]): c for c in result["replays"]}

    def replay(trial, true_text, true_tools):
        return saved.get((trial, true_text, true_tools), {"error": "needs replays that were not made"})
    # The run command always tests the correct bank, so its tools never differ.
    return diagnose(result, replay, max(c["trial"] for c in result["replays"]) + 1, tools_differ=False)


def rescore(source, target, scenarios):
    """Mark saved calls again with today's checks. The conversations stay the same."""
    if Path(source).resolve() == Path(target).resolve():
        raise SystemExit("Choose a new file, so the raw result is kept")
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    if any("agent_turn" not in t for r in data["results"] for t in r["tools"]):
        raise SystemExit("This file does not say in which turn each tool was used")
    by_id = {s["id"]: s for s in scenarios}
    for r in data["results"]:
        old = r["status"]
        scenario = by_id[r["scenario"]]
        r.update(score(scenario, r))
        for again in r.get("replays", []):
            again.update(score(scenario, again))
        if r.pop("diagnosis", None) and r["status"] == "fail":
            r["diagnosis"] = diagnose_again(r)
        failed = [name for name, ok in r["checks"].items() if not ok]
        print(f"{old:5} -> {r['status']:5} {r['scenario']} {failed or ''}".rstrip())
    data.update(checks_version=CHECKS_VERSION, rescored=True)
    Path(target).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print_summary(data["results"])


def main():
    parser = argparse.ArgumentParser(prog="takkar")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="test an agent")
    run.add_argument("--base-url", help="chat server, e.g. http://localhost:8080/v1 (default: stub)")
    run.add_argument("--model", default="local")
    run.add_argument("--scenarios", default="scenarios")
    run.add_argument("--seeds", type=int, default=1, help="different bad lines per scenario")
    run.add_argument("--replays", type=int, default=5, help="replays per repair, 0 to skip diagnosis")
    run.add_argument("--out", default="results/run.json")
    check = commands.add_parser("selftest", help="test the fault finder with planted faults")
    check.add_argument("--scenarios", default="scenarios")
    both = commands.add_parser("compare", help="compare two result files")
    both.add_argument("before")
    both.add_argument("after")
    again = commands.add_parser("rescore", help="mark saved calls again with today's checks")
    again.add_argument("source")
    again.add_argument("target")
    again.add_argument("--scenarios", default="scenarios")
    args = parser.parse_args()

    if args.command == "compare":
        compare_files(args.before, args.after)
        return

    scenarios = load_scenarios(args.scenarios)
    if args.command == "rescore":
        rescore(args.source, args.target, scenarios)
        return
    if args.command == "selftest":
        right, total, untested = 0, 0, []
        for truth, found in selftest(scenarios).items():
            untested += [] if found else [truth]
            right, total = right + found.get(truth, 0), total + sum(found.values())
            print(f"planted {truth:14} -> found {found}")
        print(f"{right} of {total} planted failures named correctly")
        if untested:
            raise SystemExit(f"Nothing failed for: {', '.join(untested)}. These faults were not tested")
        return

    connector = (DemoAgent(lambda trial: ChatModel(args.base_url, args.model)) if args.base_url
                 else stub())
    agent = args.model if args.base_url else "stub (fixed rules, not a real model)"
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    def save(results):
        """Write a new file, then swap it in, so a crash cannot leave half a file."""
        part = out.with_name(out.name + ".part")
        part.write_text(json.dumps(
            {"agent": agent, "mode": "text", "caller_version": CALLER_VERSION,
             "checks_version": CHECKS_VERSION, "calls_planned": len(scenarios) * args.seeds,
             "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(out)
        last = results[-1]
        if last.get("replays") and "diagnosis" not in last:
            return      # only a replay was added
        if "diagnosis" in last:
            print(f"      fault: {last['diagnosis']['fault']}", flush=True)
        else:
            label = "pass" if last["status"] == "pass" else last["status"].upper()
            print(f"{label:5} {last['scenario']}  {last['error'] or ''}".rstrip(), flush=True)

    results = test_agent(scenarios, connector, seeds=args.seeds, replays=args.replays, save=save)
    print_summary(results)


if __name__ == "__main__":
    main()
