"""Stand between an agent and its model, and keep every request and every raw answer in a file.

    python adapters/record.py --to http://127.0.0.1:8080/v1 --out raw.jsonl --port 8085

It changes nothing in the request or the answer. It talks to one address only, the one in --to.
For a paid service: --key-from NAME takes the key from that environment variable and adds it here, so the agent never holds it.
The key is never written to the file or to the screen. --most stops after that many requests, so a fault cannot run up a bill.
"""
import argparse
import http.client
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HIDDEN = "[key removed]"


class Recorder:
    def __init__(self, to, out, key=None, most=None, wait=0.0, seconds=300):
        self.to, self.out, self.key, self.most, self.wait, self.seconds = urlsplit(to), Path(out), key, most, wait, seconds
        if self.to.scheme != "https" and self.to.hostname not in ("127.0.0.1", "localhost"):
            raise SystemExit("Only an https address, or this computer")
        self.lock, self.last = threading.Lock(), 0.0
        # Requests of an earlier start count too, so starting again does not give a new allowance
        self.made = len(self.out.read_text(encoding="utf-8").splitlines()) if self.out.exists() else 0

    def clean(self, text):
        return text.replace(self.key, HIDDEN) if self.key else text

    def ask(self, path, body):
        """Send one request on. Returns the open answer."""
        kind = http.client.HTTPSConnection if self.to.scheme == "https" else http.client.HTTPConnection
        line = kind(self.to.hostname, self.to.port, timeout=self.seconds)
        headers = {"Content-Type": "application/json", "Content-Length": str(len(body))}
        if self.key:
            headers.update({"Authorization": f"Bearer {self.key}", "api-subscription-key": self.key})
        line.request("POST", self.to.path.rstrip("/") + path, body, headers)
        return line.getresponse()

    def pass_on(self, path, body, start, send):
        """One request at a time. start(status, type) and send(bytes) go back to the agent as the answer arrives."""
        with self.lock:
            if self.most is not None and self.made >= self.most:
                print(f"STOPPED: {self.most} requests were made, and that is the limit", file=sys.stderr, flush=True)
                start(403, "application/json")
                return send(b'{"error": {"message": "our own request limit was reached"}}')
            time.sleep(max(0.0, self.last + self.wait - time.monotonic()))
            self.made += 1
            self.last, begun, got, status, problem = time.monotonic(), time.time(), [], None, None
            try:
                answer = self.ask(path, body)
                status = answer.status
                start(status, answer.getheader("Content-Type", "application/json"))
                while piece := answer.read1(65536):
                    got.append(piece)
                    send(piece)
            except (OSError, http.client.HTTPException) as error:
                problem = self.clean(f"{type(error).__name__}: {error}")
                if status is None:
                    start(502, "application/json")
                    send(json.dumps({"error": {"message": problem}}).encode())
            finally:      # kept even if the agent hung up, or the answer broke off
                kept = {"number": self.made, "at": round(begun, 2), "seconds": round(time.time() - begun, 2), "status": status, "problem": problem,
                        "request": self.clean(body.decode("utf-8", "replace")), "answer": self.clean(b"".join(got).decode("utf-8", "replace"))}
                with open(self.out, "a", encoding="utf-8", newline="\n") as file:
                    file.write(json.dumps(kept, ensure_ascii=False) + "\n")


def serve(recorder, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))

            def start(status, kind):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.end_headers()      # no length: the answer ends when the connection closes

            def send(piece):
                self.wfile.write(piece)
                self.wfile.flush()
            recorder.pass_on(self.path[3:] if self.path.startswith("/v1/") else self.path, body, start, send)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", required=True, help="the model's address, up to and with /v1")
    parser.add_argument("--out", required=True)
    parser.add_argument("--port", type=int, default=8085)
    parser.add_argument("--key-from", help="environment variable that holds the key. Never type the key itself")
    parser.add_argument("--most", type=int, help="stop after this many requests")
    parser.add_argument("--wait", type=float, default=0.0, help="least seconds between two requests")
    args = parser.parse_args()
    key = os.environ.get(args.key_from, "").strip() if args.key_from else None
    if args.key_from and not key:
        raise SystemExit(f"The environment variable {args.key_from} is empty")
    server = serve(Recorder(args.to, args.out, key, args.most, args.wait), args.port)
    print(f"recording on port {args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
