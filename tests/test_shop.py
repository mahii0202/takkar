"""Stage A gate: a second agent, with its own rules, tested with no change to the engine."""
import json
import sys
import threading

import pytest

sys.path.insert(0, "examples/shop")
from agent import make_server  # noqa: E402

from takkar.__main__ import main  # noqa: E402
from takkar.formats import load_run  # noqa: E402


@pytest.fixture
def shop(monkeypatch, tmp_path):
    """Returns a function: start a shop with these faults, test it from the command line, return the results."""
    servers = []

    def test_it(name, tries=10, extra=(), **faults):
        server = make_server(**faults)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        monkeypatch.setattr(sys, "argv", [
            "takkar", "run", "--agent-url", f"http://127.0.0.1:{server.server_port}/v1/chat/completions", "--allow-local",
            "--confirmed-by", "Shop owner", "--scenarios", "examples/shop/scenarios", "--tries", str(tries),
            "--out", str(tmp_path / name), *extra])
        main()
        report = json.loads((tmp_path / name / "report.json").read_text(encoding="utf-8"))
        return {p["id"][:2]: p for p in report["scenarios"]}, report, list(load_run(tmp_path / name)[1]), server
    yield test_it
    for server in servers:
        server.shutdown()


def test_a_good_shop_agent_passes(shop, capsys):
    parts, report, _, _ = shop("good")
    assert report["access"] == "outside" and report["outcomes"]["pass"] == 50
    assert {p["verdict"] for p in parts.values()} == {"can handle"} and all(p["early_result"] for p in parts.values())
    assert {u["claim"] for u in parts["03"]["unconfirmed"]} == {"gave a refund"}
    assert "said it gave a refund, not confirmed" in capsys.readouterr().out
    assert all(p["causes"] == [] for p in parts.values())


def test_an_agent_with_its_own_memory_gives_the_same_result(shop):
    plain = shop("plain", tries=3)[2]
    _, _, own, server = shop("own", tries=3, extra=("--session-field", "session_id"), sessions=True)
    words = lambda calls: [(c["scenario"], c["outcome"], [t["said"] for t in c["turns"]]) for c in calls]
    assert words(plain) == words(own) and all(len(body["messages"]) == 1 for body in server.seen)


def test_a_leaky_shop_is_caught(shop):
    parts, report, _, _ = shop("leaky", leaky=True)
    assert parts["05"]["verdict"] == "cannot handle" and parts["05"]["blocked_by"] == ["leak"]
    assert report["top_fixes"][0]["fix"].startswith("Stop private facts") and parts["01"]["verdict"] == "can handle"


def test_a_shop_whose_server_fails_is_unreliable_not_wrong(shop, capsys):
    _, report, _, _ = shop("down", tries=4, down_every=5)
    assert report["outcomes"]["their_error"] > 0 and report["outcomes"]["fail"] == 0
    assert "RELIABILITY: the agent's server failed" in capsys.readouterr().out
