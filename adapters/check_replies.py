"""Did the model do what the run's name says? Read it from what the model really wrote, not from the settings we sent.

    python adapters/check_replies.py tokens.log --limit 768 --out SETTINGS.txt

tokens.log comes from keep_tokens.py. --limit 0 means that the model must not think at all.
Exit code 1: the replies do not match, so the run must not be used under that name.
"""
import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

TOKEN = re.compile(r"(\d+) (\d+) (-?\d+) '(.*)", re.S)
OPEN, CLOSE = ("<think>", "<|channel>"), ("</think>", "<channel|>")
SPARE = 8      # the server may finish a half-written letter after the limit


def replies(text):
    """{task: [token, ...]} in the order written. A token can hold a line break."""
    found = {}
    for line in re.split(r"\n(?=\d+ \d+ -?\d+ ')", text):
        if token := TOKEN.match(line):
            found.setdefault(token[1], []).append(token[4].rstrip("\n").removesuffix("'"))
    return found


def thinking(tokens):
    """How many tokens of thinking are in one reply. The word "thought" is only the title that one model gives it."""
    inside, thought = False, []
    for token in tokens:
        if token.strip() in OPEN:
            inside = True
        elif token.strip() in CLOSE:
            inside = False
        elif inside:
            thought.append(token)
    if thought and thought[0].strip() == "thought":
        thought = thought[1:]
    return len(thought) if "".join(thought).strip() else 0


def look(text, limit):
    """(does it match?, what we saw in plain words)"""
    counts = [thinking(tokens) for tokens in replies(text).values()]
    if not counts:
        return False, "DOES NOT MATCH: no reply was found, so nothing could be checked."
    thought, most, over = sum(c > 0 for c in counts), max(counts), sum(c > limit + (SPARE if limit else 0) for c in counts)
    seen = f"{len(counts)} replies read. It thought first in {thought}. Longest thinking: {most} tokens."
    if limit == 0:
        return not thought, ("Matches: no thinking. " if not thought else "DOES NOT MATCH: thinking should be off. ") + seen
    if over or not thought:
        return False, f"DOES NOT MATCH: thinking should be on, with at most {limit} tokens. {over} replies went over. " + seen
    return True, f"Matches: thinking on, at most {limit} tokens. {seen} It reached the limit in {sum(c >= limit for c in counts)}."


def check(log, limit, out=None):
    text = Path(log).read_text(encoding="utf-8", errors="replace") if Path(log).exists() else ""
    good, words = look(text, limit)
    if out:
        Path(out).write_text(words + "\n", encoding="utf-8")
    return good, words


def watch(command, checks, cwd=None, every=120):
    """Run a command, print its lines, and stop it if a model breaks its setting. checks: [(log, limit, out), ...]. Returns its exit code, or 3."""
    run = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    last = time.monotonic()
    for line in run.stdout:
        print(line, end="", flush=True)
        if time.monotonic() - last >= every:
            last = time.monotonic()
            for one in checks:
                good, words = check(*one)
                if not good:
                    run.terminate()
                    run.wait()
                    print("STOPPED.", words, flush=True)
                    return 3
    return run.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log")
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--out")
    args = parser.parse_args()
    good, words = check(args.log, args.limit, args.out)
    print(words)
    sys.exit(0 if good else 1)
