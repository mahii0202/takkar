"""The recorder between an agent and its model, and the file of raw tokens."""
import importlib.util
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / "adapters" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


record, keep_tokens, check_replies = load("record"), load("keep_tokens"), load("check_replies")
RAW = 'data: {"choices":[{"delta":{"content":"नमस्ते"}}]}\n\ndata: [DONE]\n\n'


@pytest.fixture
def model():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            seen.append((self.path, body, dict(self.headers)))
            if "fail" in body:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b"wrong key: secret-key")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(RAW.encode())
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.seen = seen
    yield server
    server.shutdown()


@pytest.fixture
def between(model, tmp_path):
    """Returns (ask, file, model). ask sends one request through the recorder."""
    file, open_ones = tmp_path / "raw.jsonl", []

    def ask(body, **options):
        server = record.serve(record.Recorder(f"http://127.0.0.1:{model.server_port}/v1", file, **options))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        open_ones.append(server)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/chat/completions", body.encode(), {"Content-Type": "application/json", "Authorization": "Bearer none"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.read().decode(), answer.headers["Content-Type"]
    yield ask, file, model
    for server in open_ones:
        server.shutdown()


def test_nothing_is_changed_and_everything_is_kept(between):
    ask, file, model = between
    assert ask('{"stream": true, "x": "हाँ"}') == (RAW, "text/event-stream")
    path, body, headers = model.seen[0]
    assert (path, body) == ("/v1/chat/completions", '{"stream": true, "x": "हाँ"}') and "Authorization" not in headers
    kept = json.loads(file.read_text(encoding="utf-8"))
    assert kept["request"] == body and kept["answer"] == RAW and kept["status"] == 200 and kept["problem"] is None


def test_the_key_goes_to_the_service_and_never_into_the_file(between):
    ask, file, model = between
    with pytest.raises(urllib.error.HTTPError) as error:
        ask('{"fail": 1}', key="secret-key")
    error.value.read()      # to the end, so that the file is written
    assert error.value.code == 401 and model.seen[0][2]["Authorization"] == "Bearer secret-key"
    assert "secret-key" not in file.read_text(encoding="utf-8") and record.HIDDEN in file.read_text(encoding="utf-8")


def test_the_request_limit_also_counts_an_earlier_start(between):
    ask, file, model = between
    ask("{}", most=2)
    ask("{}", most=2)
    with pytest.raises(urllib.error.HTTPError) as error:
        ask("{}", most=2)
    assert error.value.code == 403 and len(model.seen) == 2 and len(file.read_text(encoding="utf-8").splitlines()) == 2


def test_a_model_that_is_not_there_is_recorded_too(tmp_path):
    answers = []
    record.Recorder("http://127.0.0.1:9/v1", tmp_path / "raw.jsonl", seconds=5).pass_on("/chat/completions", b"{}", lambda *a: answers.append(a), answers.append)
    assert answers[0][0] == 502 and json.loads((tmp_path / "raw.jsonl").read_text(encoding="utf-8"))["problem"]


def test_it_refuses_an_open_address(tmp_path):
    with pytest.raises(SystemExit):
        record.Recorder("http://example.com/v1", tmp_path / "raw.jsonl")


def test_raw_tokens_are_kept_apart_from_the_log():
    log, tokens = io.StringIO(), io.StringIO()
    keep_tokens.split([
        "0.00.021.087 I srv  llama_server: ready\n", "0.02.101.671 D slot process_toke: id  0 | task 7 | n_gen = 1, n_remaining = -1, next token:   265 '<think>'\n",
        "0.02.101.672 D srv  something: long\n", "more of the same\n", "0.02.101.673 D slot process_toke: id  0 | task 7 | n_gen = 2, n_remaining = -1, next token:    13 '\n", "'\n",
        "0.02.101.674 I slot print_timing: eval time\n"], log, tokens)
    assert tokens.getvalue() == "7 1 265 '<think>'\n7 2 13 '\n'\n"
    assert log.getvalue().count("\n") == 2 and "long" not in log.getvalue()


def raw(*answers):
    """tokens.log for these replies. Each is a list of tokens."""
    return "".join(f"{task} {n} 9 '{token}'\n" for task, tokens in enumerate(answers) for n, token in enumerate(tokens, 1))


THINKS, PLAIN = ["<think>", "We", " need", "\n", "</think>", "\n", "Ji"], ["<think>", "</think>", "\n", "Ji"]


def test_a_run_without_thinking_must_have_none_in_the_replies():
    assert check_replies.look(raw(PLAIN, ["Ji"]), 0)[0]
    good, words = check_replies.look(raw(PLAIN, THINKS), 0)
    assert not good and words.startswith("DOES NOT MATCH") and "first in 1" in words


def test_the_other_way_of_marking_thinking_is_seen_too():
    assert check_replies.look(raw(["<|channel>", "thought", "\n", "<channel|>", "Ji"]), 0)[0]
    assert not check_replies.look(raw(["<|channel>", "thought", "\n", "Hmm", "<channel|>", "Ji"]), 0)[0]


def test_a_thinking_limit_is_measured_in_the_replies():
    at_limit, over = ["<think>", *["a"] * 20, "</think>"], ["<think>", *["a"] * 40, "</think>"]
    good, words = check_replies.look(raw(THINKS, at_limit), 20)
    assert good and "limit in 1." in words
    assert not check_replies.look(raw(THINKS, over), 20)[0]
    assert not check_replies.look(raw(PLAIN), 20)[0]      # it should think, and does not
    assert not check_replies.look("", 20)[0]              # nothing to look at is not a pass


def test_a_run_that_breaks_its_setting_is_stopped(tmp_path, capfd):
    log, out = tmp_path / "tokens.log", tmp_path / "SETTINGS.txt"
    command = [sys.executable, "-u", "-c", "import time\nfor n in range(40): print('call', n); time.sleep(0.05)"]
    log.write_text(raw(THINKS), encoding="utf-8", newline="\n")
    assert check_replies.watch(command, [(log, 0, out)], every=0) == 3
    assert "DOES NOT MATCH" in out.read_text(encoding="utf-8") and "call 39" not in capfd.readouterr().out
    log.write_text(raw(PLAIN), encoding="utf-8", newline="\n")
    assert check_replies.watch(command, [(log, 0, out)], every=0) == 0
