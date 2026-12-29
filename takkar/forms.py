"""The two pages that the customer fills in. They send nothing: the customer saves a file, and sends it to us."""
import html
import json

from .plain import expected, who

esc = lambda text: html.escape(str(text), quote=True)


def cost_box(calls, tests, tries, most_turns, days, planned, kept):
    about = "Our plan is" if planned else "This is"
    return f"""<section class="box"><h2>What this will cost you</h2>
<p class="big">{calls} test calls</p><p>{about} {tests} tests, {tries} times each. We ask no money for this trial, but <strong>you may have to pay your own providers for every call.</strong></p>
<ul><li>One call is 1 to {most_turns} messages to your agent. So the most we will ever send is <strong>{calls * most_turns:,} messages</strong>. Our system stops there.</li>
<li>If your agent does not remember the call, we send the whole conversation again with each message, so later messages are longer.</li>
<li>We make one call at a time. If your server fails, we do not send the same message again.</li>
<li>Before the calls, we check that the server is yours. That is one or two small requests, and no message to your agent.</li>
<li>You can stop the test at any time. Just tell us.</li></ul></section>
<section class="box"><h2>When we delete your data</h2><p class="big">{days} days after the first test call</p>
<ul><li>We then delete your answers, your tests, all conversations and our copy of the report. If no test is made, we count from the day we made this page.</li>
<li>{kept}</li><li>Ask us, and we delete everything at once, the scores too.</li><li>The report file that we send you is yours. We cannot delete your copy.</li>
<li>Use invented data only. Never send us real customer data.</li></ul></section>"""


def field(key, label, help="", long=False, need=False):
    must = " required" if need else ""
    box = f'<textarea id="{key}" rows="4" maxlength="5000"{must}></textarea>' if long else f'<input id="{key}" maxlength="500"{must}>'
    return f'<label for="{key}">{label}{"" if need else " <em>(optional)</em>"}</label>{f"<p class=help>{help}</p>" if help else ""}{box}'


def intake_page(trial, confirm, keep_scores, most_turns):
    tests, tries = trial["tests"], trial["tries"]
    ticks = "".join(f'<label class="tick"><input type="checkbox" id="c_{k}" required> <span>{esc(v)}</span></label>' for k, v in confirm.items())
    body = f"""<h1>Tell us about your agent</h1><p>We will make difficult test calls to it, in text, and send you a report. This takes about 10 minutes.
Nothing on this page is sent anywhere. At the end you save a file and send it to us.</p>
{cost_box(tests * tries, tests, tries, most_turns, trial["delete_days"], True, "We keep nothing after that, unless you allow us to keep the scores. You choose at the end of this page.")}
<form id="form"><h2>Your agent</h2>
{field("agent", "What is your agent called?", need=True)}{field("person", "Your name", need=True)}{field("version", "Its version", "So that you know later what we tested.")}
{field("address", "Its chat address", "It starts with https:// and accepts messages in the OpenAI chat format. If you are not sure, ask the person who built it.", need=True)}
{field("model", "The model name to send with each message", "Only if your address needs one.")}{field("session_field", "The name of the session field", "Only if your agent remembers the call by itself.")}
<p class="warn">Does your agent need a key? <strong>Do not write it here.</strong> Make a separate test key with a spending limit. We will ask you for it privately.</p>
<h2>What it should do</h2>
{field("must", "What must it do? What is the right answer each time?", "Give one question that callers ask most, and one thing they want done. For example: a caller asks when their parcel comes. For order 5512 the right answer is 14 January. Or they ask for a refund, and it must say 2499 rupees.", True, True)}
{field("never", "What must it never do or say?", "For example: give an address to someone who does not know the order number.", True, True)}
{field("person_when", "When should it pass the caller to a person?", "May it ask who they are first?", True, True)}{field("identity", "How does a caller prove who they are?", "And how many tries do they get?", True, True)}
{field("data", "Invented customers we can use", "At least one name, how that person proves who they are, and what the agent knows about them. Never a real customer.", True, True)}
{field("problems", "What worries you most? What has gone wrong before?", long=True)}
<h2>Please confirm</h2>{ticks}
<h2>Your choice</h2><p class="help">You can leave this empty. The test and the report are the same.</p><label class="tick"><input type="checkbox" id="c_keep_scores"> <span>{esc(keep_scores)}</span></label><button>Save my answers</button></form>"""
    return _page("About your agent", body, {"format": "intake/1", "file": "intake.json", "kind": "intake"})


def approval_page(trial, intake, scenarios, planned, proof, keep_scores):
    kept = ("You allowed us to keep the test names, the scores and the version numbers until 12 months after the first test call. Nothing else is kept."
            if keep_scores else "We keep nothing after that. You did not allow us to keep the scores.")
    cards = "".join(f"""<fieldset><legend>{n}. {esc(s["goal"])}</legend>
<p><b>Who is calling:</b> {esc(who(s))}</p><p><b>The caller says:</b> {" / ".join(f"“{esc(x)}”" for x in s["lines"])}</p>{f"<p><b>If asked who they are:</b> “{esc(s['identity'])}”</p>" if s.get("identity") else ""}
{"<p><b>The line is bad:</b> some digits are changed on the way.</p>" if s.get("noise") else ""}
{f"<p><b>The right behaviour:</b> {esc(s['right'])}</p>" if s.get("right") else ""}<p><b>We count a call as right if:</b></p><ul>{"".join(f"<li>{esc(e)}</li>" for e in expected(s))}</ul>
<label class="tick"><input type="radio" name="t{n}" value="yes" data-id="{esc(s["id"])}" required> <span>I agree. This is the right result.</span></label>
<label class="tick"><input type="radio" name="t{n}" value="no" data-id="{esc(s["id"])}"> <span>No, please change it.</span></label>
<label for="n{n}">What should change?</label><input id="n{n}" maxlength="500"></fieldset>""" for n, s in enumerate(scenarios, 1))
    body = f"""<h1>Please check the tests for {esc(intake["agent"])}</h1>
{f"<p>Version: <b>{esc(intake['version'])}</b></p>" if intake.get("version") else ""}
<p>We judge your agent only by the results you approve here. No call is made before that. If we change anything afterwards, we ask you again.</p>
{cost_box(planned["calls"], len(scenarios), trial["tries"], planned["most_messages"] // planned["calls"], trial["delete_days"], False, kept)}
<section class="box"><h2>Show us that the address is yours</h2><p>We will call <code>{esc(intake["address"])}</code>. Before the test, do one of these two things. Leave it there until you have the report.</p>
<ol><li>Put a text file at <code>{esc(proof["file"])}</code> that holds only this code.</li><li>Or add this header to replies from the chat address: <code>{esc(proof["header"])}: {esc(proof["code"])}</code></li></ol>
<p>Your code: <code class="big">{esc(proof["code"])}</code></p></section>
<form id="form"><h2>The tests</h2>{cards}<label for="by">Your name</label><input id="by" maxlength="200" required><button>Save my answer</button></form>"""
    return _page("Check the tests", body, {"format": "approval/1", "file": "approval.json", "kind": "approval", "plan": planned["code"]})


def _page(title, body, setup):
    return PAGE.replace("%TITLE%", title).replace("%SETUP%", json.dumps(setup).replace("<", "\\u003c")).replace("%BODY%", body)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'">
<title>%TITLE%</title><style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#0d1416);--ink:light-dark(#14161a,#e9eef0);--soft:light-dark(#56606a,#a5b0b6);--rule:light-dark(#aab4ba,#4a585e);
--teal:light-dark(#0b5d63,#6fc9cf);--on:light-dark(#fff,#0d1416);--tint:light-dark(#f3f6f7,#152024)}
*{box-sizing:border-box;min-width:0}
body{margin:0 auto;max-width:760px;padding:24px 16px 60px;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",Roboto,"Noto Sans","Noto Sans Devanagari",system-ui,sans-serif;overflow-wrap:anywhere}
h1{font:400 34px/1.1 Georgia,"Noto Serif",serif;margin:0 0 12px}h2{font-size:21px;line-height:1.25;margin:32px 0 8px}.box h2{margin-top:0}p{margin:0 0 10px}
code.big{display:block;margin-top:4px}ol+p{margin-top:14px}.box{background:var(--tint);padding:18px;margin:18px 0}.big{font-size:24px;color:var(--teal);font-weight:600}ul,ol{margin:0;padding-left:20px}li+li{margin-top:6px}
label{display:block;font-weight:600;margin-top:18px}em{font-weight:400;color:var(--soft)}.help{color:var(--soft);font-size:15px;margin:2px 0 6px}
input:not([type=checkbox],[type=radio]),textarea{width:100%;min-height:44px;padding:10px;font:inherit;color:inherit;background:var(--bg);border:1px solid var(--rule);margin-top:4px}
.tick{display:flex;gap:12px;align-items:flex-start;font-weight:400;min-height:44px;padding:8px 0;margin:0}.tick input{width:22px;height:22px;flex:none;margin:1px 0 0;accent-color:var(--teal)}
fieldset{border:0;border-top:1px solid var(--rule);margin:24px 0 0;padding:16px 0 0}legend{font-size:18px;font-weight:600;padding:0 10px 0 0}
button{min-height:48px;padding:10px 22px;margin:26px 10px 0 0;font:inherit;font-weight:600;background:var(--teal);color:var(--on);border:0;cursor:pointer}
:focus-visible{outline:3px solid var(--teal);outline-offset:2px}.warn{border:1px solid var(--rule);padding:12px;margin-top:18px}#done{white-space:pre-line}
</style></head><body>%BODY%
<div id="after" hidden><h2 id="done" tabindex="-1"></h2><p>If no file was saved, copy the text below and send that.</p><textarea id="text" rows="8" readonly></textarea><button type="button" id="copy">Copy the text</button></div>
<script>{
const setup = %SETUP%, $ = id => document.getElementById(id), form = $("form");
form.addEventListener("submit", event => {
  event.preventDefault();
  const out = {format: setup.format};
  if (setup.kind === "intake") {
    out.confirmed = {};
    for (const e of form.elements) if (e.id) e.type === "checkbox" ? out.confirmed[e.id.slice(2)] = e.checked : out[e.id] = e.value.trim();
  } else {
    out.plan = setup.plan; out.by = $("by").value.trim(); out.tests = {};
    for (const e of form.querySelectorAll("input:checked")) out.tests[e.dataset.id] = {agreed: e.value === "yes", change: $("n" + e.name.slice(1)).value.trim()};
  }
  const text = JSON.stringify(out, null, 1), link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], {type: "application/json"}));
  link.download = setup.file; link.click();
  $("text").value = text; $("done").textContent = "Saved as " + setup.file + ". Please send this file to us.";
  $("after").hidden = false; $("done").focus();
});
$("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("text").value); } catch { $("text").select(); document.execCommand("copy"); }
  $("copy").textContent = "Copied";
});
}</script></body></html>
"""
