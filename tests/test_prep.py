"""Prep sheets (resume/prep.py): what a hackathon or a program gets where a job gets a resume pack.

The dates are the part that can cost him something, so most of this is about them: nothing planned for a day
that has passed, registration first when it closes tomorrow, and nothing stated that the organiser didn't state.

Run:  python tests/test_prep.py
"""
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import resume.apply as A
import resume.prep as P
import resume.push as S
from resume.eligibility import CHECK, YES, Verdict

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

T = date(2027, 1, 1)
profile = {"basics": {"name": "M"}, "projects": [
    {"name": "web", "x_tagline": "a shop page", "x_techline": "HTML", "highlights": ["A catalogue page."]},
    {"name": "guard", "x_resume_name": "Guard", "x_tagline": "a permission system for AI agents", "x_techline": "TypeScript · MCP", "highlights": ["Sorts AI agent tools by risk."]},
    {"name": "notes-repo", "highlights": ["AI agents AI agents AI agents"]}]}
item = {"title": "Agent Hack", "url": "https://agent-hack.devfolio.co", "source": "devfolio", "tags": ["hackathon"], "description": "hackathon | Pune", "deadline": "2027-01-18"}
full = {"description": "Build AI agents. Real AI agents, in TypeScript.", "location": "Pune, India",
        "event": {"team": [3, 5], "starts": "2027-02-06T03:30:00+00:00", "prizes": ["Rank 2: ₹45,000, pre-placement internship"],
                  "rounds": [("Round 1: abstract", "2027-01-02T23:18:00+05:30", "2027-01-20T23:59:00+05:30"), ("Old round", "2026-12-01", "2026-12-02")]}}

md, cap = P.build(item, full, Verdict(CHECK, [(CHECK, "needs a team of 3–5")]), profile, T)
at = lambda what: next((l for l in md.splitlines() if what in l), "")
check("1. the plan is worked back from the closing day", "**14 Jan**" in at("one-page idea below") and "**16 Jan**" in at("- [ ] **16 Jan** Register.") and "**11 Jan** Find 2 more people" in md, md[:900])
check("1b. ...a round and the start are on it, a round that is over is not", "**2 Jan** Round 1: abstract: 2 Jan to 20 Jan." in md and "**6 Feb** It starts." in md and "Old round" not in md, md[:1400])
days = [l for l in md.splitlines() if l.startswith("- [ ] **")]
check("1c. ...in date order", days == sorted(days, key=lambda l: (lambda d, m: (m == "Feb", int(d)))(*re.match(r"- \[ \] \*\*(\d+) (\w+)", l).groups())), days)
check("2. his closest resume project comes first, in his own words, and a repo he doesn't show stays out",
      md.index("**Guard**: a permission system for AI agents") < md.index("**web**") and "notes-repo" not in md)
check("3. in person: it says what that costs him", "travel" in md)
check("4. the caption fits Telegram and leads with what decides", len(cap) <= 1024 and "closes 18 Jan (17 days)" in cap and "team of 3–5" in cap and "pre-placement" in cap and "Start from: Guard" in cap, cap)

check("4b. the organiser's closing time beats the saved date; midnight is the evening before",
      "closes 13 Jan" in P.build({**item, "deadline": "2027-01-14"}, {**full, "closes": "2027-01-14T00:00:00+05:30"}, Verdict(YES, []), profile, T)[1])
off, offcap = P.build({**item, "title": "Kite Fest", "description": "kites"}, {}, Verdict(YES, []), profile, T)
check("4c. nothing in common: it says so, and the caption names no project", "names no topic your projects share" in off and "Start from" not in offcap, off)
first = lambda n, team=(2, 4): P.steps(T, T + timedelta(days=n), None, team, [])
check("5. closes tomorrow: registering comes first, then the team", [s for _, s in first(1)][0].startswith("Register first. It closes tomorrow") and all(d == T for d, _ in first(1)), first(1))
check("5b. closes tonight", "tonight" in first(0)[0][1])
check("5c. nothing is ever planned before today", all(d >= T for n in range(0, 12) for d, _ in first(n)))
check("5d. alone: no team to find", not any("Find" in s for _, s in first(10, (1, 1))))
bare, bcap = P.build({"title": "GSoC", "url": "https://x", "source": "programs", "tags": ["program"], "description": ""}, {}, Verdict(YES, []), {"projects": []}, T)
prog, _ = P.build({"title": "GSoC", "url": "https://x", "source": "programs", "tags": ["program"], "description": "", "deadline": "2027-02-07"}, {}, Verdict(YES, []), profile, T)
check("5e. a program is applied to, with no team, repo or one-page idea", "Last day to apply" in prog and not any(w in prog for w in ("egister.", "one-page", "mix colleges", "repo,")), prog)
check("6. nothing stated is said as nothing stated", "states no dates" in bare and "No prizes are stated" in bare and "None" not in bare + bcap and "one page" not in bare, bare)

check("7. rupees as written in India", [P.money(x) for x in (500, 70000, 120000, 12000000)] == ["₹500", "₹70,000", "₹1,20,000", "₹1,20,00,000"] and P.money(1500, "USD") == "USD 1,500")
pz = A._unstop_prizes([{"rank": "Rank 1", "cash": 2500, "currencyCode": "INR", "others": None}, {"rank": "Rank 2", "cash": 0, "pre_placement_internship": 1, "others": "<b>Mentoring</b>"},
                       {"rank": "Rank 3", "cash": None, "others": ""}])
check("8. a pre-placement internship leads the prizes, an empty one is dropped", pz == ["Rank 2: pre-placement internship, Mentoring", "Rank 1: ₹2,500"], pz)

# a 📦/🗺 tap: the kind decides what is built
tmp = Path(tempfile.mkdtemp()); A.APPLICATIONS_DIR = tmp
(tmp / "h.json").write_text(json.dumps({"runs": [{"date": "2027-01-01", "items": [{**item, "key": "a" * 12}, {"title": "ML Intern", "key": "b" * 12, "tags": ["internship"], "source": "unstop", "url": "https://x"}]}]}), encoding="utf-8")
config.HISTORY_FILE, A._profile, A.fetch_full_jd = tmp / "h.json", lambda: profile, lambda i: full
built = []
S.pack_one = lambda i, *a, **k: built.append(i["title"]) or "built"
S.run_key("a" * 12, dry=True); S.run_key("b" * 12, dry=True)
sheets = list(tmp.glob("*/prep.md"))
check("9. a hackathon gets a prep sheet, an internship the resume pack", built == ["ML Intern"] and len(sheets) == 1 and "Agent Hack" in sheets[0].read_text(encoding="utf-8"), (built, sheets))

ok = sum(c for _, c, _ in R)
for name, c, d in R:
    print(("  PASS  " if c else "  FAIL  ") + name + ("" if c else f"   -> {d}"))
print(f"\n{ok}/{len(R)} passed")
sys.exit(0 if ok == len(R) else 1)
