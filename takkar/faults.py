"""Find which stage broke a failed call, by repairing one stage at a time."""


class NotEnoughReplays(Exception):
    """Too few usable replays to name a cause."""


def find_fault(attempt, k=5, good=0.8, words_differ=lambda: True, tools_differ=True):
    """attempt(trial, true_text, true_tools) returns True when the call passes, or None if
    the replay does not count because our own caller broke it.

    A repair that changes nothing is skipped, or a lucky streak would look like a cause.
    words_differ() - did the agent ever hear something the caller did not say?
    tools_differ   - could the bank under test differ from the known-good one?

    The first repair that works is reported. That is strong evidence, not proof:
    a call can have two faults, and a repaired call may take a different path.
    """
    def rate(**repairs):
        marks = [m for m in (attempt(trial=i, **repairs) for i in range(k)) if m is not None]
        if 2 * len(marks) <= k:
            raise NotEnoughReplays(f"only {len(marks)} of {k} replays could be used")
        return round(sum(marks) / len(marks), 3)

    rates, skipped = {"unchanged": rate(true_text=False, true_tools=False)}, []

    def report(fault):
        return {"fault": fault, "pass_rates": rates, "skipped": skipped}

    if rates["unchanged"] >= good:
        return report("flaky")
    if words_differ():
        rates["true_words"] = rate(true_text=True, true_tools=False)
        if rates["true_words"] >= good:
            return report("hearing")
    else:
        skipped.append("true_words")
    if tools_differ:
        rates["true_words_and_tools"] = rate(true_text=True, true_tools=True)
        if rates["true_words_and_tools"] >= good:
            return report("tools_or_data")
    else:
        skipped.append("true_tools")
    # Perfect inputs did not make it reliable. If it passes now and then, the
    # agent is unstable. If it never passes, the reasoning is wrong.
    return report("flaky" if max(rates.values()) > 0 else "reasoning")
