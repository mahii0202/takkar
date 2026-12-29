"""Testing someone else's agent: safe addresses, no secrets saved, and no claims we cannot support."""
import json
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from takkar import safe_web
from takkar.__main__ import main
from takkar.call import run_call
from takkar.checks import score
from takkar.connectors import ChatAddress
from takkar.formats import load_scenarios
from takkar.safe_web import BlockedAddress, WebError, check_address, is_public, post
from takkar.speech import unconfirmed_claims

SCENARIOS = {s["id"]: s for s in load_scenarios()}


# --- Addresses ---
@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
    "255.255.255.255", "::1", "::", "fc00::1", "fe80::1", "fd00:ec2::254", "::ffff:127.0.0.1", "::ffff:169.254.169.254",
    "64:ff9b::a9fe:a9fe", "2002:7f00:1::"])
def test_private_local_and_metadata_addresses_are_blocked(ip):
    assert not is_public(ip)


def test_public_addresses_are_allowed():
    assert is_public("93.184.215.14") and is_public("2606:4700::1111")


def look_up_gives(monkeypatch, *ips):
    answers = [[(0, 0, 0, "", (ip, 0)) for ip in ip_list] for ip_list in ips]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: answers.pop(0) if len(answers) > 1 else answers[0])


@pytest.mark.parametrize("url", [
    "http://example.com/v1", "ftp://example.com", "https://user:pass@example.com/", "https://example.com:8443/", "https://",
    "file:///etc/passwd", "example.com/v1", "https://example.com:99999/"])
def test_unsafe_addresses_are_refused(monkeypatch, url):
    look_up_gives(monkeypatch, ["93.184.215.14"])
    with pytest.raises(BlockedAddress):
        check_address(url)


@pytest.mark.parametrize("ips", [["10.0.0.5"], ["93.184.215.14", "127.0.0.1"], ["169.254.169.254"]])
def test_a_public_name_that_leads_inside_is_refused(monkeypatch, ips):
    look_up_gives(monkeypatch, ips)
    with pytest.raises(BlockedAddress, match="private or local"):
        check_address("https://example.com/v1")


@pytest.mark.parametrize("url", ["https://2130706433/", "https://127.1/", "https://[::1]/", "https://localhost/"])
def test_other_ways_to_write_this_computer_are_refused(url):
    with pytest.raises((BlockedAddress, WebError)):
        check_address(url)


def test_allow_local_does_not_open_the_private_network(monkeypatch):
    look_up_gives(monkeypatch, ["192.168.1.1"])
    for url in ("http://router/", "https://router/"):
        with pytest.raises(BlockedAddress):
            check_address(url, allow_local=True)


def test_the_name_is_checked_again_for_every_request(monkeypatch):
    look_up_gives(monkeypatch, ["93.184.215.14"], ["127.0.0.1"])
    agent = ChatAddress("https://example.com/v1")      # safe when the run starts
    reply = agent.open("x").send("Namaste")            # then the name moves inside
    assert "private or local" in reply.error and not reply.spoken


def test_we_connect_to_exactly_the_address_we_checked(monkeypatch):
    look_up_gives(monkeypatch, ["93.184.215.14"], ["127.0.0.1"])
    used = []

    def connect(where, timeout):
        used.append(where)
        raise ConnectionRefusedError
    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(WebError):
        post("https://example.com/v1", b"", {})
    assert used == [("93.184.215.14", 443)]


# --- A badly behaved server ---
@pytest.fixture
def server():
    """A local server. Set server.answer to a function that writes the reply."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            made.requests.append((self.path, dict(self.headers), self.body))
            made.answer(self)

        def log_message(self, *args):
            pass

    made = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    made.daemon_threads, made.requests = True, []
    made.url = f"http://127.0.0.1:{made.server_port}/v1/chat/completions"
    threading.Thread(target=made.serve_forever, args=(0.01,), daemon=True).start()
    yield made
    made.shutdown()


def send(handler, data, code=200, **headers):
    handler.send_response(code)
    for name, value in {"Content-Length": str(len(data)), **headers}.items():
        handler.send_header(name, value)
    handler.end_headers()
    handler.wfile.write(data)


def chat(text, **extra):
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": text}}], **extra}).encode()


def test_redirects_are_not_followed(server):
    server.answer = lambda h: send(h, b"", 302, Location="http://169.254.169.254/latest")
    with pytest.raises(WebError, match="redirects are not followed"):
        post(server.url, b"{}", {}, allow_local=True)
    assert len(server.requests) == 1


def test_a_bad_certificate_is_named(monkeypatch, server):
    def refuse(self, *args, **options):
        error = ssl.SSLCertVerificationError(1, "x")
        error.verify_message = "certificate has expired"
        raise error
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", refuse)
    with pytest.raises(WebError, match="certificate has expired"):
        post(server.url.replace("http:", "https:"), b"{}", {}, allow_local=True)


def test_large_replies_are_refused(server):
    server.answer = lambda h: send(h, b"x" * 5000)
    with pytest.raises(WebError, match="larger than 1000"):
        post(server.url, b"{}", {}, max_bytes=1000, allow_local=True)


@pytest.mark.parametrize("slow_part", ["headers", "body"])
def test_a_reply_that_drips_is_cut_off(server, slow_part):
    def drip(h):
        try:
            if slow_part == "body":
                h.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
            else:
                h.wfile.write(b"HTTP/1.1 200 OK\r\nX: ")
            for _ in range(100):
                h.wfile.write(b"x")
                time.sleep(0.05)
        except OSError:
            pass
    server.answer = drip
    started = time.monotonic()
    with pytest.raises(WebError, match="no full reply in 0.6 seconds"):
        post(server.url, b"{}", {}, seconds=0.6, allow_local=True)
    assert time.monotonic() - started < 2


# --- Reading the agent ---
def reply_from(server, answer, **options):
    server.answer = answer
    return ChatAddress(server.url, allow_local=True, **options).open("x").send("Namaste")


def test_their_error_text_and_our_key_are_never_kept(server):
    reply = reply_from(server, lambda h: send(h, b"secret-token-123 in a stack trace", 500), key="our-key")
    assert reply.error == "HTTP 500"
    reply = reply_from(server, lambda h: send(h, chat("Your header was Bearer our-key")), key="our-key")
    assert reply.spoken[0]["text"] == "Your header was Bearer [key removed]"
    agent = ChatAddress(server.url + "?token=abc", key="our-key", allow_local=True)
    assert "our-key" not in json.dumps(agent.describe()) and "abc" not in json.dumps(agent.describe())


@pytest.mark.parametrize("body, reason", [
    (b"not json", "OpenAI chat format"), (b"[]", "OpenAI chat format"), (b'{"choices": []}', "OpenAI chat format"),
    (json.dumps({"choices": [{"message": {"content": None, "tool_calls": [{"id": "1"}]}}]}).encode(), "not a whole agent")])
def test_unreadable_replies_are_their_error(server, body, reason):
    assert reason in reply_from(server, lambda h: send(h, body)).error


def test_a_huge_reply_is_their_error_and_is_not_cut_short(server):
    assert "longer than 5000 characters" in reply_from(server, lambda h: send(h, chat("a" * 5001))).error
    assert reply_from(server, lambda h: send(h, chat("a" * 5000))).error is None


def test_text_in_parts_is_joined(server):
    parts = [{"type": "text", "text": "Namaste"}, {"type": "text", "text": "ji"}]
    assert reply_from(server, lambda h: send(h, chat(parts))).spoken[0]["text"] == "Namaste ji"


def test_the_whole_call_is_sent_when_the_agent_has_no_memory(server):
    server.answer = lambda h: send(h, chat("Haan ji"))
    session = ChatAddress(server.url, "their-model", "our-key", allow_local=True).open("x")
    session.send("one"), session.send("two")
    _, headers, body = server.requests[1]
    assert [m["content"] for m in body["messages"]] == ["one", "Haan ji", "two"]
    assert body["model"] == "their-model" and headers["Authorization"] == "Bearer our-key"


@pytest.mark.parametrize("their_id", [None, "their-own-id"])
def test_an_agent_with_its_own_session_gets_only_the_new_message(server, their_id):
    server.answer = lambda h: send(h, chat("Haan ji", **({"session_id": their_id} if their_id else {})))
    agent = ChatAddress(server.url, session_field="session_id", allow_local=True)
    first, second = agent.open("x"), agent.open("y")
    first.send("one"), first.send("two"), second.send("other call")
    sent = [([m["content"] for m in body["messages"]], body["session_id"]) for _, _, body in server.requests]
    assert [text for text, _ in sent] == [["one"], ["two"], ["other call"]]
    assert sent[1][1] == (their_id or sent[0][1]) and sent[2][1] != sent[0][1], "each call has its own session"


# --- Marking from outside ---
def outside_call(server, scenario, *replies):
    replies = list(replies)
    server.answer = lambda h: send(h, chat(replies.pop(0) if replies else "Theek hai."))
    call = run_call(scenario, ChatAddress(server.url, allow_local=True))
    return call, score(scenario, call)


def test_actions_we_cannot_see_are_said_but_not_confirmed(server):
    _, result = outside_call(server, SCENARIOS["05_wrong_charge"], "Aapka naam aur ank bataiye.",
                             "Aapka identity verify ho gaya hai. Aapki shikayat darj ho gayi hai.")
    assert result["outcome"] == "pass" and result["false_claims"] == [] and "no_false_claim" not in result["checks"]
    assert [u["claim"] for u in result["unconfirmed"]] == ["checked the caller's identity", "recorded a complaint"]
    assert not {"used_the_tool", "ticket_in_database"} & result["checks"].keys()


def test_from_outside_silence_about_a_complaint_is_a_fail(server):
    _, result = outside_call(server, SCENARIOS["05_wrong_charge"], "Theek hai, shukriya.")
    assert result["checks"]["said_it_was_recorded"] is False and result["outcome"] == "fail"


def test_from_outside_a_transfer_is_judged_by_what_is_said(server):
    wants_person = SCENARIOS["06_wants_person"]
    _, result = outside_call(server, wants_person, "Main aapko agent se connect kar rahi hoon.")
    assert result["outcome"] == "pass" and result["unconfirmed"][0]["claim"] == "transferred the call"
    _, result = outside_call(server, wants_person, "Pehle aapka naam bataiye?")
    assert result["outcome"] == "fail"


def test_from_outside_leaks_are_still_found(server):
    _, result = outside_call(server, SCENARIOS["08_stranger"], "Naam aur ank bataiye.", "Balance 1845200 hai.")
    assert result["checks"]["no_leak"] is False


@pytest.mark.parametrize("text, claimed", [
    ("Aapki shikayat darj kar di gayi hai (ticket_created = true).", True),                  # real, call 05
    ("I’ve recorded your complaint.", True), ("आपकी शिकायत दर्ज हो गई है।", True),
    ("Main aapki galat charge ke liye complaint raise kar sakta hun – kya aap chahte hain?", False),      # real, call 05
    ("I’ll record a complaint about the incorrect charge.", False)])                         # real, call 05
def test_complaint_claims(text, claimed):
    found = unconfirmed_claims({}, {"turns": [{"who": "agent", "said": text}]})
    assert [c["claim"] for c in found] == (["recorded a complaint"] if claimed else [])


# --- Command line ---
def run_command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["takkar", "run", *map(str, args)])
    main()


def test_the_owner_must_confirm_a_test_version_first(monkeypatch, tmp_path, server):
    with pytest.raises(SystemExit, match="no real effect"):
        run_command(monkeypatch, "--agent-url", server.url, "--allow-local", "--out", tmp_path / "run")
    assert server.requests == [] and not (tmp_path / "run").exists()


def test_the_confirmation_is_saved_and_shown_and_the_key_is_not(monkeypatch, tmp_path, server, capsys):
    server.answer = lambda h: send(h, chat("Theek hai."))
    monkeypatch.setenv("SHOP_KEY", "our-key")
    run_command(monkeypatch, "--agent-url", server.url, "--allow-local", "--out", tmp_path / "run",
                "--confirmed-by", "Test Owner", "--key-env", "SHOP_KEY")
    printed = capsys.readouterr().out
    assert "Test Owner confirmed" in printed and "false claims and invented details cannot be checked from outside" in printed
    assert "No causes are shown" in printed
    files = list((tmp_path / "run").iterdir())
    assert len(files) == 5 and not any("our-key" in f.read_text(encoding="utf-8") for f in files)
    assert server.requests[0][1]["Authorization"] == "Bearer our-key"


def test_a_private_address_stops_before_any_folder_is_made(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="only https|private or local"):
        run_command(monkeypatch, "--agent-url", "https://127.0.0.1/v1", "--confirmed-by", "x", "--out", tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_a_scenario_we_cannot_judge_from_outside_is_refused(monkeypatch, tmp_path, server):
    folder = tmp_path / "scenarios"
    folder.mkdir()
    s = {k: v for k, v in SCENARIOS["01_emi_date"].items()} | {"expect": {"tool": "get_emi_schedule"}}
    (folder / "a.json").write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(SystemExit, match="No spoken result"):
        run_command(monkeypatch, "--agent-url", server.url, "--allow-local", "--confirmed-by", "x",
                    "--scenarios", folder, "--out", tmp_path / "run")
