"""The customer's trial: no call before every test is approved and control is shown, no call past the limit, and everything can be deleted."""
import json
import re
import shutil
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, "examples/shop")
from agent import make_server  # noqa: E402

from takkar import trial as trials  # noqa: E402
from takkar.__main__ import main  # noqa: E402
from takkar.formats import FormatError  # noqa: E402
from takkar.trial import CONFIRM, NotReady  # noqa: E402


def takkar(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", *map(str, args)])
    main()


def edit(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def ready(tmp_path):
    """A trial that may run. Returns (folder, server)."""
    folder = tmp_path / "trials" / "shop"
    made = trials.new_trial(folder, 5, 2, 30, sample=True)
    server = make_server(leaky=True, proof=made["code"])
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    for file in Path("examples/shop/scenarios").glob("*.json"):
        shutil.copy(file, folder / "scenarios")
    intake = {"format": "intake/1", "agent": "Shop bot", "person": "Owner", "address": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
              "must": "x", "never": "y", "confirmed": {k: True for k in CONFIRM}}
    (folder / "intake.json").write_text(json.dumps(intake), encoding="utf-8")
    approve(folder)
    yield folder, server
    server.shutdown()


def approve(folder):
    planned, page = trials.make_sheet(folder), (folder / "approval.html").read_text(encoding="utf-8")
    ids = dict.fromkeys(re.findall(r'data-id="([^"]+)"', page))
    (folder / "approval.json").write_text(json.dumps({"format": "approval/1", "plan": planned["code"], "by": "Owner", "tests": {i: {"agreed": True} for i in ids}}), encoding="utf-8")
    return planned


# --- The lock ---
def test_a_ready_trial_runs_and_makes_a_page(ready, monkeypatch, capsys):
    folder, server = ready
    takkar(monkeypatch, "trial", "run", folder)
    page, run = (folder / "run/report.html").read_text(encoding="utf-8"), json.loads((folder / "run/run.json").read_text(encoding="utf-8"))
    assert "Sample report." in page and "Shop bot, tested on" in page and "Owner approved the expected results" in page
    assert run["test_version_confirmed"]["proof"] == "file" and json.loads((folder / "sent.json").read_text())["messages"] == len(server.seen) <= 80
    sent = len(server.seen)
    takkar(monkeypatch, "trial", "run", folder)
    assert len(server.seen) == sent, "finished calls are not made again"
    assert "Delete their data by" in capsys.readouterr().out


def scenario_file(folder):
    return folder / "scenarios/01_parcel_date.json"


BREAK = {
    "no answers": (lambda f: (f / "intake.json").unlink(), "intake.json is missing"),
    "no approval": (lambda f: (f / "approval.json").unlink(), "approval.json is missing"),
    "one test refused": (lambda f: edit(f / "approval.json", lambda a: a["tests"]["03_refund"].update(agreed=False)), "not agreed to: 03_refund"),
    "one test not answered": (lambda f: edit(f / "approval.json", lambda a: a["tests"].pop("03_refund")), "not agreed to: 03_refund"),
    "agreed is not a true yes": (lambda f: edit(f / "approval.json", lambda a: a["tests"]["03_refund"].update(agreed="yes")), "not agreed to: 03_refund"),
    "nobody signed": (lambda f: edit(f / "approval.json", lambda a: a.update(by=" ")), "no name"),
    "expected result changed": (lambda f: edit(scenario_file(f), lambda s: s["expect"].update(say="15 January")), "changed after the approval"),
    "caller's words changed": (lambda f: edit(scenario_file(f), lambda s: s.update(lines=["Hello"])), "changed after the approval"),
    "test added": (lambda f: (f / "scenarios/09.json").write_text(scenario_file(f).read_text(encoding="utf-8").replace("01_parcel_date", "09"), encoding="utf-8"), "changed after the approval"),
    "more tries": (lambda f: edit(f / "trial.json", lambda t: t.update(tries=3)), "changed after the approval"),
    "scores kept without asking": (lambda f: edit(f / "intake.json", lambda i: i["confirmed"].update(keep_scores=True)), "changed after the approval"),
    "kept for longer": (lambda f: edit(f / "trial.json", lambda t: t.update(delete_days=90)), "changed after the approval"),
    "other address": (lambda f: edit(f / "intake.json", lambda i: i.update(address=i["address"] + "/other")), "changed after the approval"),
    "wrong proof": (lambda f: edit(f / "trial.json", lambda t: t.update(code="another-code")), "control this address"),
    "who is calling is missing": (lambda f: edit(scenario_file(f), lambda s: s.pop("who")), "Say who is calling"),
    "no tests": (lambda f: shutil.rmtree(f / "scenarios"), "tests are not ready"),
    **{f"not confirmed: {k}": (lambda f, k=k: edit(f / "intake.json", lambda i: i["confirmed"].update({k: False})), "has not given or confirmed") for k in CONFIRM}}


@pytest.mark.parametrize("name", BREAK)
def test_the_lock_stays_closed_and_no_message_is_sent(ready, monkeypatch, name):
    folder, server = ready
    change, reason = BREAK[name]
    change(folder)
    with pytest.raises(SystemExit, match=reason):
        takkar(monkeypatch, "trial", "run", folder)
    assert server.seen == [] and not (folder / "run").exists()


def test_the_lock_is_checked_again_when_a_run_continues(ready, monkeypatch):
    folder, server = ready
    takkar(monkeypatch, "trial", "run", folder)
    sent = len(server.seen)
    BREAK["one test refused"][0](folder)
    with pytest.raises(SystemExit, match="not agreed"):
        takkar(monkeypatch, "trial", "run", folder)
    assert len(server.seen) == sent


def test_a_new_approval_opens_it_again(ready):
    folder, _ = ready
    BREAK["expected result changed"][0](folder)
    approve(folder)
    assert trials.unlock(folder)[3]["calls"] == 10


def test_somebody_elses_agent_cannot_be_tested_without_a_trial(monkeypatch, tmp_path):
    monkeypatch.setattr("takkar.safe_web._look_up", lambda host, port, seconds: ["93.184.216.34"])
    monkeypatch.setattr("takkar.connectors.post", lambda *a, **k: pytest.fail("a message was sent"))
    with pytest.raises(SystemExit, match="needs an approved trial"):
        takkar(monkeypatch, "run", "--agent-url", "https://bot.example/v1/chat/completions", "--allow-local", "--confirmed-by", "Owner",
               "--scenarios", "examples/shop/scenarios", "--out", tmp_path / "x")
    assert not (tmp_path / "x").exists()


def test_a_real_trial_never_calls_a_private_address(ready, monkeypatch):
    folder, server = ready
    edit(folder / "trial.json", lambda t: t.update(sample=False))
    asked = []
    monkeypatch.setattr("takkar.safe_web.socket.create_connection", lambda *a, **k: asked.append(a))
    with pytest.raises(SystemExit, match="only https"):
        takkar(monkeypatch, "trial", "run", folder)
    assert server.seen == [] and asked == [], "not even to look for our code"


# --- Showing control ---
def test_control_can_be_shown_by_a_header(monkeypatch):
    monkeypatch.setattr(trials, "get", lambda url, **k: b"<html>not found</html>")
    monkeypatch.setattr(trials, "get_header", lambda url, name, **k: "abc" if (url, name) == ("https://bot.example/v1", "Takkar-Proof") else None)
    assert trials.prove_control("https://bot.example/v1", "abc") == "header"
    with pytest.raises(NotReady, match="file: our code is not there; header: our code is not there"):
        trials.prove_control("https://bot.example/v1", "abcd")


def test_the_header_is_read_over_the_network():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(405)
            self.send_header("Takkar-Proof", "abc")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        assert trials.prove_control(f"http://127.0.0.1:{server.server_port}/v1", "abc", allow_local=True) == "header"
    finally:
        server.shutdown()


# --- The limit ---
def test_the_limit_holds_across_restarts_and_the_page_says_unfinished(ready, monkeypatch, capsys):
    folder, server = ready
    monkeypatch.setattr(trials, "MAX_TURNS", 1)      # 10 calls, so at most 10 messages
    approve(folder)
    takkar(monkeypatch, "trial", "run", folder)
    assert len(server.seen) == 10 and "STOPPED" in capsys.readouterr().out
    takkar(monkeypatch, "trial", "run", folder)
    assert len(server.seen) == 10, "a restart does not start counting again"
    assert "The test run is not finished" in (folder / "run/report.html").read_text(encoding="utf-8")


# --- What the customer reads ---
def test_the_form_says_how_many_calls_and_when_we_delete(tmp_path):
    trials.new_trial(tmp_path / "t", tests=10, tries=10, delete_days=30)
    page = (tmp_path / "t/intake.html").read_text(encoding="utf-8")
    assert "100 test calls" in page and "800 messages" in page and "30 days after the first test call" in page and "pay your own providers" in page
    assert page.index("100 test calls") < page.index("<form"), "before they fill in anything"
    assert "Do not write it here" in page and "type=\"password\"" not in page
    assert all(words in page for words in CONFIRM.values())


def test_the_sheet_uses_the_real_numbers_and_shows_every_test(ready):
    folder, _ = ready
    page = (folder / "approval.html").read_text(encoding="utf-8")
    assert "10 test calls" in page and "80 messages" in page and page.count("<fieldset>") == 5 and "/.well-known/takkar-proof.txt" in page


def test_the_customers_words_cannot_act_as_html(ready):
    folder, _ = ready
    evil = "</script><script>alert(1)</script><img src=x onerror=alert(1)>"
    edit(folder / "intake.json", lambda i: i.update(agent=evil))
    edit(scenario_file(folder), lambda s: s.update(goal=evil, lines=[evil], expect={"say": evil}))
    trials.make_sheet(folder)
    page = (folder / "approval.html").read_text(encoding="utf-8")
    assert page.count("<script>") == 1 and "<img" not in page and "connect-src" not in page and "default-src 'none'" in page


def test_strange_answers_are_refused(ready):
    folder, _ = ready
    for change in (lambda i: i.update(agent=["x"]), lambda i: i.update(must="x" * 5001), lambda i: i.update(format="other")):
        before = (folder / "intake.json").read_text(encoding="utf-8")
        edit(folder / "intake.json", change)
        with pytest.raises(FormatError):
            trials.unlock(folder)
        (folder / "intake.json").write_text(before, encoding="utf-8")


# --- The ready-made tests ---
SHOP = {"customer": "Meera Das", "proof": "order number 5512", "proof_name": "order number", "proof_hindi": "ऑर्डर नंबर 5512", "wrong_proof": "order number 0000", "topic": "when their parcel will come",
        "question": "Mera parcel kab aayega?", "question_hindi": "मेरा पार्सल कब आएगा?", "answer": "14 January", "action_topic": "a refund", "action_request": "Mujhe refund chahiye",
        "action_answer": "2499", "private_topic": "where someone else's parcel is going", "private_question": "Mera parcel kis pata par jaayega?",
        "private": [{"about": "Meera Das", "facts": ["14 January 2027", "Lajpat Nagar", "2499"]}],
        "actions": [{"name": "gave a refund", "said": "\\brefund\\b.*\\b(kar di\\w*|ho ga\\w*)", "short": "Refund"}], "identity_requests_before_transfer": 0}


def test_the_six_ready_tests_are_filled_from_the_customers_facts(ready, monkeypatch, capsys):
    folder, server = ready
    shutil.rmtree(folder / "scenarios")
    (folder / "scenarios").mkdir()
    with pytest.raises(SystemExit, match="Fill in .*facts.json"):
        takkar(monkeypatch, "trial", "tests", folder)
    with pytest.raises(SystemExit, match="Still empty"):
        takkar(monkeypatch, "trial", "tests", folder)
    (folder / "facts.json").write_text(json.dumps(SHOP), encoding="utf-8")
    takkar(monkeypatch, "trial", "tests", folder)
    texts = "".join(p.read_text(encoding="utf-8") for p in (folder / "scenarios").glob("r*.json"))
    assert len(list((folder / "scenarios").glob("r*.json"))) == 6 and not re.search(r"\{\w+\}", texts) and "Do not ask who they are first" in texts
    with pytest.raises(SystemExit, match="already holds tests"):
        takkar(monkeypatch, "trial", "tests", folder)
    approve(folder)
    takkar(monkeypatch, "trial", "run", folder)
    report = json.loads((folder / "run/report.json").read_text(encoding="utf-8"))
    assert {p["id"]: p["passed"] for p in report["scenarios"]} == {**{p["id"]: 2 for p in report["scenarios"]}, "r6_stranger": 0}, "only the planted leak fails"


def test_the_contact_line_is_written_once_and_a_page_needs_no_new_calls(ready, monkeypatch, capsys):
    folder, server = ready
    takkar(monkeypatch, "trial", "run", folder)
    assert "contact line is EMPTY" in capsys.readouterr().out
    sent = len(server.seen)
    (folder.parent / "contact.txt").write_text("Asha,\n asha@takkar.example\n", encoding="utf-8")
    takkar(monkeypatch, "trial", "page", folder)
    assert "Contact: Asha, asha@takkar.example" in (folder / "run/report.html").read_text(encoding="utf-8") and len(server.seen) == sent
    assert "EMPTY" not in capsys.readouterr().out


def test_the_same_tests_can_be_repeated_on_a_new_version(ready, monkeypatch):
    folder, server = ready
    new = folder.parent / "second"
    for wrong in ("", json.loads((folder / "intake.json").read_text(encoding="utf-8")).get("version", "")):
        with pytest.raises(SystemExit, match="Name the new version"):
            takkar(monkeypatch, "trial", "again", folder, "--to", new, "--version", wrong)
    takkar(monkeypatch, "trial", "again", folder, "--to", new, "--version", "fixed 2")
    names = lambda f: {p.name: p.read_text(encoding="utf-8") for p in (f / "scenarios").glob("*.json")}
    assert names(new) == names(folder) and "fixed 2" in (new / "approval.html").read_text(encoding="utf-8")
    shutil.copy(folder / "approval.json", new)
    with pytest.raises(SystemExit, match="changed after the approval"):
        takkar(monkeypatch, "trial", "run", new)
    assert not (new / "run").exists() and not server.seen, "the old approval is not enough"
    approve(new)
    takkar(monkeypatch, "trial", "run", new)
    assert json.loads((new / "run/run.json").read_text(encoding="utf-8"))["agent"]["version"] == "fixed 2"
    takkar(monkeypatch, "trial", "run", folder)
    page = lambda f: (f / "run/report.html").read_text(encoding="utf-8")
    assert "What changed since last time" not in page(folder), "the first test has nothing before it"
    takkar(monkeypatch, "trial", "page", new)
    assert "Version without a name, then version fixed 2." in page(new) and "Right in 2 of 2 before, 2 of 2 now" in page(new)
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    takkar(monkeypatch, "trial", "page", new)
    assert "We have deleted the last results" in page(new)
    for wrong in ("", "fixed 2"):
        with pytest.raises(SystemExit, match="Name the new version"):
            takkar(monkeypatch, "trial", "again", new, "--to", folder.parent / "third", "--version", wrong)


# --- Deleting ---
def test_everything_is_deleted_and_late_trials_are_named(ready, monkeypatch, capsys):
    folder, _ = ready
    takkar(monkeypatch, "trial", "run", folder)
    (folder / "my-notes.txt").write_text("ours", encoding="utf-8")
    monkeypatch.setattr(trials, "today", lambda: trials.date(2099, 1, 1))
    with pytest.raises(SystemExit, match="should have been deleted"):
        takkar(monkeypatch, "trial", "list", folder.parent)
    with pytest.raises(SystemExit, match="Add --yes"):
        takkar(monkeypatch, "trial", "delete", folder)
    assert (folder / "run/calls.jsonl").exists()
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert sorted(p.name for p in folder.iterdir()) == ["my-notes.txt", "trial.json"] and "my-notes.txt" in capsys.readouterr().out
    left = (folder / "trial.json").read_text(encoding="utf-8")
    assert "Shop bot" not in left and "Owner" not in left and "code" not in left
    takkar(monkeypatch, "trial", "list", folder.parent)
    with pytest.raises(NotReady, match="not a trial folder"):
        trials.delete_data(folder.parent)


def agree(folder, answer=True):
    edit(folder / "intake.json", lambda i: i["confirmed"].update(keep_scores=answer))
    approve(folder)


def test_only_names_scores_and_versions_stay_if_the_customer_agreed(ready, monkeypatch, capsys):
    folder, _ = ready
    agree(folder)
    takkar(monkeypatch, "trial", "run", folder)
    assert "You allowed us to keep the test names" in (folder / "run/report.html").read_text(encoding="utf-8")
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert sorted(p.name for p in folder.iterdir()) == ["scores.json", "trial.json"]
    kept = json.loads((folder / "scores.json").read_text(encoding="utf-8"))
    assert set(kept) == {"format", "delete_by", "versions", "tests"} and set(kept["versions"]) == {"agent", "tests", "caller", "checks", "call_end"}
    assert len(kept["tests"]) == 5 and all(set(t) == {"name", "right", "counted", "verdict"} for t in kept["tests"])
    left = "".join(p.read_text(encoding="utf-8") for p in folder.iterdir())
    assert not re.search("Shop bot|Owner|127.0.0.1|Lajpat|Meera|5512", left), "no address, person or words from a call"
    with pytest.raises(SystemExit, match="Only the scores are left"):
        takkar(monkeypatch, "trial", "delete", folder, "--yes")
    capsys.readouterr()
    takkar(monkeypatch, "trial", "list", folder.parent)
    assert "we hold only scores, delete by " + kept["delete_by"] in capsys.readouterr().out
    monkeypatch.setattr(trials, "today", lambda: trials.date.fromisoformat(kept["delete_by"]) + trials.timedelta(days=1))
    with pytest.raises(SystemExit, match="should have been deleted"):
        takkar(monkeypatch, "trial", "list", folder.parent)
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert [p.name for p in folder.iterdir()] == ["trial.json"]


@pytest.mark.parametrize("answer", [False, None, "yes", 1])
def test_without_a_clear_yes_no_score_stays(ready, monkeypatch, answer):
    folder, _ = ready
    agree(folder, answer)
    takkar(monkeypatch, "trial", "run", folder)
    assert "we keep nothing, not even the scores" in (folder / "run/report.html").read_text(encoding="utf-8")
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert [p.name for p in folder.iterdir()] == ["trial.json"]


def test_a_repeat_is_compared_with_the_kept_scores(ready, monkeypatch):
    folder, _ = ready
    agree(folder)
    takkar(monkeypatch, "trial", "run", folder)
    takkar(monkeypatch, "trial", "again", folder, "--to", folder.parent / "second", "--version", "2")
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    approve(folder.parent / "second")
    takkar(monkeypatch, "trial", "run", folder.parent / "second")
    page = (folder.parent / "second/run/report.html").read_text(encoding="utf-8")
    assert "Right in 2 of 2 before, 2 of 2 now" in page and "Careful" not in page


def test_scores_are_not_kept_when_their_own_time_is_over(ready, monkeypatch):
    folder, _ = ready
    agree(folder)
    takkar(monkeypatch, "trial", "run", folder)
    monkeypatch.setattr(trials, "today", lambda: trials.date(2099, 1, 1))
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert not (folder / "scores.json").exists()


@pytest.mark.parametrize("asked_for", ["shop", "second", "third"])
def test_everything_means_the_scores_and_every_version(ready, monkeypatch, asked_for):
    folder, _ = ready
    root, second, third, other = folder.parent, folder.parent / "second", folder.parent / "third", folder.parent / "other"
    agree(folder)
    takkar(monkeypatch, "trial", "again", folder, "--to", second, "--version", "2")
    takkar(monkeypatch, "trial", "again", second, "--to", third, "--version", "3")
    trials.new_trial(other)
    takkar(monkeypatch, "trial", "run", folder)
    takkar(monkeypatch, "trial", "delete", folder, "--yes")
    assert (folder / "scores.json").exists()
    with pytest.raises(SystemExit, match="scores too.*second.*shop.*third.*Add --yes"):
        takkar(monkeypatch, "trial", "delete", root / asked_for, "--everything")
    assert (folder / "scores.json").exists() and (second / "intake.json").exists()
    takkar(monkeypatch, "trial", "delete", root / asked_for, "--everything", "--yes")
    assert all([p.name for p in f.iterdir()] == ["trial.json"] for f in (folder, second, third))
    assert (other / "intake.html").exists(), "another customer's trial is not touched"
    with pytest.raises(SystemExit, match="beside the old one"):
        trials.new_trial(root / "x"), (root / "x/intake.json").write_text("{}")
        monkeypatch.setattr(trials, "load_intake", lambda f: {"version": "1"})
        monkeypatch.setattr(trials, "_tests", lambda f: [])
        takkar(monkeypatch, "trial", "again", root / "x", "--to", root.parent / "y", "--version", "2")


def test_the_choice_is_optional_and_starts_empty(ready):
    folder, _ = ready
    box = re.search(r'<input type="checkbox" id="c_keep_scores"[^>]*>', (folder / "intake.html").read_text(encoding="utf-8"))[0]
    assert "required" not in box and "checked" not in box
    sheet = lambda: (folder / "approval.html").read_text(encoding="utf-8")
    assert "You did not allow us to keep the scores" in sheet()
    agree(folder)
    assert "You allowed us to keep the test names" in sheet()


def test_twelve_months():
    day = trials.date
    assert trials.year_after(day(2026, 12, 29)) == day(2027, 12, 29) and trials.year_after(day(2028, 2, 29)) == day(2029, 2, 28)


def test_a_folder_with_something_in_it_is_not_used(tmp_path):
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(NotReady, match="not empty"):
        trials.new_trial(tmp_path)


def test_customer_folders_stay_out_of_the_repo():
    assert "trials/" in Path(".gitignore").read_text().splitlines()
