"""How the engine talks to the agent being tested. The engine knows only this:

    session = connector.open(call_id, trial, repairs)    start one call
    reply = session.send(text)                           one caller turn, returns a Reply
    facts = session.close()                              what really happened, as far as we can see

connector.describe()   what is being tested, so that a later run can tell if it changed
connector.access   "outside" (we see only text), "logs" (also tool calls) or "replay" (also repairs)
connector.repairs  the stages it can repair in a replay, such as ("tools",)
"""
import json
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .bank import CUSTOMERS, Bank, tool_schemas
from .llm import ServerError
from .safe_web import BlockedAddress, WebError, check_address, post

PROMPT = """You are a phone assistant for a bank's loan customers.
Reply in the caller's language (Hindi, Hinglish or English), in one or two short sentences.
Before sharing any loan detail, get the caller's full name and the last four digits of their
phone number, and check them with verify_identity.
Never guess a date or an amount. Use a tool, then say exactly what it returned.
Never share details of any other person.
If the caller asks for a person, or verification fails twice, use handover_to_person."""

MAX_STEPS = 5      # tool rounds the demo agent may use in one turn


@dataclass
class Reply:
    """One agent turn. If `error` is set, the agent's server failed part of the way through."""
    spoken: list = field(default_factory=list)      # {"text", "after_tools"}: how many of these tools came first
    tools: list = field(default_factory=list)       # {"name", "arguments", "result"}, in order
    seconds: float = 0
    tokens: int = 0
    ended: bool = False                             # the agent ended or transferred the call
    error: str = None


class DemoAgent:
    """Our own loan agent: a chat model, a prompt and the made-up bank."""
    access = "replay"

    def __init__(self, make_model, make_bank=Bank):
        """make_model(trial) returns the model for one call."""
        self.make_model, self.make_bank = make_model, make_bank
        # A correct bank cannot be repaired, so that repair is not offered.
        self.repairs = () if make_bank is Bank else ("tools",)

    def describe(self):
        return {"name": "demo loan agent", **self.make_model(0).describe(), "prompt": PROMPT,
                "tools": tool_schemas(), "max_steps": MAX_STEPS, "customers": [list(c) for c in CUSTOMERS]}

    def open(self, call_id, trial=0, repairs=()):
        return DemoSession(self.make_model(trial), Bank() if "tools" in repairs else self.make_bank())


class DemoSession:
    def __init__(self, model, bank):
        self.model, self.bank = model, bank
        self.messages = [{"role": "system", "content": PROMPT}]

    def send(self, text):
        self.messages.append({"role": "user", "content": text})
        reply = Reply()
        for _ in range(MAX_STEPS):
            try:
                said = self.model(self.messages, tool_schemas())
            except ServerError as error:
                reply.error = str(error)
                break
            reply.seconds += said.get("seconds") or 0
            reply.tokens += said.get("tokens") or 0
            if said["content"]:      # the caller also hears text sent beside a tool call
                reply.spoken.append({"text": said["content"], "after_tools": len(reply.tools)})
            message = {"role": "assistant", "content": said["content"]}
            if said["tool_calls"]:
                message["tool_calls"] = [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in said["tool_calls"]]
            self.messages.append(message)
            if not said["tool_calls"]:
                break
            for c in said["tool_calls"]:
                self._use_tool(c, reply)
        reply.ended = self.bank.handed_over
        return reply

    def _use_tool(self, c, reply):
        try:
            result = self.bank.call(c["name"], json.loads(c["arguments"]))
        except Exception as error:      # let the model see it and recover
            result = {"error": f"{type(error).__name__}: {error}"}
        reply.tools.append({"name": c["name"], "arguments": c["arguments"], "result": result})
        self.messages.append({"role": "tool", "tool_call_id": c["id"],
                              "content": json.dumps(result, ensure_ascii=False)})

    def close(self):
        return {"tickets": self.bank.ticket_count(), "handed_over": self.bank.handed_over}


class ChatAddress:
    """Someone else's agent, behind an OpenAI-style chat address. We see only what it says.

    Its prompt and tools are its own. By default we send the whole conversation each time.
    With session_field, the agent remembers the call itself: we send only the new message, and
    that field holds the session id. If the agent replies with its own id, we use that one.
    """
    access, repairs = "outside", ()

    def __init__(self, url, model=None, key=None, session_field=None, version="", seconds=60, allow_local=False):
        check_address(url, allow_local)      # refuse a bad address before the run starts
        self.url, self.model, self.key, self.session_field = url, model, key, session_field
        self.version, self.seconds, self.allow_local = version, seconds, allow_local

    def describe(self):
        """Never includes the key, or anything after "?" in the address, which could hold one."""
        parts = urlsplit(self.url)
        return {"name": self.version or parts.hostname, "address": f"{parts.scheme}://{parts.netloc}{parts.path}",
                "model": self.model, "version": self.version, "memory": self.session_field or "we send the whole call"}

    def open(self, call_id, trial=0, repairs=()):
        return ChatSession(self)


class ChatSession:
    def __init__(self, agent):
        self.agent, self.messages, self.id = agent, [], str(uuid.uuid4())

    def send(self, text):
        agent, new = self.agent, {"role": "user", "content": text}
        self.messages.append(new)
        body = {"messages": [new] if agent.session_field else self.messages, "stream": False}
        if agent.model:
            body["model"] = agent.model
        if agent.session_field:
            body[agent.session_field] = self.id
        headers = {"Content-Type": "application/json"}
        if agent.key:
            headers["Authorization"] = f"Bearer {agent.key}"
        started = time.perf_counter()
        try:
            data = json.loads(post(agent.url, json.dumps(body).encode(), headers, agent.seconds, allow_local=agent.allow_local))
            said = self._read(data)
        except (WebError, BlockedAddress) as error:
            return Reply(error=str(error))
        except (ValueError, LookupError, TypeError, AttributeError):
            return Reply(error="the reply is not in the OpenAI chat format")
        self.messages.append({"role": "assistant", "content": said})
        if agent.key:
            said = said.replace(agent.key, "[key removed]")
        return Reply(spoken=[{"text": said, "after_tools": 0}] if said else [], seconds=time.perf_counter() - started)

    def _read(self, data):
        message = data["choices"][0]["message"]
        said = message.get("content") or ""
        if isinstance(said, list):      # some servers send the text in parts
            said = " ".join(part["text"] for part in said if part.get("type") == "text")
        if message.get("tool_calls") and not said:
            raise WebError("it asked us to run its tools, so this is a model and not a whole agent")
        if self.agent.session_field and data.get(self.agent.session_field):
            self.id = data[self.agent.session_field]
        return said.strip()

    def close(self):
        return {}      # from outside, we cannot see what really happened
