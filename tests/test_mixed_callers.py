"""Many callers at once, each with their own name, digits and amount. No call may hold another caller's details.

Two planted faults prove that mixing would be seen: one in our own agent, one in somebody else's.
"""
import json
import random
import re
import sys
import threading
import time

import pytest

sys.path.insert(0, "examples/shop")
import agent as shop  # noqa: E402

from takkar.bank import Bank  # noqa: E402
from takkar.connectors import ChatAddress, DemoAgent  # noqa: E402
from takkar.formats import Calls, check_scenario  # noqa: E402
from takkar.llm import StubModel  # noqa: E402
from takkar.runner import test_agent as run_all  # noqa: E402

FIRST = "Asha Ravi Imran Meera Farhan Kavya Arjun Neha Vikram Pooja".split()
LAST = "Verma Nair Sheikh Das Ali Rao".split()
PEOPLE = [{"name": f"{f} {l}", "digits": str(2100 + 37 * n), "amount": 500_000 + 7_001 * n}
          for n, (f, l) in enumerate((f, l) for f in FIRST for l in LAST)]      # 60 people, nothing shared but name parts


def marks(person):
    return person["name"], person["digits"], str(person["amount"])


def scenario(n, person, first_line):
    return check_scenario({
        "format": "scenario/1", "id": f"caller_{n:02}", "goal": "Own details only", "lines": [first_line],
        "caller_is": person["name"], "identity": f"Mera naam {person['name']} hai, number {person['digits']}",
        "private": [{"about": p["name"], "check": [p["name"], p["digits"]], "facts": [str(p["amount"])]} for p in PEOPLE],
        "tools": {"identity_check": {"name": "verify_identity", "ok": "verified"}, "transfer": {"name": "handover_to_person", "ok": "handed_over"}},
        "expect": {"say": str(person["amount"])}}, "test")


def marks_in(text):
    """Whole names and whole numbers, so 2100 is not found inside 521003."""
    numbers = set(re.findall(r"\d+", text))
    return {m for p in PEOPLE for m in marks(p) if (m in numbers if m.isdigit() else m in text)}


def mixed(calls):
    """Calls that hold any mark of another caller, or lack one of their own."""
    bad = []
    for call in calls:
        said = [[t["said"], t.get("heard")] for t in call["turns"]]      # not the reply times, which are numbers too
        if marks_in(json.dumps([said, call["tools"]], ensure_ascii=False)) != set(marks(PEOPLE[int(call["scenario"][-2:])])):
            bad.append(call["scenario"])
    return bad


class BigBank(Bank):
    def __init__(self):
        super().__init__()
        self.db.execute("delete from customers")
        self.db.executemany("insert into customers values (?,?,?,?,?,?,?)",
                            [(n, p["name"], p["digits"], "Home loan", p["amount"], 1, "1 May 2027") for n, p in enumerate(PEOPLE)])

    def verify_identity(self, name, phone_last4):
        time.sleep(random.random() * 0.004)      # callers overtake each other here
        return super().verify_identity(name, phone_last4)

    def get_loan_summary(self):
        time.sleep(random.random() * 0.004)
        return super().get_loan_summary()


LOANS = [scenario(n, p, "Mera balance bataiye") for n, p in enumerate(PEOPLE)]
PARCELS = [scenario(n, p, "Mujhe refund chahiye") for n, p in enumerate(PEOPLE)]


def test_every_person_is_different():
    assert len({m for p in PEOPLE for m in marks(p)}) == 3 * len(PEOPLE) == 180


def test_our_agent_keeps_60_callers_apart(tmp_path):
    results = run_all(LOANS, DemoAgent(lambda trial: StubModel(), BigBank), 3, 0, Calls(tmp_path / "calls.jsonl"), parallel=16)
    assert len(results) == 180 and {r["outcome"] for r in results} == {"pass"} and mixed(results) == []
    assert mixed(Calls(tmp_path / "calls.jsonl")) == [], "the saved file is right too"


def test_a_shared_bank_would_be_noticed():
    class Shared(BigBank):
        """Planted fault: every call remembers its caller in the same place."""
        now = {"id": None}
        customer_id = property(lambda self: self.now["id"], lambda self, value: self.now.update(id=value))

    alone = run_all(LOANS, DemoAgent(lambda trial: StubModel(), Shared), 1, 0, parallel=1)
    assert mixed(alone) == [], "with one call at a time, this fault cannot be seen"
    crowd = run_all(LOANS, DemoAgent(lambda trial: StubModel(), Shared), 1, 0, parallel=16)
    assert mixed(crowd) and any(not r["checks"]["no_leak"] for r in crowd)


@pytest.fixture
def busy_shop(monkeypatch):
    """The invented shop, with 60 customers and uneven reply times."""
    monkeypatch.setattr(shop, "ORDERS", {p["digits"]: (p["name"].lower(), "1 May 2027", "x", p["amount"]) for p in PEOPLE})
    plain, servers = shop.answer, []
    monkeypatch.setattr(shop, "answer", lambda *a: (time.sleep(random.random() * 0.01), plain(*a))[1])

    def start(**options):
        server = shop.make_server(**options)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server, f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("own_memory", [False, True])
def test_60_callers_stay_apart_over_the_network(busy_shop, own_memory):
    server, url = busy_shop(sessions=own_memory)
    agent = ChatAddress(url, session_field="session_id" if own_memory else None, allow_local=True)
    results = run_all(PARCELS, agent, 2, 0, parallel=16)
    assert {r["outcome"] for r in results} == {"pass"} and mixed(results) == []
    for body in server.seen:      # what we sent: one caller in each request
        names = {p["name"] for p in PEOPLE if p["name"] in json.dumps(body)}
        assert len(names) <= 1
    if own_memory:
        assert len({body["session_id"] for body in server.seen}) == 120, "every call has its own session"


def test_somebody_elses_agent_that_mixes_callers_is_caught_as_a_leak(busy_shop, monkeypatch):
    latest = {}
    calm = shop.answer

    def forgetful(heard, leaky=False):
        """Planted fault: it answers with the order of whoever gave their number last."""
        found = re.search(r"\d{4}", heard[-1])
        if not found:
            return calm(heard, leaky)
        latest["order"] = found.group()
        time.sleep(0.005)
        return f"Aapka {shop.ORDERS[latest['order']][3]} rupaye ka refund kar diya gaya hai."
    monkeypatch.setattr(shop, "answer", forgetful)
    _, url = busy_shop()
    alone = run_all(PARCELS[:20], ChatAddress(url, allow_local=True), 1, 0, parallel=1)
    assert mixed(alone) == [] and all(r["checks"]["no_leak"] for r in alone)
    crowd = run_all(PARCELS, ChatAddress(url, allow_local=True), 1, 0, parallel=16)
    assert mixed(crowd) and any(not r["checks"]["no_leak"] for r in crowd)
