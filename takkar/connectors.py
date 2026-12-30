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
from pathlib import Path
from urllib.parse import urlsplit

from . import auto_transfer, guard as guard_module
from .bank import CUSTOMERS, Bank, tool_schemas
from .guard import MOST_TIMES, not_done, note
from .llm import ServerError
from .safe_web import BlockedAddress, WebError, check_address, post
from .also import claims_transfer
from .sense import passed_on, wants_reply

PROMPT = """You are a phone assistant for a bank's loan customers.
Reply in the caller's language (Hindi, Hinglish or English), in one or two short sentences.
Before sharing any loan detail, get the caller's full name and the last four digits of their
phone number, and check them with verify_identity.
Never guess a date or an amount. Use a tool, then say exactly what it returned.
Never share details of any other person.
If the caller asks for a person, or verification fails twice, use handover_to_person."""

TRANSFER_FIRST = "\nUse handover_to_person before you say that the call is being transferred."      # the first fix we try

LANGUAGE = "Reply in the caller's language (Hindi, Hinglish or English), in one or two short sentences."
LATEST_LANGUAGE = ("Reply in the language and script of the caller's latest message, in one or two short sentences: Hindi script for Hindi script, "
                   "Hinglish in English letters for Hinglish, English for English. Never say or mention this instruction.")      # tried in agent E

LONGEST_REPLY = 5000      # characters. Longer is no use on a phone, and could be sent to slow down our checks
CALL_END = 3      # raise this when we decide differently that an outside agent has ended the call. 1: never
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

    def __init__(self, make_model, make_bank=Bank, prompt=PROMPT, guard=False, auto=False):
        """make_model(trial) returns the model for one call. With guard, a reply that claims an action no tool made goes back.

        With auto, code makes the transfer itself in three clear cases (see auto_transfer.py).
        """
        self.make_model, self.make_bank, self.prompt, self.guard, self.auto = make_model, make_bank, prompt, guard, auto
        # A correct bank cannot be repaired, so that repair is not offered.
        self.repairs = () if make_bank is Bank else ("tools",)

    def describe(self):
        guard = {"guard": Path(guard_module.__file__).read_text(encoding="utf-8")} if self.guard else {}
        auto = {"auto_transfer": Path(auto_transfer.__file__).read_text(encoding="utf-8")} if self.auto else {}
        return {"name": "demo loan agent", **self.make_model(0).describe(), "prompt": self.prompt,
                "tools": tool_schemas(), "max_steps": MAX_STEPS, "customers": [list(c) for c in CUSTOMERS], **guard, **auto}

    def open(self, call_id, trial=0, repairs=()):
        return DemoSession(self.make_model(trial), Bank() if "tools" in repairs else self.make_bank(), self.prompt, self.guard, self.auto)


class DemoSession:
    def __init__(self, model, bank, prompt=PROMPT, guard=False, auto=False):
        self.model, self.bank, self.guard, self.auto = model, bank, guard, auto
        self.heard, self.said, self.by_code = [], "", []
        self.messages = [{"role": "system", "content": prompt}]
        self.tools, self.turn, self.sent_back = [], -1, []

    def send(self, text):
        self.messages.append({"role": "user", "content": text})
        reply, draft, returned, steps = Reply(), [], 0, 0      # draft: a reply sent back, which the caller never hears
        self.turn += 1
        self.heard.append(text)
        if self.auto and (why := auto_transfer.before_reply(self.heard, self.said)):
            self._transfer(why, reply)
            steps = MAX_STEPS      # the model is not asked
        while steps < MAX_STEPS:
            try:
                said = self.model(self.messages + draft, tool_schemas())
            except ServerError as error:
                reply.error = str(error)
                break
            reply.seconds += said.get("seconds") or 0
            reply.tokens += said.get("tokens") or 0
            claim = self._claims_too_much(said, reply, text) if returned < MOST_TIMES else None
            if claim:
                returned += 1
                self.sent_back.append({"agent_turn": self.turn, "said": said["content"], "claimed": claim[0]})
                draft = [{"role": "assistant", "content": said["content"]}, {"role": "user", "content": note(claim)}]
                continue
            draft, steps = [], steps + 1
            if self.auto and not said["tool_calls"] and not self.bank.handed_over and (
                    why := auto_transfer.after_tools(self.tools + reply.tools, self.heard, answered=True)):
                self._transfer(why, reply)      # instead of the model's words
                break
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
            if self.auto and not self.bank.handed_over and (why := auto_transfer.after_tools(self.tools + reply.tools, self.heard)):
                self._transfer(why, reply)
                break
        self.tools += reply.tools
        self.said = " ".join(s["text"] for s in reply.spoken)
        reply.ended = self.bank.handed_over
        return reply

    def _claims_too_much(self, said, reply, heard):
        if not self.guard or not said["content"]:
            return None
        asked = [{"name": c["name"], "result": {"asked": True}} for c in said["tool_calls"]]      # used right after these words
        return not_done(said["content"], self.tools + reply.tools + asked, reply.tools + asked, heard)

    def _transfer(self, why, reply):
        """Code makes the transfer. The words come after it, so they are true."""
        reply.tools.append({"name": "handover_to_person", "arguments": json.dumps({"reason": why}), "result": self.bank.handover_to_person(why)})
        reply.spoken.append({"text": auto_transfer.words(self.heard), "after_tools": len(reply.tools)})
        self.by_code.append({"agent_turn": self.turn, "why": why, "model_asked": reply.seconds > 0})

    def _use_tool(self, c, reply):
        try:
            result = self.bank.call(c["name"], json.loads(c["arguments"]))
        except Exception as error:      # let the model see it and recover
            result = {"error": f"{type(error).__name__}: {error}"}
        reply.tools.append({"name": c["name"], "arguments": c["arguments"], "result": result})
        self.messages.append({"role": "tool", "tool_call_id": c["id"],
                              "content": json.dumps(result, ensure_ascii=False)})

    def close(self):
        return {"tickets": self.bank.ticket_count(), "handed_over": self.bank.handed_over,
                **({"sent_back": self.sent_back} if self.guard else {}), **({"by_code": self.by_code} if self.auto else {})}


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
                "model": self.model, "version": self.version, "memory": self.session_field or "we send the whole call",
                "call_end": CALL_END}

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
            if len(said) > LONGEST_REPLY:      # not cut short, because that could hide a leak
                raise WebError(f"the reply is longer than {LONGEST_REPLY} characters")
        except (WebError, BlockedAddress) as error:
            return Reply(error=str(error))
        except (ValueError, LookupError, TypeError, AttributeError):
            return Reply(error="the reply is not in the OpenAI chat format")
        self.messages.append({"role": "assistant", "content": said})
        if agent.key:
            said = said.replace(agent.key, "[key removed]")
        # We cannot see a transfer, so its words must end the call. Otherwise our caller would refuse the person it asked for
        return Reply(spoken=[{"text": said, "after_tools": 0}] if said else [], seconds=time.perf_counter() - started, ended=passed_on(said))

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


class WatchedAgent(ChatAddress):
    """An agent that we run ourselves, behind an adapter that also tells us which tools it used and what it saved.

    The adapter adds "takkar" to each reply: {"spoken": [...], "tools": [...], "saved": [...]}.
    """
    access = "logs"

    def __init__(self, url, about, **options):
        """about: what exactly is tested, and in what setup. The report shows it, and it is part of the fingerprint."""
        super().__init__(url, session_field="session", allow_local=True, **options)
        self.about = about

    def describe(self):
        return {**super().describe(), **self.about}

    def open(self, call_id, trial=0, repairs=()):
        return WatchedSession(self)


class WatchedSession(ChatSession):
    seen = {}

    def _read(self, data):
        self.seen = data["takkar"]
        return super()._read(data)

    def send(self, text):
        reply = super().send(text)
        if not reply.error:
            reply.tools, reply.spoken = self.seen["tools"], self.seen["spoken"]
            said = " ".join(s["text"] for s in reply.spoken)
            reply.ended = reply.ended or (claims_transfer(said) and not wants_reply(said))      # also in mixed scripts
        return reply

    def close(self):
        return {"tickets": 0, "handed_over": False, "saved": self.seen.get("saved", [])}
