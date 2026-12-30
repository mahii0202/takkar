"""python -m takkar run | report | selftest | compare | rescore"""
import argparse
import ipaddress
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import also
from .ai_call import as_text as ai_as_text, run_ai_calls
from .checks import VERSION as CHECKS_VERSION, score
from .compare import compare
from .connectors import ChatAddress
from .experiment import DEMO, agents, run_experiment
from .formats import Calls, FormatError, check, load_run, load_scenarios, open_run, read_json, write_json
from .llm import ChatModel, StubModel
from .page import as_page
from .report import as_text, build_report
from .safe_web import BlockedAddress, WebError, check_address
from .sense import odd_replies
from .runner import describe_run, selftest, test_agent, with_diagnosis
from . import trial as trials
from .stub_caller import StubCaller
from .watched import run_rounds
from .speed import Stopwatch, as_table, compare_speed


def write_report(folder, scenarios, run, calls, contact="", before=None, noticed=(), by_hand={}):
    results = with_diagnosis(calls, run["settings"]["replays"], "tools" in run["agent"]["repairs"], scenarios)
    report = build_report(run, results, scenarios)
    write_json(Path(folder) / "report.json", check(report, "report/1", "new report"))
    print("\n" + as_text(report))
    if report["access"] == "outside" or run["agent"].get("setup"):
        (Path(folder) / "report.html").write_text(as_page(report, run, list(calls), scenarios, contact, before, noticed, by_hand), encoding="utf-8")
        print(f"\nPage to send: {Path(folder) / 'report.html'}")
        by_id = {s["id"]: s for s in scenarios}
        for c in calls:
            for turn, line, why in odd_replies(by_id[c["scenario"]], c):
                print(f"READ THIS BEFORE YOU SEND IT. Our caller made no sense in {c['scenario']} try {c['line_seed'] + 1}, line {turn + 1}: {why}: {line}")
    return report


def our_agent(args):
    make_model = (lambda trial: ChatModel(args.base_url, args.model)) if args.base_url else (lambda trial: StubModel(seed=trial))
    return agents(make_model)[args.agent]


TEST_VERSION = "This is a test version. Its actions have no real effect."


def connect(args, scenarios):
    """Return the connector, and who confirmed that it is safe to test."""
    if not args.agent_url:
        return our_agent(args), None
    if not (args.confirmed_by or "").strip():
        raise SystemExit(f'Their agent could do real things. Ask its owner to confirm: "{TEST_VERSION}"\n'
                         "Then add --confirmed-by with their name")
    if not ipaddress.ip_address(check_address(args.agent_url, args.allow_local)[1].split("%")[0]).is_loopback:
        raise SystemExit("Somebody else's agent needs an approved trial first. Start with: takkar trial new trials/NAME")
    unclear = [s["id"] for s in scenarios if not {"say", "tickets", "handover"} & s["expect"].keys()]
    if unclear:
        raise SystemExit(f"From outside we can only judge what is said. No spoken result is expected in: {', '.join(unclear)}")
    key = os.environ.get(args.key_env) if args.key_env else None
    if args.key_env and not key:
        raise SystemExit(f"The environment variable {args.key_env} is empty")
    agent = ChatAddress(args.agent_url, args.agent_model, key, args.session_field, args.agent_version, allow_local=args.allow_local)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return agent, {"by": args.confirmed_by.strip(), "at": now, "statement": TEST_VERSION}


def run_command(args):
    scenarios = load_scenarios(args.scenarios)
    connector, confirmed = connect(args, scenarios)
    planned = describe_run(scenarios, connector, args.seeds, args.replays, confirmed, args.parallel)
    run, calls = open_run(args.out, planned, args.resume)
    if calls.dropped:
        print("The last saved call was cut off, so it will be made again")
    if calls.by_key:
        print(f"Continuing: {len(calls.by_key)} finished calls will not be repeated")
    already = len(calls.by_key)
    with Stopwatch() as watch:
        test_agent(scenarios, connector, args.seeds, args.replays, calls, lambda text: print(text, flush=True), args.parallel)
    if already:
        print("No speed is saved, because this run was stopped and continued")
    else:
        write_json(Path(args.out) / "speed.json", check({
            "format": "speed/1", "parallel": args.parallel, "calls": len(calls.by_key), "seconds": watch.seconds,
            "gpu_memory_mb": watch.memory}, "speed/1", "new speed"))
    write_report(args.out, scenarios, run, calls)


def selftest_command(args):
    right, total, untested = 0, 0, []
    for truth, found in selftest(load_scenarios(args.scenarios)).items():
        untested += [] if found else [truth]
        right, total = right + found.get(truth, 0), total + sum(found.values())
        print(f"planted {truth:14} -> found {found}")
    print(f"{right} of {total} planted failures named correctly")
    if untested:
        raise SystemExit(f"Nothing failed for: {', '.join(untested)}. These faults were not tested")


def watched_command(args):
    """Test an agent that we run ourselves, behind an adapter. Start it again to continue."""
    done, text, run, calls, scenarios = run_rounds(args.folder, args.agent_url, args.out, args.hours, lambda line: print(line, flush=True))
    if done:
        write_report(args.out, scenarios, run, calls)
    print("\n" + text)
    if not done:
        raise SystemExit(3)


def compare_command(args):
    (run_a, a), (run_b, b) = load_run(args.before), load_run(args.after)
    for part in ("caller", "checks"):
        if run_a["versions"][part] != run_b["versions"][part]:
            raise SystemExit(f"Not comparable: {part} version is {run_a['versions'][part]} and {run_b['versions'][part]}")
    if run_a["fingerprints"].get("scenarios") != run_b["fingerprints"].get("scenarios"):
        raise SystemExit("Not comparable: the scenarios are different")
    a, b = ({k: c["outcome"] for k, c in calls.by_key.items() if not c["trial"]} for calls in (a, b))
    if a.keys() != b.keys():
        raise SystemExit("These runs do not contain the same calls")
    pairs = [(a[k] == "pass", b[k] == "pass") for k in a if {a[k], b[k]} <= {"pass", "fail"}]
    print(json.dumps({**compare([x for x, _ in pairs], [y for _, y in pairs]), "skipped_errors": len(a) - len(pairs)}))


def experiment_command(args):
    make_model = (lambda trial: ChatModel(args.base_url, args.model)) if args.base_url else (lambda trial: StubModel(seed=trial))
    _, text = run_experiment(args.plan, args.out, make_model, args.hours, lambda line: print(line, flush=True))
    print("\n" + text)


def ai_calls_command(args):
    connector = our_agent(args)
    if args.caller_url:
        make_model, words = (lambda goal, personality, seed: ChatModel(args.caller_url, args.caller_model, temperature=0.8, max_tokens=300, seed=seed)), args.caller_model
    else:
        make_model, words = (lambda goal, personality, seed: StubCaller(goal, personality)), None
    groups = (1, 2) if args.group is None else (args.group,)
    print("\n" + ai_as_text(run_ai_calls(connector, make_model, args.out, args.tries, args.callers, groups, words, first_seed=args.first_seed)))


def speed_command(args):
    runs = []
    for folder in args.folders:
        file = Path(folder) / "speed.json"
        if not file.exists():
            raise SystemExit(f"{folder} has no speed.json, so its speed was not measured")
        runs.append((*load_run(folder), check(read_json(file), "speed/1", file)))
    for part in ("agent", "scenarios", "caller", "checks"):
        if len({run["fingerprints"].get(part) for run, _, _ in runs}) > 1:
            raise SystemExit(f"Not comparable: {part} is different")
    print(as_table(compare_speed(runs)))


def rescore_command(args):
    """Mark saved calls again with today's checks. The conversations stay the same."""
    run, old = load_run(args.source)
    if Path(args.target).exists():
        raise SystemExit("Choose a new folder, so the raw result is kept")
    scenarios = load_scenarios(args.scenarios)
    by_id = {s["id"]: s for s in scenarios}
    Path(args.target).mkdir(parents=True)
    run = {**run, "versions": {**run["versions"], "checks": CHECKS_VERSION}, "rescored": True}
    write_json(Path(args.target) / "run.json", run)
    new = Calls(Path(args.target) / "calls.jsonl")
    for call in old:
        marked = {**call, **also.mark(by_id[call["scenario"]], call, score(by_id[call["scenario"]], call))}
        new.add(marked)
        if not call["trial"] and call["outcome"] != marked["outcome"]:
            print(f"{call['outcome']} -> {marked['outcome']}  {call['scenario']} try {call['line_seed'] + 1}")
    write_report(args.target, scenarios, run, new)


def report_command(args):
    run, calls = load_run(args.folder)
    noticed = read_json(args.noticed) if args.noticed else []
    if not isinstance(noticed, list) or not all(isinstance(n, str) for n in noticed):
        raise FormatError(f"{args.noticed}: expected a list of sentences")
    write_report(args.folder, load_scenarios(args.scenarios), run, calls, noticed=noticed, by_hand=check(read_json(args.by_hand), "by-hand/1", args.by_hand) if args.by_hand else {})


def trial_command(args):
    folder = Path(args.folder)
    if args.step == "new":
        made = trials.new_trial(folder, args.tests, args.tries, args.delete_days, args.sample)
        print(f"Send {folder / 'intake.html'} to the customer. They send back intake.json. Our code for this trial: {made['code']}")
    elif args.step == "tests":
        print(f"{trials.write_ready_tests(folder)} tests written in {folder / 'scenarios'}. Read them, change what does not fit, then make the sheet")
    elif args.step == "sheet":
        planned = trials.make_sheet(folder)
        print(f"Send {folder / 'approval.html'} to the customer: {planned['calls']} calls, at most {planned['most_messages']} messages. They send back approval.json")
    elif args.step == "run":
        run_trial(folder, args.key_env)
    elif args.step == "page":
        trials.load_trial(folder)
        write_trial_report(folder, load_scenarios(folder / "scenarios"), *load_run(folder / "run"))
    elif args.step == "again":
        if not args.to:
            raise SystemExit("Name the new folder with --to")
        trials.again(folder, args.to, args.version)
        print(f"The same tests are in {args.to}. Send {Path(args.to) / 'approval.html'} to the customer. They send back approval.json")
    elif args.step == "delete":
        folders = trials.same_customer(folder) if args.everything else [folder]
        if not args.yes:
            what = "everything, the scores too," if args.everything else "everything except the scores that the customer let us keep,"
            raise SystemExit(f"This deletes {what} in {', '.join(map(str, folders))}. It cannot be undone. Add --yes to do it")
        for one in folders:
            left = trials.delete_data(one, args.everything)
            print(f"Deleted: {one}" + (". The scores stay, because the customer agreed" if (one / "scores.json").exists() else "") + (f". Not ours, so still there: {', '.join(left)}" if left else ""))
        print("Also delete their e-mails and attachments, and any key they gave us")
    else:
        found = trials.overdue(folder)
        for name, what, by, late in found:
            print(f"{name:24} we hold {what}" + (f", {'LATE: ' if late else ''}delete by {by}" if by else ""))
        if any(late for *_, late in found):
            raise SystemExit("Some data should have been deleted already")


def write_trial_report(folder, scenarios, run, calls):
    contact = trials.contact_line(folder)
    write_report(folder / "run", scenarios, run, calls, contact, trials.last_time(folder))
    if not contact:
        print(f"The contact line is EMPTY. Write it in {folder.parent / 'contact.txt'}, then run: takkar trial page {folder}")


def run_trial(folder, key_env=None):
    """The lock is checked first, each time. A stopped run continues, and repeats no finished call."""
    trial, intake, scenarios, planned, confirmed = trials.unlock(folder)
    key = os.environ.get(key_env) if key_env else None
    if key_env and not key:
        raise SystemExit(f"The environment variable {key_env} is empty")
    agent = trials.connect(folder, trial, intake, planned, key)
    out = folder / "run"
    run, calls = open_run(out, describe_run(scenarios, agent, trial["tries"], 0, confirmed), resume=(out / "run.json").exists())
    try:
        test_agent(scenarios, agent, trial["tries"], 0, calls, lambda text: print(text, flush=True))
    except trials.TooManyMessages as reason:
        print(f"STOPPED: {reason}")
    write_trial_report(folder, scenarios, run, calls)
    print(f"Delete their data by {trials.delete_by(folder)}: takkar trial delete {folder} --yes")


def main():
    parser = argparse.ArgumentParser(prog="takkar")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, action, text):
        added = commands.add_parser(name, help=text)
        added.set_defaults(action=action)
        added.add_argument("--scenarios", default="scenarios")
        return added

    run = command("run", run_command, "test an agent")
    run.add_argument("--base-url", help="chat model server, e.g. http://localhost:8080/v1 (default: stub)")
    run.add_argument("--model", default="local")
    run.add_argument("--agent", choices="ABCDE", default=DEMO, help="which version of our demo agent. A is the one from before the fixes")
    run.add_argument("--agent-url", help="someone else's agent: its full OpenAI-style chat address, https only")
    run.add_argument("--agent-model", help="model name to send, if the address needs one")
    run.add_argument("--agent-version", default="", help="its version. We cannot see changes, so name them here")
    run.add_argument("--key-env", help="environment variable that holds the key. Never type the key itself")
    run.add_argument("--session-field", help="the agent remembers the call itself, by this field")
    run.add_argument("--confirmed-by", help="who confirmed that it is a test version with no real effects")
    run.add_argument("--allow-local", action="store_true", help="also allow an agent on this computer, for our own tests")
    run.add_argument("--seeds", "--tries", type=int, default=1, help="tries per scenario, each with its own bad line")
    run.add_argument("--replays", type=int, default=5, help="replays per repair, 0 to skip diagnosis")
    run.add_argument("--parallel", type=int, default=1, choices=range(1, 17), metavar="N", help="calls at once, 1 to 16")
    run.add_argument("--out", default="results/run", help="folder for this run")
    run.add_argument("--resume", action="store_true", help="continue a stopped run")
    command("selftest", selftest_command, "test the fault finder with planted faults")
    page = command("report", report_command, "write the report of a run folder again")
    page.add_argument("folder")
    page.add_argument("--noticed", help="a JSON list of sentences that the page shows outside the score")
    page.add_argument("--by-hand", help="a by-hand/1 file: what a person counted after reading the calls. It stands beside our marks, and changes none")
    own = command("watched", watched_command, "test somebody's open-source agent that we run ourselves, behind an adapter")
    own.add_argument("folder", help="holds config.json and scenarios/")
    own.add_argument("--agent-url", default="http://127.0.0.1:8090/v1/chat/completions", help="where the adapter answers")
    own.add_argument("--hours", type=float, default=2, help="start no new round after this many hours")
    own.add_argument("--out", required=True, help="folder for this run")
    both = command("compare", compare_command, "compare two runs")
    both.add_argument("before")
    both.add_argument("after")
    trial = command("experiment", experiment_command, "compare versions of our agent on frozen scenarios")
    trial.add_argument("plan")
    trial.add_argument("--base-url", help="chat model server (default: stub)")
    trial.add_argument("--model", default="local")
    trial.add_argument("--hours", type=float, default=5, help="start no new round after this many hours")
    trial.add_argument("--out", default="results/experiment", help="folder for this experiment")
    ai = command("ai-calls", ai_calls_command, "calls made by the AI caller. Never pooled with scripted calls")
    ai.add_argument("--base-url", help="the agent's chat model server (default: stub)")
    ai.add_argument("--model", default="local")
    ai.add_argument("--agent", choices="ABCDE", default=DEMO, help="which version of our demo agent")
    ai.add_argument("--caller-url", help="the caller's chat model server (default: stub)")
    ai.add_argument("--caller-model", default="local")
    ai.add_argument("--callers", default="callers", help="folder with goals.json and personalities.json")
    ai.add_argument("--group", type=int, choices=(1, 2), help="1: the first five personalities, 2: callers who switch language")
    ai.add_argument("--tries", type=int, default=1)
    ai.add_argument("--first-seed", type=int, default=0, help="number of the first try. A new number gives new calls")
    ai.add_argument("--out", default="results/ai-calls")
    command("speed", speed_command, "compare the speed of runs made with more calls at once").add_argument("folders", nargs="+")
    one = command("trial", trial_command, "test a customer's agent: new, tests, sheet, run, page, again, delete, or list")
    one.add_argument("step", choices=("new", "tests", "sheet", "run", "page", "again", "delete", "list"))
    one.add_argument("folder", nargs="?", default="trials", help="the trial's folder, or for list the folder that holds all trials")
    one.add_argument("--tests", type=int, default=6, help="new: how many tests we plan")
    one.add_argument("--tries", type=int, default=10, help="new: tries for each test")
    one.add_argument("--delete-days", type=int, default=30, help="new: days after the first call until we delete their data")
    one.add_argument("--sample", action="store_true", help="new: an invented agent on this computer. The report is marked as a sample")
    one.add_argument("--to", help="again: the new folder for the same tests")
    one.add_argument("--version", default="", help="again: the name of the new version")
    one.add_argument("--key-env", help="run: environment variable that holds their key")
    one.add_argument("--everything", action="store_true", help="delete: the scores too, and every version we tested for this customer")
    one.add_argument("--yes", action="store_true", help="delete: really delete")
    again = command("rescore", rescore_command, "mark saved calls again with today's checks")
    again.add_argument("source")
    again.add_argument("target")
    args = parser.parse_args()
    try:
        args.action(args)
    except (FormatError, BlockedAddress, WebError, trials.NotReady) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
