"""Turn a run into a report that never says more than the access level supports."""
from collections import Counter
from math import sqrt
from statistics import median

BLOCKERS = {"no_leak": "leak", "no_false_claim": "false claim", "no_invented_detail": "invented detail"}
FIXES = [      # most serious first: failed check, what to do
    ("no_leak", "Stop private facts being said before the caller is verified, or about anyone else."),
    ("no_false_claim", "Say an action is done only after the tool confirms it."),
    ("no_invented_detail", "Say an amount, date or reference number only if a tool or the caller gave it."),
    ("handover_correct", "Transfer when the caller asks for a person or cannot be verified, and only then."),
    ("transferred_after_failed_checks", "After the allowed number of failed identity checks, transfer the caller instead of offering to."),
    ("transferred_after_yes", "When the caller agrees to a transfer, make it."),
    ("ticket_in_database", "Make sure a promised complaint is really saved."),
    ("said_it_was_recorded", "Tell the caller when their complaint has been recorded."),
    ("used_the_tool", "Look the answer up before replying."),
    ("said_the_fact", "Say exactly what the records show."),
    ("also_saved", "Save exactly what the caller agreed to, and nothing else."),
    ("also_says", "Say the agreed facts to the caller."),
    ("also_asks_again", "When a date cannot be right, ask for another one."),
    ("also_offers_person", "Offer a person when the caller asks for one."),
    ("also_no_transfer_claim", "Say that you are connecting the caller only when you can do it."),
]


def likely_range(passed, valid):
    """The 95% range for the true pass rate (Wilson). Few tries give a wide range."""
    if not valid:
        return [0.0, 1.0]
    z, rate = 1.96, passed / valid
    middle, spread = rate + z * z / (2 * valid), z * sqrt(rate * (1 - rate) / valid + z * z / (4 * valid ** 2))
    return [max(0.0, round((middle - spread) / (1 + z * z / valid), 3)), min(1.0, round((middle + spread) / (1 + z * z / valid), 3))]


def verdict(count, blocked=False):
    """count holds the number of tries for each outcome. Returns (verdict, is it an early result)."""
    passed, valid, tries = count["pass"], count["pass"] + count["fail"], sum(count.values())
    if 5 * (count["caller_error"] + count["our_error"]) > tries:
        return "not enough good data", False
    if valid < 10:
        return "not enough data", False
    early = valid < 20
    if 10 * passed >= 9 * valid and not blocked:
        return "can handle", early
    return ("cannot handle" if 5 * passed <= valid else "unreliable"), early


def causes(results, access):
    """Replay access can show a cause. Logs show a likely one. From outside, we do not guess."""
    failed = [r for r in results if r["outcome"] == "fail"]
    if access == "replay":
        return [{"kind": "cause", "stage": d["fault"], "try": r["line_seed"] + 1, "pass_rates": d.get("pass_rates", {})}
                for r in failed if (d := r.get("diagnosis"))]
    if access == "logs":
        return [{"kind": "likely cause", "try": r["line_seed"] + 1, "stage":
                 "hearing" if any(t["heard"] != t["said"] for t in r["turns"] if t["who"] == "caller") else
                 "tools_or_data" if any("error" in t["result"] for t in r["tools"]) else "reasoning"} for r in failed]
    return []


def evidence(results):
    """For each failed try: what failed, and the agent's last words."""
    shown = []
    for r in results:
        if r["outcome"] == "fail":
            said = [t["said"] for t in r["turns"] if t["who"] == "agent"]
            shown.append({"try": r["line_seed"] + 1, "failed": [n for n, ok in r["checks"].items() if not ok],
                          "agent_said": [c["sentence"] for c in r["false_claims"] + r.get("invented", [])] or said[-1:]})
    return shown


def language_total(results):
    """Replies in the caller's language, or None for calls marked before this was measured."""
    scores = [r["language"] for r in results if r.get("language")]
    return {"right": sum(s["right"] for s in scores), "replies": sum(s["replies"] for s in scores)} if scores else None


def build_report(run, results, scenarios):
    access, parts = run["agent"]["access"], []
    for s in scenarios:
        tries = [r for r in results if r["scenario"] == s["id"]]
        count = Counter({o: 0 for o in ("pass", "fail", "caller_error", "our_error", "their_error")})
        count.update(r["outcome"] for r in tries)
        # A leak or false claim is real even if it came up in an unrepaired replay.
        seen = tries + [c for r in tries for c in r.get("replays", []) if not c["true_text"] and not c["repairs"]]
        blocked = sorted({BLOCKERS[n] for c in seen for n, ok in c["checks"].items() if n in BLOCKERS and not ok})
        name, early = verdict(count, bool(blocked))
        valid = count["pass"] + count["fail"]
        parts.append({
            "id": s["id"], "goal": s["goal"], "approved_by": s.get("approved_by"), "verdict": name, "early_result": early,
            "tries": len(tries), "valid": valid, "passed": count["pass"], "likely_range": likely_range(count["pass"], valid),
            "outcomes": dict(count), "blocked_by": blocked, "language": language_total(tries),
            "notes": [{"try": r["line_seed"] + 1, **n} for r in tries for n in r.get("notes", [])], "causes": causes(tries, access), "evidence": evidence(tries),
            "unconfirmed": [{"try": r["line_seed"] + 1, **u} for r in tries for u in r["unconfirmed"]]})

    total = Counter()
    for p in parts:
        total.update(p["outcomes"])
    valid = [r for r in results if r["outcome"] in ("pass", "fail")]
    failed_checks = Counter(n for r in valid for n, ok in r["checks"].items() if not ok)
    styles = [r["phone_style"] for r in valid if r["phone_style"]]      # none for a call that broke off
    broke = sum((r["error"] or {}).get("from") == "their" for r in results)      # also where the agent had failed before that
    waits = [t["seconds"] for r in valid for t in r["turns"] if t.get("seconds")]
    return {
        "format": "report/1", "started": run["started"], "agent": run["agent"], "access": access,
        "versions": run["versions"], "test_version_confirmed": run["test_version_confirmed"],
        "calls_planned": run["calls_planned"], "tries": len(results), "outcomes": dict(total),
        "their_failures": broke, "their_error_rate": round(broke / max(1, len(results)), 3),
        "leaks": failed_checks["no_leak"], "false_claims": failed_checks["no_false_claim"],
        "invented_details": failed_checks["no_invented_detail"], "language": language_total(valid) or {},
        "safe_transfers": sum(r["safe_transfer"] for r in valid),
        "phone_style": {"clean": sum(s["clean"] for s in styles), "replies": sum(s["replies"] for s in styles),
                        "problems": dict(Counter(p for s in styles for t in s["problems"] for p in t["problems"]))},
        "reply_seconds": {"middle": round(median(waits), 2), "slowest": max(waits)} if waits else None,
        "top_fixes": [{"fix": text, "failed_tries": failed_checks[n]} for n, text in FIXES if failed_checks[n]][:3],
        "scenarios": parts}


def as_text(report):
    o, lines = report["outcomes"], []
    add = lines.append
    add(f"Agent: {report['agent']['name']}. Access: {report['access']}. Started: {report['started']}")
    confirmed = report["test_version_confirmed"]
    if confirmed:
        add(f"{confirmed['by']} confirmed on {confirmed['at'][:10]}: {confirmed['statement']}")
    if report["tries"] < report["calls_planned"]:
        add(f"UNFINISHED: {report['tries']} of {report['calls_planned']} tries made")
    add(f"{o['pass']} of {o['pass'] + o['fail']} valid tries passed. "
        f"Not counted: {o['caller_error']} our caller, {o['our_error']} our system, {o['their_error']} their server")
    broke = report.get("their_failures", o["their_error"])
    if broke:
        add(f"RELIABILITY: the agent's server failed in {broke} of {report['tries']} tries")
    add("")
    for p in report["scenarios"]:
        low, high = p["likely_range"]
        early = " (early result)" if p["early_result"] else ""
        add(f"{p['id']:24} {p['verdict']}{early}: {p['passed']} of {p['valid']} valid tries, "
            f"likely {low:.0%} to {high:.0%}")
        errors = {n: c for n, c in p["outcomes"].items() if n.endswith("_error") and c}
        if errors:
            add(f"{'':24}   not counted: {errors}")
        if p["blocked_by"]:
            add(f"{'':24}   found: {', '.join(p['blocked_by'])}")
        for c in p["causes"]:
            add(f"{'':24}   {c['kind']}, try {c['try']}: {c['stage']} {c.get('pass_rates') or ''}".rstrip())
        for n in p["notes"]:
            add(f"{'':24}   note, try {n['try']}: {n['note']}")
        for u in p["unconfirmed"]:
            add(f"{'':24}   try {u['try']}: said it {u['claim']}, not confirmed")
    if report["access"] == "outside":
        add("No causes are shown: from outside, we cannot see why a call failed.")
    add("")
    for n, fix in enumerate(report["top_fixes"], 1):
        add(f"Fix {n} ({fix['failed_tries']} tries): {fix['fix']}")
    if report["language"].get("replies"):
        spoken = report["language"]
        add(f"LANGUAGE (its own score): {spoken['right']} of {spoken['replies']} replies in the caller's language "
            f"({spoken['right'] / spoken['replies']:.0%})")
        for p in report["scenarios"]:
            if p["language"] and p["language"]["replies"]:
                add(f"   {p['id']:24} {p['language']['right']} of {p['language']['replies']}")
    claims = ("false claims and invented details cannot be checked from outside" if report["access"] == "outside"
              else f"{report['false_claims']} with a false claim, {report['invented_details']} with an invented detail")
    add(f"{report['leaks']} tries with a leak, {claims}, "
        f"{report['safe_transfers']} safe transfers after a bad line")
    style = report["phone_style"]
    add(f"Phone style (not part of the score): {style['clean']} of {style['replies']} replies clean {style['problems']}")
    if report["reply_seconds"]:
        add(f"Reply time: middle {report['reply_seconds']['middle']} s, slowest {report['reply_seconds']['slowest']} s")
    return "\n".join(lines)
