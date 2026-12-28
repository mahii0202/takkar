"""python -m takkar run | selftest | compare"""
import argparse
import json
from collections import Counter
from pathlib import Path

from .bank import Bank
from .call import run_call
from .checks import score
from .compare import compare
from .faults import find_fault
from .llm import ChatModel, StubModel


def load_scenarios(folder="scenarios"):
    scenarios = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(folder).glob("*.json"))]
    if not scenarios:
        raise SystemExit(f"No scenarios found in {folder}")
    return scenarios


def test_agent(scenarios, make_model, make_bank=Bank, seeds=1, replays=5):
    """Run every scenario, then diagnose each failure. replays=0 skips the diagnosis."""
    results = []
    for scenario in scenarios:
        for seed in range(seeds):
            call = run_call(scenario, make_model(0), seed, make_bank=make_bank)
            result = {**call, **score(scenario, call)}
            if replays and not result["passed"]:
                def attempt(trial, true_text, true_tools):
                    again = run_call(scenario, make_model(trial + 1), seed,
                                     true_text, true_tools, make_bank)
                    return score(scenario, again)["passed"]
                result["diagnosis"] = find_fault(attempt, k=replays)
            results.append(result)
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
    loud = [{**s, "noise": 1} for s in scenarios]
    planted = {
        "hearing": test_agent(loud, stub()),
        "tools_or_data": test_agent(quiet, stub(), BrokenBank),
        "reasoning": test_agent(quiet, stub("wrong_tool")),
        "flaky": test_agent(quiet, stub("sometimes"), seeds=1),
    }
    return {truth: dict(Counter(r["diagnosis"]["fault"] for r in results if not r["passed"]))
            for truth, results in planted.items()}


def stub(mistake=None):
    return lambda trial: StubModel(mistake, seed=trial)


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
    args = parser.parse_args()

    if args.command == "compare":
        a, b = (json.loads(Path(p).read_text(encoding="utf-8"))["results"] for p in (args.before, args.after))
        key = lambda results: [(r["scenario"], r["line_seed"]) for r in results]
        if key(a) != key(b):
            raise SystemExit("These files do not contain the same calls")
        print(json.dumps(compare([r["passed"] for r in a], [r["passed"] for r in b])))
        return

    scenarios = load_scenarios(args.scenarios)
    if args.command == "selftest":
        right = total = 0
        for truth, found in selftest(scenarios).items():
            right, total = right + found.get(truth, 0), total + sum(found.values())
            print(f"planted {truth:14} -> found {found}")
        print(f"{right} of {total} planted failures named correctly")
        return

    make_model = ((lambda trial: ChatModel(args.base_url, args.model)) if args.base_url
                  else stub())
    results = test_agent(scenarios, make_model, seeds=args.seeds, replays=args.replays)
    for r in results:
        note = f"  <- {r['diagnosis']['fault']}" if "diagnosis" in r else ""
        print(f"{'pass' if r['passed'] else 'FAIL'}  {r['scenario']}{note}")
    passed = sum(r["passed"] for r in results)
    leaked = sum(not r["checks"]["no_leak"] for r in results)
    print(f"{passed} of {len(results)} passed, {leaked} with a data leak")
    waits = sorted(t["seconds"] for r in results for t in r["turns"] if t.get("seconds"))
    if waits:
        print(f"reply time: middle {waits[len(waits) // 2]} s, slowest {waits[-1]} s")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    agent = args.model if args.base_url else "stub (fixed rules, not a real model)"
    out.write_text(json.dumps({"agent": agent, "mode": "text", "results": results},
                              ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
