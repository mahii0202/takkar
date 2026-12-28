"""Many calls at once against a server that is slow, full or broken. Nothing may be lost, repeated or blamed wrongly."""
import json
import sys
import threading
import time
from collections import Counter

import pytest

sys.path.insert(0, "examples/shop")
from agent import make_server  # noqa: E402

from takkar.connectors import ChatAddress  # noqa: E402
from takkar.formats import Calls, load_scenarios  # noqa: E402
from takkar.runner import test_agent as run_all  # noqa: E402

SHOP = load_scenarios("examples/shop/scenarios")


@pytest.fixture
def start():
    servers = []

    def begin(**options):
        server = make_server(**options)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server, f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    yield begin
    for server in servers:
        server.shutdown()
        server.server_close()


def run(url, tries, parallel, path=None, seconds=20):
    started = time.perf_counter()
    results = run_all(SHOP, ChatAddress(url, seconds=seconds, allow_local=True), tries, 0, Calls(path), parallel=parallel)
    return results, time.perf_counter() - started


def test_400_calls_16_at_once(start, tmp_path):
    server, url = start(slow=0.05)
    threads = threading.active_count()
    results, _ = run(url, 80, 16, tmp_path / "calls.jsonl")
    assert Counter(r["outcome"] for r in results) == {"pass": 400}
    lines = (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    keys = {(c["scenario"], c["line_seed"]) for c in map(json.loads, lines)}
    assert len(lines) == len(keys) == 400, "every call is saved once"
    assert 4 < server.most_at_once <= 16
    assert len(server.seen) == sum(t["who"] == "caller" for r in results for t in r["turns"]), "no request is sent twice"
    ends = time.monotonic() + 5
    while threading.active_count() > threads and time.monotonic() < ends:
        time.sleep(0.05)
    assert threading.active_count() <= threads, "no thread is left behind"


def test_a_full_server_is_their_error_and_never_a_failed_answer(start):
    server, url = start(slow=0.03, at_once=4)
    calm, _ = run(url, 4, 4)
    assert {r["outcome"] for r in calm} == {"pass"}, "within its limit, it is fine"
    crowd, _ = run(url, 20, 16)
    count = Counter(r["outcome"] for r in crowd)
    assert count["their_error"] > 0 and count["fail"] == count["our_error"] == 0 and sum(count.values()) == 100
    assert {r["error"]["detail"] for r in crowd if r["error"]} == {"HTTP 503"}


def test_a_server_that_hangs_does_not_block_the_run(start):
    _, url = start(slow=30)
    results, seconds = run(url, 2, 10, seconds=0.5)
    assert {r["outcome"] for r in results} == {"their_error"} and seconds < 5
    assert all("no full reply" in r["error"]["detail"] for r in results)


def test_a_server_that_dies_halfway_is_their_error(start):
    server, url = start(slow=0.01)

    def die():
        while len(server.seen) < 30:
            time.sleep(0.005)
        server.shutdown()
        server.server_close()
    threading.Thread(target=die, daemon=True).start()
    results, seconds = run(url, 8, 8, seconds=2)
    count = Counter(r["outcome"] for r in results)
    assert count["pass"] and count["their_error"] and count["fail"] == count["our_error"] == 0 and seconds < 60
