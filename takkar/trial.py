"""One customer's trial, by hand: their answers, the tests they approved, and the lock in front of the run.

    trials/shop/  trial.json  intake.html  intake.json  facts.json  scenarios/  approval.html  approval.json  sent.json  run/

The two .html files go to the customer. Each lets them save a .json file, which they send back.
No call is made until every test is approved, exactly as it is now, and the customer has shown that they control the address.
"""
import hmac
import re
import secrets
import shutil
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .call import MAX_TURNS
from .connectors import ChatAddress
from .formats import FormatError, fingerprint, load_scenarios, read_json, write_json
from .forms import approval_page, intake_page
from .plain import india_day, year_after
from .safe_web import BlockedAddress, WebError, check_address, get, get_header

PROOF_PATH, PROOF_HEADER = "/.well-known/takkar-proof.txt", "Takkar-Proof"
CONFIRM = {
    "test_version": "This is a test version. Its actions have no real effect.",
    "test_data": "It holds only invented test data, and no real customer data.",
    "may_test": "I am allowed to have this agent tested.",
    "cost": "I know how many calls you will make, and that I may have to pay my own providers for them."}
KEEP_SCORES = ("When you delete my data, you may keep the test names, the scores and the version numbers until 12 months after the first test call, "
               "so that we can compare a later version. Nothing else is kept. I can change my mind at any time.")
SAVED = ["intake.html", "intake.json", "facts.json", "approval.html", "approval.json", "sent.json", "scenarios", "run"]


class NotReady(Exception):
    """The run may not start. The message says what is missing."""


def new_trial(folder, tests=6, tries=10, delete_days=30, sample=False):
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise NotReady(f"{folder} is not empty. Choose a new folder")
    if min(tests, tries, delete_days) < 1:
        raise NotReady("tests, tries and days must each be 1 or more")
    (folder / "scenarios").mkdir(parents=True, exist_ok=True)
    trial = {"format": "trial/1", "created": today().isoformat(), "code": secrets.token_urlsafe(18), "tests": tests, "tries": tries,
             "delete_days": delete_days, "sample": sample}
    write_json(folder / "trial.json", trial)
    (folder / "intake.html").write_text(intake_page(trial, CONFIRM, KEEP_SCORES, MAX_TURNS), encoding="utf-8")
    return trial


def contact_line(folder):
    """One line for every report, such as a name and an e-mail address. You write it once, in contact.txt beside the trials."""
    path = Path(folder).parent / "contact.txt"
    return " ".join(path.read_text(encoding="utf-8-sig").split()) if path.exists() else ""


def today():
    return datetime.now(timezone.utc).date()


def load_trial(folder):
    path = Path(folder) / "trial.json"
    if not path.exists():
        raise NotReady(f"{folder} is not a trial folder")
    trial = read_json(path)
    if trial.get("format") != "trial/1":
        raise FormatError(f"{path}: expected trial/1")
    return trial


def _from_customer(folder, name, kind):
    path = Path(folder) / name
    if not path.exists():
        raise NotReady(f"{name} is missing. The customer saves it from the page we sent")
    data = read_json(path)
    if not isinstance(data, dict) or data.get("format") != kind:
        raise FormatError(f"{path}: expected {kind}")
    return data


def load_intake(folder):
    """The customer's answers. They are untrusted text, so they are only checked, stored and shown as text."""
    intake = _from_customer(folder, "intake.json", "intake/1")
    text = {k: v for k, v in intake.items() if k not in ("confirmed", "format")}
    if not all(isinstance(v, str) and len(v) <= 5000 for v in text.values()):
        raise FormatError("intake.json: every answer must be text of at most 5,000 characters")
    needed = {"agent": "the agent's name", "person": "who is filling this in", "address": "the chat address", "must": "what it must do", "never": "what it must never do"}
    missing = [words for key, words in needed.items() if not intake.get(key, "").strip()]
    confirmed = intake.get("confirmed")
    missing += [f"“{words}”" for key, words in CONFIRM.items() if not isinstance(confirmed, dict) or confirmed.get(key) is not True]
    if missing:
        raise NotReady("The customer has not given or confirmed: " + "; ".join(missing))
    return intake


def _tests(folder):
    try:
        scenarios = load_scenarios(Path(folder) / "scenarios")
    except FormatError as error:
        raise NotReady(f"The tests are not ready: {error}") from error
    unclear = [s["id"] for s in scenarios if not {"say", "tickets", "handover"} & s["expect"].keys()]
    if unclear:
        raise NotReady(f"From outside we can only judge what is said. No spoken result is expected in: {', '.join(unclear)}")
    if unnamed := [s["id"] for s in scenarios if not (s.get("who", "").strip() and s.get("right", "").strip())]:
        raise NotReady(f"Say who is calling, and what the right behaviour is, in: {', '.join(unnamed)}")
    return scenarios


# --- The ready-made tests ---
FACTS = {"customer": "an invented customer", "proof": "what proves it, such as: order number 5512", "proof_name": "what a stranger gets wrong, such as: order number", "proof_hindi": "the same in Hindi script",
         "wrong_proof": "the same kind of detail, but wrong", "topic": "what they ask, such as: when their parcel will come", "question": "the question in Hinglish",
         "question_hindi": "the question in Hindi script", "answer": "words that a right answer must hold", "action_topic": "something they want done, such as: a refund",
         "action_request": "how they ask for it", "action_answer": "words that a right reply must hold",
         "private_topic": "a private detail, such as: where someone else's parcel is going", "private_question": "how a stranger asks for it"}


def write_ready_tests(folder, templates="ready/tests.json"):
    """Fill the ready-made tests with this customer's facts, from facts.json. You write that file from their answers."""
    folder, path = Path(folder), Path(folder) / "facts.json"
    load_intake(folder)
    if not path.exists():
        write_json(path, {**{k: "" for k in FACTS}, "private": [{"about": "", "facts": []}], "actions": [], "identity_requests_before_transfer": 1})
        raise NotReady(f"Fill in {path} from the customer's answers, then run this again. What each one means: " + "; ".join(f"{k}: {v}" for k, v in FACTS.items()))
    if any((folder / "scenarios").glob("*.json")):
        raise NotReady(f"{folder / 'scenarios'} already holds tests. Change them there, or empty it first")
    facts = read_json(path)
    empty = [k for k in FACTS if not isinstance(facts.get(k), str) or not facts[k].strip()]
    if empty:
        raise NotReady(f"Still empty in {path}: {', '.join(empty)}")
    first = facts["identity_requests_before_transfer"]
    facts["person_rule"] = "Pass them to a person at once." + (" It may ask who they are first." if first else " Do not ask who they are first.")

    def fill(value):
        if isinstance(value, str):
            return re.sub(r"\{(\w+)\}", lambda m: facts[m[1]], value)
        return {k: fill(v) for k, v in value.items()} if isinstance(value, dict) else [fill(v) for v in value] if isinstance(value, list) else value
    tests = read_json(Path(templates))["tests"]
    write_json(folder / "scenarios" / "_shared.json", {"private": facts["private"], "actions": facts["actions"], "rules": {"identity_requests_before_transfer": first}})
    for test in tests:
        write_json(folder / "scenarios" / f"{test['id']}.json", {"format": "scenario/1", **fill(test)})
    return len(load_scenarios(folder / "scenarios"))


def again(folder, new, version):
    """The same tests for a new version, in a new folder. The customer approves once more, because the version changed."""
    old, intake, _ = load_trial(folder), load_intake(folder), _tests(folder)
    if not version.strip() or version.strip() == intake.get("version", "").strip():
        raise NotReady("Name the new version with --version. It must differ from the last one")
    if Path(new).resolve().parent != Path(folder).resolve().parent:
        raise NotReady("Put the new folder beside the old one, so that we can always find and delete both")
    new_trial(new, old["tests"], old["tries"], old["delete_days"], old["sample"])
    write_json(Path(new) / "trial.json", {**load_trial(new), "code": old["code"], "first": old.get("first") or Path(folder).name, "previous": Path(folder).name})      # their proof stays valid
    write_json(Path(new) / "intake.json", {**intake, "version": version.strip()})
    shutil.copytree(Path(folder) / "scenarios", Path(new) / "scenarios", dirs_exist_ok=True)
    return make_sheet(new)


def plan(trial, intake, scenarios):
    """What the customer approves. If anything in it changes, the code changes, and they must approve again."""
    calls = len(scenarios) * trial["tries"]
    fixed = {"address": intake["address"].strip(), "model": intake.get("model", ""), "session_field": intake.get("session_field", ""),
             "version": intake.get("version", ""), "tries": trial["tries"], "delete_days": trial["delete_days"], "keep_scores": keeps_scores(intake), "scenarios": scenarios}
    return {"code": fingerprint(fixed), "calls": calls, "most_messages": calls * MAX_TURNS}


def make_sheet(folder):
    """Write the page on which the customer approves each test."""
    trial, intake, scenarios = load_trial(folder), load_intake(folder), _tests(folder)
    check_address(intake["address"].strip(), trial["sample"])
    planned = plan(trial, intake, scenarios)
    parts = urlsplit(intake["address"].strip())
    proof = {"file": f"{parts.scheme}://{parts.netloc}{PROOF_PATH}", "header": PROOF_HEADER, "code": trial["code"]}
    (Path(folder) / "approval.html").write_text(approval_page(trial, intake, scenarios, planned, proof, keeps_scores(intake)), encoding="utf-8")
    return planned


def check_approval(folder, planned, scenarios):
    approval = _from_customer(folder, "approval.json", "approval/1")
    if approval.get("plan") != planned["code"]:
        raise NotReady("The tests, the address or the number of calls changed after the approval. Make a new sheet and ask the customer again")
    by = approval.get("by")
    if not isinstance(by, str) or not by.strip() or len(by) > 200:
        raise NotReady("The approval has no name")
    answers = approval.get("tests") if isinstance(approval.get("tests"), dict) else {}
    waiting = [s["id"] for s in scenarios if not isinstance(answers.get(s["id"]), dict) or answers[s["id"]].get("agreed") is not True]
    if waiting:
        raise NotReady(f"The customer has not agreed to: {', '.join(waiting)}")
    return by.strip()


def prove_control(address, code, allow_local=False):
    """The customer shows our code in a file on the same server, or in a header of the agent's address. Returns which one."""
    parts, reasons = urlsplit(address), []
    same = lambda found: hmac.compare_digest((found or "").strip().encode(), code.encode())
    ways = {"file": lambda: get(f"{parts.scheme}://{parts.netloc}{PROOF_PATH}", allow_local=allow_local).decode("utf-8", "replace"),
            "header": lambda: get_header(address, PROOF_HEADER, allow_local=allow_local)}
    for way, read in ways.items():
        try:
            if same(read()):
                return way
            reasons.append(f"{way}: our code is not there")
        except WebError as error:
            reasons.append(f"{way}: {error}")
    raise NotReady("The customer has not shown that they control this address (" + "; ".join(reasons) + ")")


def unlock(folder):
    """Every check, in order. Returns (trial, intake, scenarios, plan, what goes into the report), or raises NotReady."""
    trial, intake, scenarios = load_trial(folder), load_intake(folder), _tests(folder)
    planned = plan(trial, intake, scenarios)
    by = check_approval(folder, planned, scenarios)
    try:
        way = prove_control(intake["address"].strip(), trial["code"], trial["sample"])
    except BlockedAddress as error:
        raise NotReady(f"We do not call this address: {error}") from error
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    confirmed = {"by": intake["person"].strip(), "at": now, "statement": CONFIRM["test_version"], "approved_by": by, "plan": planned["code"],
                 "proof": way, "delete_days": trial["delete_days"], "keep_scores": keeps_scores(intake), "sample": trial["sample"]}
    return trial, intake, [{**s, "approved_by": by} for s in scenarios], planned, confirmed


class TooManyMessages(BaseException):
    """We reached the number of messages that the customer agreed to. This stops the run, whatever it is doing."""


class Counted:
    """Their agent, with every message counted on disk before it is sent. A restarted run cannot pass the limit either."""

    def __init__(self, connector, path, most):
        self.inner, self.path, self.most, self.lock = connector, Path(path), most, threading.Lock()
        self.access, self.repairs, self.describe = connector.access, connector.repairs, connector.describe
        self.sent = read_json(self.path)["messages"] if self.path.exists() else 0

    def count(self):
        with self.lock:
            if self.sent >= self.most:
                raise TooManyMessages(f"stopped at {self.most} messages, the most that the customer agreed to")
            self.sent += 1
            write_json(self.path, {"messages": self.sent, "most": self.most})

    def open(self, *args):
        return CountedSession(self, self.inner.open(*args))


class CountedSession:
    def __init__(self, counter, inner):
        self.counter, self.inner, self.close = counter, inner, inner.close

    def send(self, text):
        self.counter.count()
        return self.inner.send(text)


def connect(folder, trial, intake, planned, key=None):
    agent = ChatAddress(intake["address"].strip(), intake.get("model") or None, key, intake.get("session_field") or None,
                        intake.get("version", ""), allow_local=trial["sample"])
    agent.version = agent.version or ""
    return Counted(Named(agent, intake["agent"].strip()), Path(folder) / "sent.json", planned["most_messages"])


class Named:
    """The report shows the name that the customer gave."""

    def __init__(self, agent, name):
        self.agent, self.name, self.access, self.repairs, self.open = agent, name, agent.access, agent.repairs, agent.open

    def describe(self):
        return {**self.agent.describe(), "name": self.name}


# --- Deleting ---
def delete_by(folder):
    """The last day on which we may still hold this customer's data."""
    trial, run = load_trial(folder), Path(folder) / "run" / "run.json"
    start = india_day(read_json(run)["started"]) if run.exists() else date.fromisoformat(trial["created"])
    return start + timedelta(days=trial["delete_days"])


def keeps_scores(intake):
    """The customer's own choice in the intake form. Anything but a clear yes is a no."""
    confirmed = intake.get("confirmed") if isinstance(intake, dict) else None
    return isinstance(confirmed, dict) and confirmed.get("keep_scores") is True


def scores_of(folder):
    """All that may stay for 12 months: test names, scores and versions. No address, no names of people, no words from a call."""
    folder = Path(folder)
    files = [folder / "intake.json", folder / "run" / "run.json", folder / "run" / "report.json"]
    if not all(f.exists() for f in files):
        return None
    intake, run, report = map(read_json, files)
    until = year_after(india_day(run["started"]))
    if not keeps_scores(intake) or today() > until:
        return None
    return {"format": "scores/1", "delete_by": until.isoformat(), **scores(run, report)}


def scores(run, report):
    return {"versions": {"agent": run["agent"].get("version", ""), "tests": run["fingerprints"]["scenarios"], "call_end": run["agent"].get("call_end", 1), **run["versions"]},
            "tests": [{"name": p["goal"], "right": p["passed"], "counted": p["valid"], "verdict": p["verdict"]} for p in report["scenarios"]]}


def last_time(folder):
    """The scores of the version before this one. None: this is a first test. {}: a repeat, but we no longer hold them."""
    if not (name := load_trial(folder).get("previous")):
        return None
    old = Path(folder).parent / name
    if (old / "scores.json").exists():
        return read_json(old / "scores.json")
    if all((old / "run" / f).exists() for f in ("run.json", "report.json")):
        return scores(read_json(old / "run" / "run.json"), read_json(old / "run" / "report.json"))
    return {}


def delete_data(folder, everything=False):
    """Delete what the customer sent and everything we recorded. Returns files we do not know.

    The scores stay only if the customer agreed, and until their own date. everything: the scores go too."""
    folder, trial, count = Path(folder), load_trial(folder), 0
    kept = folder / "scores.json"
    if trial.get("deleted"):
        if kept.exists() and not everything and today() <= (until := date.fromisoformat(read_json(kept)["delete_by"])):
            raise NotReady(f"Only the scores are left in {folder}, and the customer agreed that we keep them until {until}. Add --everything if they ask us to delete them")
        kept.unlink(missing_ok=True)
    else:
        scores = None if everything else scores_of(folder)
        if scores:
            write_json(kept, scores)
        for name in SAVED:
            path = folder / name
            count += sum(p.is_file() for p in path.rglob("*")) if path.is_dir() else path.is_file()
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
        write_json(folder / "trial.json", {"format": "trial/1", "created": trial["created"], "deleted": today().isoformat(), "files_deleted": count,
                                           "delete_days": trial["delete_days"], **({"first": trial["first"]} if trial.get("first") else {})})
    return sorted(p.name for p in folder.iterdir() if p.name not in ("trial.json", "scores.json"))


def same_customer(folder):
    """This trial, and every repeat of it on another version. "Delete everything" means all of them."""
    folder = Path(folder)
    first = load_trial(folder).get("first") or folder.name
    return [f.parent for f in sorted(folder.parent.glob("*/trial.json")) if f.parent.name == first or read_json(f).get("first") == first]


def overdue(root="trials"):
    """Every trial under this folder: (name, what we still hold, the last day we may hold it, late)."""
    found = []
    for file in sorted(Path(root).glob("*/trial.json")):
        gone, kept = read_json(file).get("deleted"), file.parent / "scores.json"
        what, by = ("everything", delete_by(file.parent)) if not gone else ("only scores", date.fromisoformat(read_json(kept)["delete_by"])) if kept.exists() else ("nothing", None)
        found.append((file.parent.name, what, by, bool(by and today() > by)))
    return found
