"""Run somebody's LiveKit voice agent in text, from their own unchanged file, so that Takkar can test it.

    python adapters/livekit_text.py CONFIG.json --model NAME --base-url http://127.0.0.1:8080/v1

Run it with a Python that has the agent's own packages. It answers on this computer only, in the OpenAI chat format,
and adds what the agent did ("takkar": spoken, tools, saved).

What it keeps: their instructions, tools, greeting and message handling. What it leaves out: speech, phone and cloud.
What it blocks: every connection to another computer, and every API key in the environment.
"""
import argparse
import asyncio
import datetime
import hashlib
import importlib
import importlib.util
import ipaddress
import json
import os
import re
import socket
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEPT = 4      # finished calls kept open before the oldest is closed


def stay_local():
    """Refuse every connection to another computer. The agent under test must not reach anything real."""
    look_up = socket.getaddrinfo

    def local(host):
        host = host.decode() if isinstance(host, bytes) else host
        try:
            return host in (None, "", "localhost") or ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def checked_look_up(host, *args, **options):
        if not local(host):
            raise OSError(f"blocked: {host} is not this computer")
        return look_up(host, *args, **options)

    def checked(connect):
        def checked_connect(self, address):
            if isinstance(address, tuple) and not local(address[0]):
                raise OSError(f"blocked: {address[0]} is not this computer")
            return connect(self, address)
        return checked_connect
    socket.getaddrinfo = checked_look_up
    socket.socket.connect, socket.socket.connect_ex = checked(socket.socket.connect), checked(socket.socket.connect_ex)


def forget_keys():
    for name in [n for n in os.environ if re.search(r"_API_KEY$|_API_SECRET$|_TOKEN$|^LIVEKIT_", n)]:
        del os.environ[name]


def load_agent(config):
    """Their file, as it is. Only its idea of "today" is fixed, so that every call has the same calendar."""
    path = Path(config["file"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != config["sha256"]:
        raise SystemExit(f"{path} is not the version we recorded")
    spec = importlib.util.spec_from_file_location("tested_agent", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    forget_keys()      # their file may have read a .env file
    if config.get("today"):
        year, month, day = map(int, config["today"].split("-"))

        class Day(datetime.date):
            @classmethod
            def today(cls):
                return cls(year, month, day)
        module.datetime = types.SimpleNamespace(**{**vars(datetime), "date": Day})
    return module


class Talks:
    """One LiveKit session for each call. All of them live in one event loop."""

    def __init__(self, config, module, make_model):
        self.config, self.module, self.make_model, self.open = config, module, make_model, {}
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def turn(self, name, text):
        return asyncio.run_coroutine_threadsafe(self._turn(name, text), self.loop).result(self.config.get("seconds", 180))

    async def _start(self, name):
        from livekit.agents import AgentSession
        while len(self.open) >= KEPT:
            old = self.open.pop(next(iter(self.open)))
            await old["session"].aclose()
        session = AgentSession(llm=self.make_model())
        errors = []
        session.on("error", lambda event: errors.append(str(event.error)))
        await session.start(agent=getattr(self.module, self.config["class"])(*self.config["given"]), record=False)
        for _ in range(100):      # their greeting is a fixed text and comes first
            if any(item.type == "message" and item.role == "assistant" for item in session.history.items):
                break
            await asyncio.sleep(0.05)
        self.open[name] = {"session": session, "errors": errors, "turns": 0, "saved": []}

    async def _turn(self, name, text):
        if name not in self.open:
            await self._start(name)
        talk, spoken, tools, asked = self.open[name], [], [], {}
        if not talk["turns"]:      # what the agent was told before the call, so that repeating it is not "made up"
            tools.append({"name": "given_at_start", "arguments": "{}", "result": {"facts": self.config["facts"]}})
        result = await talk["session"].run(user_input=text)
        talk["turns"] += 1
        for event in result.events:
            if event.type == "message" and event.item.role == "assistant" and (said := (event.item.text_content or "").strip()):
                spoken.append({"text": said, "after_tools": len(tools)})
            if event.type == "function_call":
                asked[event.item.call_id] = event.item
            if event.type == "function_call_output":
                call = asked[event.item.call_id]
                good = not event.item.is_error and re.search(self.config["saved"]["ok"], event.item.output)
                tools.append({"name": call.name, "arguments": call.arguments, "result": {"answer" if good else "error": event.item.output}})
                if good and call.name == self.config["saved"]["tool"]:
                    talk["saved"].append(json.loads(call.arguments)[self.config["saved"]["value"]])
        if talk["errors"] and not spoken:
            raise RuntimeError(talk["errors"][-1])
        return {"spoken": spoken, "tools": tools, "saved": list(talk["saved"])}

    def greeting(self, name):
        return [i.text_content for i in self.open[name]["session"].history.items if i.type == "message" and i.role == "assistant"][0]


def serve(talks, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, data):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, {"status": "ok"})

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                seen = talks.turn(asked["session"], asked["messages"][-1]["content"])
            except Exception as error:
                print(f"{asked['session']}: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
                return self._send(502, {"error": f"{type(error).__name__}: {error}"})
            said = " ".join(s["text"] for s in seen["spoken"])
            self._send(200, {"session": asked["session"], "takkar": seen, "choices": [{"message": {"role": "assistant", "content": said}}]})
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("--model", required=True, help="the model name that their client sends. Our server ignores it")
    parser.add_argument("--base-url", required=True, help="our own model server, on this computer")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    config["file"] = Path(args.config).parent / config["file"]
    stay_local()
    module = load_agent(config)
    plugin = importlib.import_module(config["model_client"])      # the same model client that their file uses, with our address
    talks = Talks(config, module, lambda: plugin.LLM(model=args.model, base_url=args.base_url, api_key="none"))
    print(f"ready on port {args.port}", flush=True)
    serve(talks, args.port).serve_forever()


if __name__ == "__main__":
    main()
