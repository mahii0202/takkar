"""Measure how fast a run goes, and compare runs made with more calls at once."""
import shutil
import subprocess
import threading
import time
from collections import Counter
from statistics import median


def gpu_memory():
    """Memory in use on all GPUs in MB, or None if there is no NVIDIA GPU to ask."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10)
        return sum(int(line) for line in out.stdout.split()) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


class Stopwatch:
    """Times a run and watches the highest GPU memory in use."""

    def __init__(self, read_memory=gpu_memory, every=2):
        self.read_memory, self.every = read_memory, every
        self.memory, self.over = None, threading.Event()

    def __enter__(self):
        self.started = time.perf_counter()
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.watcher.start()
        return self

    def _watch(self):
        while True:
            now = self.read_memory()
            if now is None:
                return
            self.memory = max(now, self.memory or 0)
            if self.over.wait(self.every):
                return

    def __exit__(self, *_):
        self.seconds = round(time.perf_counter() - self.started, 2)
        self.over.set()
        self.watcher.join(15)


def compare_speed(runs):
    """runs: (run, calls, speed) for each level. The first one is what the others are compared with.

    A changed outcome is not proof of a problem: a real model answers differently each time.
    """
    def main_outcomes(calls):
        return {(c["scenario"], c["line_seed"]): c["outcome"] for c in calls if not c["trial"]}

    first, rows = main_outcomes(runs[0][1]), []
    for run, calls, speed in runs:
        outcomes = main_outcomes(calls)
        if outcomes.keys() != first.keys():
            raise SystemExit("These runs do not contain the same calls")
        count = Counter(outcomes.values())
        waits = [t["seconds"] for c in calls for t in c["turns"] if t.get("seconds")]
        rows.append({
            "at once": speed["parallel"], "calls": speed["calls"],
            "calls a minute": round(60 * speed["calls"] / speed["seconds"], 1) if speed["seconds"] else None,
            "reply middle s": round(median(waits), 2) if waits else None, "reply slowest s": max(waits, default=None),
            "GPU memory MB": speed["gpu_memory_mb"], "passed": f"{count['pass']} of {count['pass'] + count['fail']}",
            "different outcome": sum(outcomes[k] != first[k] for k in first)})
    return rows


def as_table(rows):
    show = lambda v: "not measured" if v is None else str(v)
    names = list(rows[0])
    lines = [names, ["---"] * len(names), *[[show(r[n]) for n in names] for r in rows]]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)
