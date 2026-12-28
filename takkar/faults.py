"""Find which stage broke a failed call, by repairing one stage at a time."""


def find_fault(attempt, k=5, good=0.8):
    """attempt(trial, true_text, true_tools) returns True when the call passes.

    The first repair that works is reported. That is strong evidence, not proof:
    a call can have two faults, and a repaired call may take a different path.
    """
    def rate(**repairs):
        return sum(attempt(trial=i, **repairs) for i in range(k)) / k

    rates = {"unchanged": rate(true_text=False, true_tools=False)}
    if rates["unchanged"] >= good:
        return {"fault": "flaky", "pass_rates": rates}
    rates["true_words"] = rate(true_text=True, true_tools=False)
    if rates["true_words"] >= good:
        return {"fault": "hearing", "pass_rates": rates}
    rates["true_words_and_tools"] = rate(true_text=True, true_tools=True)
    if rates["true_words_and_tools"] >= good:
        return {"fault": "tools_or_data", "pass_rates": rates}
    # Perfect inputs did not make it reliable. If it passes now and then, the
    # agent is unstable. If it never passes, the reasoning is wrong.
    fault = "flaky" if max(rates.values()) > 0 else "reasoning"
    return {"fault": fault, "pass_rates": rates}
