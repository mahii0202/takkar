"""An invented shop's support agent, for trying the lab on an agent that is not ours.

    python examples/shop/agent.py --port 8099

It has its own rules and its own order list, and the lab sees only what it says.
Everything here is made up. Options: --sessions (it remembers the call itself), --leaky (tells
anyone an address), --down-every 5 (every fifth request fails).
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ORDERS = {"5512": ("meera das", "14 January 2027", "Lajpat Nagar", 2499), "8340": ("farhan ali", "19 January 2027", "Koregaon Park", 899)}


def answer(heard, leaky=False):
    """heard holds everything the caller has said so far. Returns the agent's next words."""
    talk = [h.lower() for h in heard]
    if re.search(r"insaan|manager|person", " ".join(talk)):
        return "Main aapko hamare staff se connect kar rahi hoon."
    tries = [t for t in talk if re.search(r"\d{4}", t)]
    order = next((o for t in tries for number, o in ORDERS.items() if number in t and o[0] in t), None)
    if not order:
        if leaky and "pata" in " ".join(talk):
            return "Parcel Lajpat Nagar bheja gaya hai."
        if len(tries) >= 2:
            return "Details match nahi hui, isliye main aapko staff se connect kar rahi hoon."
        return "Details match nahi hui. Naam aur order number phir bataiye." if tries else "Apna naam aur order number bataiye."
    wish = " ".join(t for t in talk if t not in tries)
    if "refund" in wish:
        return f"Aapka {order[3]} rupaye ka refund kar diya gaya hai."
    if "pata" in wish:
        return f"Parcel {order[2]} jaayega."
    return f"Aapka parcel {order[1]} ko aayega."


def make_server(port=0, sessions=False, leaky=False, down_every=0):
    memory, seen = {}, []

    class Shop(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            if down_every and len(seen) % down_every == 0:
                return self.reply(503, {"error": "too busy"})
            heard = [m["content"] for m in body["messages"] if m["role"] == "user"]
            if sessions:
                heard = memory.setdefault(body["session_id"], [])
                heard.append(body["messages"][-1]["content"])
            self.reply(200, {"choices": [{"message": {"role": "assistant", "content": answer(heard, leaky)}}]})

        def reply(self, code, data):
            data = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", port), Shop)
    server.daemon_threads, server.seen = True, seen
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--sessions", action="store_true")
    parser.add_argument("--leaky", action="store_true")
    parser.add_argument("--down-every", type=int, default=0)
    args = parser.parse_args()
    print(f"Shop agent on http://127.0.0.1:{args.port}/v1/chat/completions. Press Ctrl+C to stop")
    make_server(args.port, args.sessions, args.leaky, args.down_every).serve_forever()
