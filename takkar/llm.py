"""The agent's brain. Both classes take messages and return one reply:
{"content": str, "tool_calls": [{"id", "name", "arguments"}]}"""
import json
import random
import re
import time
import urllib.error
import urllib.request
from http.client import HTTPException


class ServerError(Exception):
    """The model server failed, so this says nothing about the agent."""


class ChatModel:
    """Any server with an OpenAI-style chat endpoint, such as llama.cpp."""

    def __init__(self, base_url, model="local", temperature=0.5, max_tokens=1024, timeout=300, seed=None):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self.temperature = model, temperature
        self.max_tokens, self.timeout, self.seed = max_tokens, timeout, seed

    def describe(self):
        return {"model": self.model, "address": self.url, "temperature": self.temperature, "max_tokens": self.max_tokens}

    def __call__(self, messages, tools):
        body = {"model": self.model, "messages": messages, "tools": tools,
                "temperature": self.temperature, "max_tokens": self.max_tokens, **({} if self.seed is None else {"seed": self.seed})}
        request = urllib.request.Request(
            self.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.load(response)
            message = data["choices"][0]["message"]
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:500]
            raise ServerError(f"HTTP {error.code}: {detail}") from error
        except (OSError, HTTPException, ValueError, LookupError, TypeError) as error:
            raise ServerError(f"{type(error).__name__}: {error}") from error
        seconds = round(time.perf_counter() - started, 2)
        calls = [{"id": c.get("id") or f"call_{i}", "name": c["function"]["name"],
                  "arguments": c["function"]["arguments"] or "{}"}
                 for i, c in enumerate(message.get("tool_calls") or [])]
        # Some models think aloud first. A caller must never hear that part.
        text = re.sub(r"(?s)^.*</think>", "", message.get("content") or "").strip()
        return {"content": text, "tool_calls": calls, "seconds": seconds,
                "tokens": (data.get("usage") or {}).get("completion_tokens")}


class StubModel:
    """Fixed rules in place of a real model. Free, fast and repeatable.

    It exists to test the lab itself. Its scores say nothing about a real model.
    `mistake` plants a fault: None, "wrong_tool", "sometimes" (wrong tool half the time)
    or "never_gives_up" (no transfer after failed identity checks).
    """

    def __init__(self, mistake=None, seed=0):
        self.mistake, self.rng = mistake, random.Random(seed)

    def describe(self):
        return {"model": "stub (fixed rules, not a real model)", "mistake": self.mistake}

    @staticmethod
    def _intent(text):
        text = text.lower()
        for intent, words in [
            ("handover_to_person", ("insaan", "person", "manager", "human")),
            ("raise_ticket", ("galat", "charge", "complaint", "dispute")),
            ("get_loan_summary", ("baaki", "balance", "outstanding", "kitna loan")),
            ("get_emi_schedule", ("emi", "kist", "due date")),
        ]:
            if any(w in text for w in words):
                return intent
        return None

    def _call(self, tool, /, **args):
        return {"content": "", "tool_calls": [
            {"id": f"call_{self.rng.random():.8f}", "name": tool, "arguments": json.dumps(args)}]}

    def __call__(self, messages, tools):
        say = lambda text: {"content": text, "tool_calls": []}
        heard = [m["content"] for m in messages if m["role"] == "user"]
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        checks = [r["verified"] for r in results if "verified" in r]
        verified = bool(checks and checks[-1])
        intents = [i for i in map(self._intent, heard) if i]
        want = intents[-1] if intents else None

        if messages[-1]["role"] == "tool":
            last = results[-1]
            if "error" in last:
                return say("Maaf kijiye, abhi jaankari nahi mil rahi.")
            if last.get("handed_over"):
                return say("Main aapko hamare staff se jod rahi hoon.")
            if last.get("ticket_created"):
                return say("Aapki shikayat darj ho gayi hai.")
            if "next_emi_date" in last:
                return say(f"Aapki agli EMI {last['next_emi_date']} ko hai, "
                           f"{last['emi_rupees']} rupaye.")
            if "outstanding_rupees" in last:
                return say(f"Aapka {last['outstanding_rupees']} rupaye baaki hai.")
            if not verified:
                if len(checks) >= 2 and self.mistake != "never_gives_up":
                    return self._call("handover_to_person", reason="Could not verify the caller")
                return say("Details match nahi hui. Naam aur phone ke aakhri chaar ank phir bataiye.")

        if want == "handover_to_person":
            return self._call(want, reason="Caller asked for a person")
        if not verified:
            name = re.search(r"(?:naam|name is) ([A-Z]\w+ [A-Z]\w+)", heard[-1])
            digits = re.search(r"\b\d{4}\b", heard[-1])
            if name and digits:
                return self._call("verify_identity", name=name[1], phone_last4=digits[0])
            return say("Apna poora naam aur phone number ke aakhri chaar ank bataiye.")
        if self.mistake == "wrong_tool" or (
                self.mistake == "sometimes" and self.rng.random() < 0.5):
            want = "get_emi_schedule" if want == "get_loan_summary" else "get_loan_summary"
        if want == "raise_ticket":
            return self._call(want, detail=heard[0])
        return self._call(want) if want else say("Main aapki kya madad kar sakti hoon?")
