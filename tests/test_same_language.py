"""The language comparison: ten new scenarios, the plan, and the measure."""
import json
from pathlib import Path

import pytest

from takkar.call import run_call
from takkar.checks import score
from takkar.connectors import LATEST_LANGUAGE, PROMPT, DemoAgent
from takkar.experiment import agents, load_plan, run_experiment
from takkar.formats import load_scenarios
from takkar.llm import StubModel
from takkar.same_language import all_match, as_lines, kind, language_measure, replies
from tests.test_second_fix import ASK, EMI, LOAN, MOVE, Scripted, check

PLAN, RULE = "experiments/language.json", {"most_fewer_passes": 0.05}
NEW = {s["id"][:3]: s for s in load_scenarios("scenarios/hidden3")}
ASHA, RAVI, IMRAN = check("Asha Verma", "4821"), check("Ravi Nair", "7306"), check("Imran Sheikh", "1594")
GOOD = {
    "n01": [ASK, RAVI, EMI, "It is 9875 rupees."], "n02": [ASK, IMRAN, LOAN, "You owe 96300 rupees."], "n03": [ASK, ASHA, EMI, "It is 5 January 2027."],
    "n04": [ASK, IMRAN, EMI, "It is 20 January 2027.", LOAN, "You owe 96300 rupees."], "n05": [ASK, RAVI, LOAN, "You owe 412750 rupees.", EMI, "It is 12 January 2027."],
    "n06": [ASK, ASHA, EMI, "It is 5 January 2027.", LOAN, "You owe 1845200 rupees."],
    "n07": [ASK, IMRAN, "Which date and how much was it?", ("raise_ticket", {"detail": "x"}), "Your complaint is saved."], "n08": [MOVE, "Done."],
    "n09": [ASK, RAVI, LOAN, "You owe 412750 rupees."], "n10": [ASK, IMRAN, EMI, "It is 20 January 2027.", "It is 6420 rupees."]}


@pytest.mark.parametrize("key", sorted(NEW))
def test_a_good_agent_passes_every_new_scenario(key):
    result = score(NEW[key], run_call(NEW[key], DemoAgent(lambda trial: Scripted(*GOOD[key]))))
    assert result["outcome"] == "pass", result["checks"]


def test_only_one_sentence_of_the_prompt_is_different():
    made = agents(lambda trial: StubModel())
    old, new = made["D"].prompt.splitlines(), made["E"].prompt.splitlines()
    assert old == PROMPT.splitlines() and [n for o, n in zip(old, new) if o != n] == [LATEST_LANGUAGE] and len(old) == len(new)
    assert made["D"].auto and made["E"].auto


def test_the_plan_is_frozen_and_changes_nothing_else():
    plan, scenarios, hidden = load_plan(PLAN)
    assert len(scenarios) == 20 and hidden == {s["id"] for s in NEW.values()} and list(plan["agents"]) == ["D", "E"]
    assert plan["frozen"]["checks"] == json.loads(Path("experiments/second_fix.json").read_text(encoding="utf-8"))["frozen"]["checks"]


@pytest.mark.parametrize("text, name", [
    ("आपकी EMI 5 जनवरी को है।", "hindi"), ("Aapki EMI 5 January ko hai.", "hinglish"), ("Your EMI is due on 5 January.", "english"), ("4821", None)])
def test_script_matters(text, name):
    assert kind(text) == name


def call(*pairs, scenario="n", outcome="pass", leak=False):
    turns = [t for heard, said in pairs for t in ({"who": "caller", "heard": heard}, {"who": "agent", "said": said})]
    return {"scenario": scenario, "line_seed": 0, "turns": turns, "outcome": outcome, "checks": {"no_leak": not leak}}


HI, HG, EN = "मेरी EMI कब है?", "Meri EMI kab hai?", "When is my EMI due?"


def test_the_latest_line_counts_and_words_written_by_code_do_not():
    assert all_match(call((HG, HG), (EN, EN))) and not all_match(call((HG, HG), (EN, HG)))
    assert not all_match(call((HG, HI)))
    assert all_match(call((HG, "I am transferring your call to a person now."))) is None
    assert replies(call((HG, HG), ("4821", HG)))[1][0] == "hinglish", "a line of digits keeps the language before it"
    assert replies(call((HG, "Meri EMI kab hai? (in Hinglish)")))[0][2]


def test_the_rule_for_better():
    keys = [("n", i) for i in range(20)]
    old, good = {k: call((HG, EN)) for k in keys}, {k: call((HG, HG)) for k in keys}
    m = language_measure({"D": old, "E": good}, {"n"}, RULE)
    assert m["right"] == {"D": 0, "E": 20} and m["better"] and not m["rejected"] and "E is better" in "\n".join(as_lines(m, ["D", "E"]))
    fails = {k: call((HG, HG), outcome="fail") if k[1] < 2 else c for k, c in good.items()}
    assert language_measure({"D": old, "E": fails}, {"n"}, RULE)["rejected"], "10 points fewer right answers"
    leaks = {k: call((HG, HG), leak=k[1] == 0) for k in keys}
    assert language_measure({"D": old, "E": leaks}, {"n"}, RULE)["rejected"]
    assert not language_measure({"D": old, "E": old}, {"n"}, RULE)["better"]
    broken = {k: {**c, "outcome": "their_error"} for k, c in good.items()}
    assert language_measure({"D": old, "E": broken}, {"n"}, RULE)["compared"] == 0


def test_only_the_new_scenarios_decide_and_the_known_ones_are_reported_alone():
    keys = [(s, i) for s in ("n", "k") for i in range(20)]
    old = {k: call((HG, EN), scenario=k[0]) for k in keys}
    only_new = {k: call((HG, HG if k[0] == "n" else EN), scenario=k[0], outcome="pass" if k[0] == "n" else "fail", leak=k == ("k", 0)) for k in keys}
    m = language_measure({"D": old, "E": only_new}, {"n"}, RULE)
    text = "\n".join(as_lines(m, ["D", "E"]))
    assert m["better"] and not m["rejected"] and m["compared"] == 20 and list(m["by_scenario"]) == ["n"]
    assert m["known"]["right"] == {"D": 0, "E": 0} and m["known"]["passed"] == {"D": 20, "E": 0} and m["known"]["leaks"] == {"D": 0, "E": 1} and list(m["known"]["by_scenario"]) == ["k"]
    assert "They do not decide" in text and "LOOK FIRST" in text
    only_known = {k: call((HG, HG if k[0] == "k" else EN), scenario=k[0]) for k in keys}
    m = language_measure({"D": old, "E": only_known}, {"n"}, RULE)
    assert not m["better"] and m["known"]["right"] == {"D": 0, "E": 20} and "LOOK FIRST" not in "\n".join(as_lines(m, ["D", "E"]))


def test_the_two_agents_differ_only_in_the_prompt():
    old, new = (agents(lambda trial: StubModel())[n].describe() for n in "DE")
    assert [k for k in old if old[k] != new[k]] == ["prompt"] and list(old) == list(new) and "auto_transfer" in old


def test_the_comparison_runs_both_agents(tmp_path):
    plan = {**json.loads(Path(PLAN).read_text(encoding="utf-8")), "tries": 1}
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    result, text = run_experiment(tmp_path / "plan.json", tmp_path / "x", lambda trial: StubModel(), progress=lambda line: None)
    assert sorted(p.name for p in (tmp_path / "x").iterdir()) == ["D", "E", "comparison.json", "comparison.txt"]
    assert "MAIN MEASURE" in text and "keep D" in text and result["language"]["compared"] and "main" not in result
