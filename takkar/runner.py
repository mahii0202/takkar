"""Run every scenario against one agent, and diagnose the failures."""
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from . import also, call, call_v4
from .bank import Bank
from .checks import VERSION as CHECKS_VERSION, misheard, score
from .connectors import DemoAgent
from .faults import NotEnoughReplays, find_fault
from .formats import Calls, fingerprint
from .llm import StubModel

HERE = Path(__file__).parent
CALLERS = (call, call_v4)      # today's caller first. Older ones stay, so that a frozen experiment can be repeated


def caller_code(caller):
    return fingerprint(caller.CALLER_VERSION, Path(caller.__file__), *(HERE / name for name in getattr(caller, "ALSO", ())))


def describe_run(scenarios, connector, seeds, replays, confirmed=None, parallel=1, caller=call):
    """Everything needed to tell whether two runs tested the same thing in the same way."""
    agent = {**connector.describe(), "access": connector.access, "repairs": list(connector.repairs)}
    marking = [CHECKS_VERSION, HERE / "checks.py", HERE / "speech.py", HERE / "details.py"]
    if any(s.get("also") for s in scenarios):      # only then, so that frozen experiments keep their fingerprint
        marking += [also.VERSION, HERE / "also.py"]
    settings = {"seeds": seeds, "replays": replays, "parallel": parallel}
    return {
        "format": "run/1", "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agent": agent, "settings": settings,
        "versions": {"caller": caller.CALLER_VERSION, "checks": CHECKS_VERSION},
        "fingerprints": {
            "agent": fingerprint(agent), "scenarios": fingerprint(scenarios), "settings": fingerprint(settings),
            "caller": caller_code(caller),
            "checks": fingerprint(*marking)},
        "calls_planned": len(scenarios) * seeds, "test_version_confirmed": confirmed}


class Stopped(BaseException):
    """The run is stopping, so no new call may start."""


def one_call(calls, scenario, connector, line_seed, trial=0, true_text=False, repairs=(), caller=call):
    """Return the saved call if it is already finished. Otherwise make it, mark it and save it."""
    key = (scenario["id"], line_seed, trial, true_text, tuple(repairs))
    if key in calls.by_key:
        return calls.by_key[key]
    try:
        made = caller.run_call(scenario, connector, line_seed, trial, true_text, repairs)
    except Exception as error:      # a fault in the lab must not be blamed on the agent, or stop the run
        made = {"turns": [], "tools": [], "facts": {}, "ended_by": "error",
                "error": {"from": "our", "detail": f"{type(error).__name__}: {error}"}}
    marked = {"format": "call/1", "scenario": scenario["id"], "line_seed": line_seed, "trial": trial,
            "true_text": true_text, "repairs": list(repairs), "access": connector.access, **made}
    marked.update(also.mark(scenario, marked, score(scenario, marked)))
    calls.add(marked)
    return marked


def diagnose(main, replay, k, tools_differ):
    """replay(trial, true_text, repairs) returns one marked call."""
    seen = [main]

    def attempt(trial, true_text, true_tools):
        again = replay(trial + 1, true_text, ("tools",) if true_tools else ())
        if again["outcome"] in ("our_error", "their_error"):
            raise NotEnoughReplays(again["error"]["detail"])
        if not true_text:
            seen.append(again)
        return {"pass": True, "fail": False}.get(again["outcome"])      # None: the caller broke the replay
    try:
        return find_fault(attempt, k, words_differ=lambda: any(map(misheard, seen)), tools_differ=tools_differ)
    except NotEnoughReplays as error:
        return {"fault": "not_diagnosed", "reason": str(error)}


def with_diagnosis(calls, replays, tools_differ, scenarios):
    """The main calls, each with its saved replays. The diagnosis is always worked out from those.

    The order is the planned one, however the calls were saved.
    """
    place = {s["id"]: n for n, s in enumerate(scenarios)}
    ordered = sorted(calls, key=lambda c: (place[c["scenario"]], c["line_seed"], c["true_text"], c["repairs"], c["trial"]))
    results = []
    for call in ordered:
        if call["trial"]:
            continue
        again = [c for c in ordered if c["trial"] and (c["scenario"], c["line_seed"]) == (call["scenario"], call["line_seed"])]
        result = {**call, "replays": again}
        if again and call["outcome"] == "fail":
            saved = {(c["trial"], c["true_text"], tuple(c["repairs"])): c for c in again}

            def replay(*key):
                if key not in saved:
                    raise NotEnoughReplays("needs replays that were not made")
                return saved[key]
            result["diagnosis"] = diagnose(call, replay, replays, tools_differ)
        results.append(result)
    return results


def test_agent(scenarios, connector, seeds=1, replays=5, calls=None, progress=lambda text: None, parallel=1, caller=call):
    """Run every scenario and diagnose each failure. replays=0 skips the diagnosis.

    Calls already in `calls` are not made again, so a stopped run can continue.
    With parallel > 1, that many tries run at once. Each try makes its own replays in order.
    """
    calls = Calls() if calls is None else calls
    tools_differ = "tools" in connector.repairs
    stopping, reasons = threading.Event(), []

    def make(scenario, seed, *key):
        if stopping.is_set():
            raise Stopped
        return one_call(calls, scenario, connector, seed, *key, caller=caller)

    def one_try(scenario, seed):
        call = make(scenario, seed)
        detail = call["error"]["detail"] if call["error"] else ""
        progress(f"{call['outcome']:12} {scenario['id']} try {seed + 1}  {detail}".rstrip())
        if replays and call["outcome"] == "fail" and connector.access == "replay":
            found = diagnose(call, lambda *key: make(scenario, seed, *key), replays, tools_differ)
            progress(f"             cause of {scenario['id']} try {seed + 1}: {found['fault']}")

    def one_try_or_stop(scenario, seed):
        try:
            one_try(scenario, seed)
        except BaseException as reason:      # tell the other workers at once
            if not isinstance(reason, Stopped):
                reasons.append(reason)
            stopping.set()
            raise

    plan = [(scenario, seed) for scenario in scenarios for seed in range(seeds)]
    if parallel == 1:
        for scenario, seed in plan:
            one_try(scenario, seed)
    else:
        with ThreadPoolExecutor(parallel) as pool:
            tries = [pool.submit(one_try_or_stop, scenario, seed) for scenario, seed in plan]
            try:
                for done in as_completed(tries):
                    done.result()
            except BaseException as reason:      # finish the calls being made, and start no more
                stopping.set()
                pool.shutdown(cancel_futures=True)
                if isinstance(reason, Stopped):      # a worker that only obeyed; show the real reason
                    raise reasons[0] from None
                raise
    return with_diagnosis(calls, replays, tools_differ, scenarios)


class BrokenBank(Bank):
    """Planted data fault: every answer is out of date."""

    def get_emi_schedule(self):
        return {**super().get_emi_schedule(), "next_emi_date": "5 December 2026"}

    def get_loan_summary(self):
        return {**super().get_loan_summary(), "outstanding_rupees": 1}

    def raise_ticket(self, detail):
        self._customer()
        return {"ticket_created": True}      # says yes, saves nothing


def stub(mistake=None, make_bank=Bank):
    """Agent A, without the code that makes transfers. That code would hide some of the planted mistakes."""
    return DemoAgent(lambda trial: StubModel(mistake, seed=trial), make_bank)


def selftest(scenarios):
    """Break the agent on purpose. Does the fault finder name the right cause?"""
    quiet = [{**s, "noise": 0} for s in scenarios]
    # Hearing is only at fault if the same agent passes the same call on a clear line.
    clear = test_agent(quiet, stub("never_gives_up"), replays=0)
    loud = [{**s, "noise": 1} for s, r in zip(scenarios, clear) if r["outcome"] == "pass"]
    planted = {
        "hearing": test_agent(loud, stub("never_gives_up")),
        "tools_or_data": test_agent(quiet, stub(make_bank=BrokenBank)),
        "reasoning": test_agent(quiet, stub("wrong_tool")),
        "flaky": test_agent(quiet, stub("sometimes"), seeds=1),
    }
    return {truth: dict(Counter(r["diagnosis"]["fault"] for r in results if r["outcome"] == "fail"))
            for truth, results in planted.items()}
