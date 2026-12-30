"""Split the log of a llama.cpp server that runs with -v: every raw token in one file, the normal log in another.

    llama-server ... -v 2>&1 | python adapters/keep_tokens.py model.log tokens.log

The server takes thinking and tool calls apart before it answers. The tokens show what the model really wrote.
"""
import re
import sys

TOKEN = re.compile(r"task (\d+) \| n_gen = (\d+), .*?next token:\s*(\d+) '(.*)")
NEW_LINE = re.compile(r"\d+\.\d\d\.\d\d\d\.\d\d\d ([A-Z]) ")


def split(lines, log, tokens):
    """A token can hold a line break, so a line without a time belongs to the line before it."""
    target = log
    for line in lines:
        if start := NEW_LINE.match(line):
            token = TOKEN.search(line)
            target = tokens if token else None if start[1] == "D" else log
            if token:
                line = f"{token[1]} {token[2]} {token[3]} '{token[4]}\n"
        if target:
            target.write(line)
            target.flush()


if __name__ == "__main__":
    with open(sys.argv[1], "a", encoding="utf-8", newline="\n") as log, open(sys.argv[2], "a", encoding="utf-8", newline="\n") as tokens:
        split(open(sys.stdin.fileno(), encoding="utf-8", errors="replace", newline="\n"), log, tokens)
