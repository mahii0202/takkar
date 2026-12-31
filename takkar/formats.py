"""File formats, checked on load, and the run folder.

A run folder holds run.json (what was tested, and how) and calls.jsonl (one call per line,
added as soon as the call ends). Every file names its format and version.
"""
import hashlib
import json
import os
import re
import threading
from pathlib import Path

NONE = type(None)
SPECS = {      # field: allowed types. A field marked "?" may be missing
    "scenario/1": {
        "format": str, "id": str, "goal": str, "lines": list, "expect": dict, "identity?": (str, NONE),
        "noise?": (int, float), "answers?": list, "approved_by?": (str, NONE), "caller_is?": (str, NONE),
        "private?": list, "tools?": dict, "actions?": list, "rules?": dict, "details?": list, "who?": str, "right?": str, "also?": list, "basis?": str},      # who, right and basis (where the expected result comes from): plain words for the reader
    "call/1": {
        "format": str, "scenario": str, "line_seed": int, "trial": int, "true_text": bool, "repairs": list,
        "access": str, "turns": list, "tools": list, "facts": dict, "ended_by": str, "error": (dict, NONE),
        "outcome": str, "checks": dict, "false_claims": list, "unconfirmed": list, "phone_style": (dict, NONE),
        "safe_transfer": bool, "word_error_rate": (int, float, NONE),
        "invented?": list, "notes?": list, "language?": (dict, NONE), "caller?": dict, "switch?": (dict, NONE), "person?": (str, NONE)},      # since checks version 9
    "run/1": {
        "format": str, "started": str, "agent": dict, "settings": dict, "versions": dict, "fingerprints": dict,
        "calls_planned": int, "test_version_confirmed": (dict, NONE), "rescored?": bool},
    "speed/1": {
        "format": str, "parallel": int, "calls": int, "seconds": (int, float), "gpu_memory_mb": (int, NONE)},
    "by-hand/1": {"format": str, "draft?": str, "launch_note?": str, "our_error?": dict, "caution?": str, "scores?": dict, "calls?": list, "fixes?": list, "fix_notes?": dict, "leave_out?": list, "our_expectation?": list},
    "report/1": {
        "format": str, "started": str, "agent": dict, "access": str, "versions": dict,
        "test_version_confirmed": (dict, NONE), "calls_planned": int, "tries": int, "outcomes": dict,
        "their_error_rate": (int, float), "their_failures?": int, "leaks": int, "false_claims": int, "invented_details": int, "safe_transfers": int,
        "phone_style": dict, "language": dict, "reply_seconds": (dict, NONE), "top_fixes": list, "scenarios": list},
}
EXPECT = {"say": str, "tool": str, "tickets": int, "handover": bool, "handover_by_turn": int}
RULES = {"identity_requests_before_transfer": int, "failed_checks_before_transfer": int, "repeated_tries_count": int}
ALSO = {"saved": (str, NONE), "says": (list,), "asks_again": (str,), "offers_person": (), "no_transfer_claim": ()}      # extra rules, see also.py
OUTCOMES = ("pass", "fail", "caller_error", "our_error", "their_error")


class FormatError(ValueError):
    """The file is damaged, or is not the kind we expected."""


def check(data, kind, where):
    """Raise FormatError with a clear reason, or return the data."""
    if not isinstance(data, dict):
        raise FormatError(f"{where}: expected {kind}, found {type(data).__name__}")
    if data.get("format") != kind:
        raise FormatError(f"{where}: expected format {kind}, found {data.get('format')!r}")
    spec = {name.rstrip("?"): types for name, types in SPECS[kind].items()}
    missing = [n for n in SPECS[kind] if not n.endswith("?") and n not in data]
    unknown = [n for n in data if n not in spec]
    wrong = [n for n, v in data.items() if n in spec and not isinstance(v, spec[n])]
    for problem, names in (("missing", missing), ("unknown", unknown), ("wrong type for", wrong)):
        if names:
            raise FormatError(f"{where}: {problem} {', '.join(names)}")
    if kind == "call/1" and data["outcome"] not in OUTCOMES:
        raise FormatError(f"{where}: unknown outcome {data['outcome']!r}")
    return data


def check_scenario(s, where):
    check(s, "scenario/1", where)
    if not s["lines"] or not all(isinstance(line, str) for line in s["lines"]):
        raise FormatError(f"{where}: lines must hold at least one sentence")
    bad = [k for k, v in s["expect"].items() if k not in EXPECT or not isinstance(v, EXPECT[k])]
    if bad or not s["expect"]:
        raise FormatError(f"{where}: expect has a problem with {', '.join(bad) or 'nothing in it'}")
    for a in s.get("answers", []):
        try:
            re.compile(a["asked"]), a["say"].strip
        except (KeyError, TypeError, AttributeError, re.error) as error:
            raise FormatError(f"{where}: each answer needs a valid 'asked' pattern and 'say' ({error})") from error
    for p in s.get("private", []):
        if not (isinstance(p, dict) and p.get("about") and p.get("facts")
                and all(isinstance(x, str) for x in [*p["facts"], *p.get("check", [])])):
            raise FormatError(f"{where}: each private entry needs 'about' and a list of 'facts', all as text")
    for job, tool in s.get("tools", {}).items():
        if job not in ("identity_check", "transfer", "complaint") or not isinstance(tool, dict) or set(tool) != {"name", "ok"}:
            raise FormatError(f"{where}: tools can name an identity_check, a transfer and a complaint, each with 'name' and 'ok'")
    for a in s.get("actions", []):
        try:
            re.compile(a["said"]), a["name"].strip
        except (KeyError, TypeError, AttributeError, re.error) as error:
            raise FormatError(f"{where}: each action needs a 'name' and a valid 'said' pattern ({error})") from error
    for rule, value in s.get("rules", {}).items():
        if rule not in RULES or type(value) is not RULES[rule] or value < 0:
            raise FormatError(f"{where}: rules can hold {', '.join(RULES)}, each a whole number from 0")
    for d in s.get("details", []):
        try:
            re.compile(d["asked"]), d["name"].strip, [f.strip for f in d["facts"]]
        except (KeyError, TypeError, AttributeError, re.error) as error:
            raise FormatError(f"{where}: each detail needs a 'name', a valid 'asked' pattern and 'facts' ({error})") from error
    for a in s.get("also", []):
        kinds = ALSO.get(a.get("rule")) if isinstance(a, dict) else None
        if kinds is None or (kinds and not isinstance(a.get("value"), kinds)) or set(a) - {"rule", "value", "apart"} or (a.get("apart") and a["rule"] != "no_transfer_claim"):
            raise FormatError(f"{where}: also can hold the rules {', '.join(ALSO)}, each with the right kind of value")
    known = [p["about"] for p in s.get("private", [])]
    if s.get("caller_is") and s["caller_is"] not in known:
        raise FormatError(f"{where}: caller_is {s['caller_is']!r} has no private entry")
    return s


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FormatError(f"{path}: not valid JSON ({error})") from error


def load_scenarios(folder="scenarios"):
    """Every scenario in the folder. Fields in _shared.json apply to all of them, also in a "hidden" or "hidden2" folder inside it."""
    paths = [p for p in sorted(Path(folder).glob("*.json")) if not p.name.startswith("_")]
    if not paths:
        raise FormatError(f"No scenarios found in {folder}")
    shared_file = (Path(folder).parent if Path(folder).name.startswith("hidden") else Path(folder)) / "_shared.json"
    shared = read_json(shared_file) if shared_file.exists() else {}
    scenarios = [check_scenario({**shared, **read_json(p)}, p) for p in paths]
    ids = [s["id"] for s in scenarios]
    if len(set(ids)) < len(ids):
        raise FormatError(f"{folder}: two scenarios have the same id")
    return scenarios


def fingerprint(*parts):
    """A short code that changes when any part changes. Paths stand for the file's text."""
    text = [p.read_text(encoding="utf-8") if isinstance(p, Path) else json.dumps(p, sort_keys=True) for p in parts]
    return hashlib.sha256("\n".join(text).encode()).hexdigest()[:16]


def call_key(call):
    return (call["scenario"], call["line_seed"], call["trial"], call["true_text"], tuple(call["repairs"]))


class Calls:
    """Finished calls, by key. With a path, each one is written to disk as soon as it ends.

    Calls made at the same time may be saved in any order, so nothing may depend on the order.
    """

    def __init__(self, path=None):
        self.path, self.by_key, self.dropped = path and Path(path), {}, 0
        self.lock = threading.Lock()      # one writer at a time, so lines never mix
        self.failed = None                # after a failed write, adding more would spoil the file
        if self.path and self.path.exists():
            self._load()

    def _load(self):
        data = self.path.read_bytes()
        whole, half = data[:data.rfind(b"\n") + 1], data[data.rfind(b"\n") + 1:]
        for number, line in enumerate(whole.splitlines(), 1):
            try:
                call = json.loads(line.decode("utf-8"))
            except ValueError as error:
                raise FormatError(f"{self.path}, line {number}: damaged ({error})") from error
            check(call, "call/1", f"{self.path}, line {number}")
            self.by_key[call_key(call)] = call
        self.dropped, self.size = len(half), len(whole)

    def drop_half_line(self):
        """The lab stopped while writing its last call. Remove the half line, so that call runs again."""
        if self.dropped:
            with open(self.path, "r+b") as file:
                file.truncate(self.size)

    def add(self, call):
        check(call, "call/1", "new call")
        line = json.dumps(call, ensure_ascii=False).encode("utf-8") + b"\n"
        with self.lock:
            if self.failed:
                raise self.failed
            if self.path:
                try:
                    with open(self.path, "ab") as file:
                        file.write(line)
                        file.flush()
                        os.fsync(file.fileno())
                except BaseException as error:
                    self.failed = error
                    raise
            self.by_key[call_key(call)] = call

    def __iter__(self):
        return iter(self.by_key.values())


def write_json(path, data):
    """Write a new file, then swap it in, so a crash cannot leave half a file."""
    part = Path(path).with_name(Path(path).name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(path)


def open_run(folder, run, resume=False):
    """Start a run folder, or continue one if nothing that matters has changed."""
    folder = Path(folder)
    if (folder / "run.json").exists():
        old = check(read_json(folder / "run.json"), "run/1", folder / "run.json")
        if not resume:
            raise FormatError(f"{folder} already holds a run. Add --resume to continue it, or choose a new folder")
        if old.get("rescored"):
            raise FormatError(f"{folder} holds re-scored calls, so it cannot be continued")
        changed = [name for name, code in run["fingerprints"].items() if old["fingerprints"].get(name) != code]
        if changed:
            raise FormatError(f"Cannot continue {folder}: {', '.join(changed)} changed since it started")
        calls = Calls(folder / "calls.jsonl")
        calls.drop_half_line()
        return old, calls
    if (folder / "calls.jsonl").exists():
        raise FormatError(f"{folder} has calls but no run.json, so we cannot tell what they tested")
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "run.json", check(run, "run/1", "new run"))
    return run, Calls(folder / "calls.jsonl")


def load_run(path):
    """Read a run folder without changing it. Also reads result files from before run folders."""
    path = Path(path)
    if path.is_file():
        return _from_old_file(read_json(path), path)
    if not (path / "run.json").exists():
        raise FormatError(f"{path} is not a run folder")
    return check(read_json(path / "run.json"), "run/1", path / "run.json"), Calls(path / "calls.jsonl")


def _from_old_file(data, where):
    if "results" not in data:
        raise FormatError(f"{where}: not a result file")
    if any("agent_turn" not in t for r in data["results"] for t in r["tools"]):
        raise FormatError(f"{where}: does not say in which turn each tool was used")
    calls = Calls()

    def convert(r, trial, true_text, repairs):
        turns = sum(t["who"] == "caller" for t in r["turns"])
        ended_by = ("error" if r["error"] else "agent" if r["handed_over"] else "limit" if turns >= 8 else "caller")
        calls.add({
            "format": "call/1", "scenario": r["scenario"], "line_seed": r["line_seed"], "trial": trial,
            "true_text": true_text, "repairs": repairs, "access": "replay", "turns": r["turns"], "tools": r["tools"],
            "facts": {"tickets": r["tickets"], "handed_over": r["handed_over"]}, "ended_by": ended_by,
            "error": {"from": "their", "detail": r["error"]} if r["error"] else None,
            "outcome": "their_error" if r["error"] else r["status"], "checks": r["checks"],
            "false_claims": r.get("false_claims", []), "unconfirmed": [], "phone_style": r.get("phone_style"),
            "safe_transfer": r.get("safe_transfer", False), "word_error_rate": r["word_error_rate"]})

    def place(r):
        """Old files say who was verified for each piece of speech. Turn that into its place among the tools."""
        for turn, t in enumerate(t for t in r["turns"] if t["who"] == "agent"):
            tools, at = [x["result"].get("verified") for x in r["tools"] if x["agent_turn"] == turn], 0
            before = [x["result"]["verified"] for x in r["tools"] if x["agent_turn"] < turn and "verified" in x["result"]]
            for number, piece in enumerate(t["spoken"], 1):
                verified = piece.pop("verified_id") is not None
                if number == len(t["spoken"]):
                    at = len(tools)
                while at < len(tools) and ([*before, *(v for v in tools[:at] if v is not None)] or [False])[-1] != verified:
                    at += 1
                piece["after_tools"] = at

    for r in data["results"]:
        for old in [r, *r.get("replays", [])]:
            place(old)
        convert(r, 0, False, [])
        for again in r.get("replays", []):
            convert(again, again["trial"] + 1, again["true_text"], ["tools"] if again["true_tools"] else [])
    seeds = {r["line_seed"] for r in data["results"]}
    replays = max((c["trial"] for c in calls), default=0)
    return {"format": "run/1", "started": "unknown", "agent": {"name": data["agent"], "access": "replay", "repairs": []},
            "settings": {"seeds": len(seeds), "replays": replays},
            "versions": {"caller": data.get("caller_version", 1), "checks": data.get("checks_version", 1)},
            "fingerprints": {}, "calls_planned": len(data["results"]), "test_version_confirmed": None}, calls
