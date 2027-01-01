"""Tests for resume/match.py and the tailoring it drives (4 Oct 2026).

Before this, every pack was 90–98% the same lines as every other pack: the only job-specific text came
from a free model that was returning nothing, and the summary and headline were his Claude Ambassador
ones on every job, a game studio's included. These pin the replacement: asks read from the posting,
answered with sentences already in his profile, no model needed.

Run:  python tests/test_match.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from resume import generate as GEN
from resume import match as M
from resume.apply import tailoring_status

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

EA = """General Information
Studio/Department
EA Mobile - Slingshot Games (India)
Description & Requirements
Our teams are player-focused and motivated to deliver quality.
Responsibilities
You will participate in building new game features.
You will improve code for performance, focusing on reducing load times and improving frame rates.
You will write good documentation and follow coding standards.
Qualifications
Have a solid foundation of data structures and algorithms
Solid programming skills
Be able to use modern Agentic AI coding harnesses
Bonus:
Experience making and playing games
Demonstrated proficiency in C++/C#/ Java or PHP
Demonstrated proficiency in 3D Mathematics used in games.
Demonstrated understanding of RESTful API
What this opportunity provides:
Exposure to all aspects of game development
About Electronic Arts
We make games."""

PROFILE = {
    "basics": {"name": "K MOHITH KANNAN"},
    "education": [{"institution": "SRM Institute of Science and Technology", "studyType": "B.Tech",
                   "startDate": "2025", "endDate": "2029"}],
    "projects": [
        {"x_resume_name": "OPHunter", "x_source": "resume-2026-09", "x_tagline": "a daily agent", "x_when": "2026",
         "highlights": ["Scans 12 sources every morning on GitHub Actions.",
                        "A 10 s timeout was not stopping two downloads. I put each download under its own "
                        "wall-clock deadline: **218 s → 69 s**.",
                        "The bot and my laptop share one setting through a token-protected GET/PUT REST API."]},
        {"x_resume_name": "nova-cortex", "x_source": "resume-2026-09", "x_tagline": "an agent memory", "x_when": "2026",
         "highlights": ["I benchmarked my own thesis and it was refuted — the LLM out-governed my rules. "
                        "Roughly 92% of the model's accuracy at a quarter of its calls."]},
        {"x_resume_name": "Flappy Bird clone", "x_confirmed": "2026-10-04",
         "highlights": ["A Flappy Bird clone in Python with pygame: game loop, sprite animation, sound."]},
        {"x_resume_name": "LeetCode solutions", "x_confirmed": "2026-10-04",
         "highlights": ["34 LeetCode problems solved in C, #1 to #35."]},
        {"x_resume_name": "Unconfirmed", "highlights": ["A pygame game nobody confirmed."]},
    ],
    "x_resume": {
        "headline": "AMBASSADOR HEADLINE | MCP servers and clients",
        "summary_core": "AMBASSADOR SUMMARY: builds with Claude every day.",
        "headline_variants": {"default": "DEFAULT HEADLINE | Python · Java · C"},
        "summary_variants": {"default": "DEFAULT SUMMARY: builds software that keeps running."},
        "closing": "AMBASSADOR CLOSING.", "closing_variants": {"default": "Advent of Code 2025."},
        "agentic_line": "258 commits co-authored with Claude Code across six of my own repositories since June 2026 (x 1).",
        "links": ["a@b.c", "github.com/x"],
        "community": ["**Writing and explaining:** public repositories written with real READMEs."],
        "skill_groups": {"Languages": ["Python (advanced)", "Java", "C", "C++"]},
    },
}

# ── reading the posting ──────────────────────────────────────────────────────────────────────
req = M.requirement_lines(EA)
lines = [l for _, l in req]
check("1. studio blurb after 'Description & Requirements' is not an ask",
      not any("player-focused" in l for l in lines), lines[:3])
check("2. 'What this opportunity provides' and 'About' are not asks",
      not any("Exposure to all aspects" in l or "We make games" in l for l in lines))
check("3. qualifications, bonus and duties are all read",
      {p for p, _ in req} == {0, 1, 2} and "Experience making and playing games" in lines)
check("4. prose postings (no headings) still yield asks — but not the blurb",
      [l for _, l in M.requirement_lines("We build tools for agents. You will improve latency. "
                                         "Experience with MCP is a plus.")]
      == ["You will improve latency.", "Experience with MCP is a plus."])

# ── answering it ─────────────────────────────────────────────────────────────────────────────
m = M.match(EA, PROFILE)
rows = {l: (ev, proj) for _, l, ev, proj in m["rows"]}
check("5. games bonus ← the Flappy Bird he confirmed", rows["Experience making and playing games"][1] == "Flappy Bird clone")
check("6. performance ← the measured 218 s → 69 s", "218 s → 69 s" in rows[
    "You will improve code for performance, focusing on reducing load times and improving frame rates."][0])
check("7. agentic coding ← the commit count, without the per-repo parenthesis",
      rows["Be able to use modern Agentic AI coding harnesses"][0].startswith("258 commits")
      and "(x 1)" not in rows["Be able to use modern Agentic AI coding harnesses"][0])
check("8. 3D mathematics is a GAP, never a claim", rows["Demonstrated proficiency in 3D Mathematics used in games."] == ("", ""))
check("9. Java is 'covered by skills', not turned into a bullet",
      "skills: Java" in rows["Demonstrated proficiency in C++/C#/ Java or PHP"][0])
check("10. an unconfirmed project is never evidence", "nobody confirmed" not in str(m["rows"]))
check("11. the resume gets at most 4 bullets, each quoting the posting", 2 <= len(m["bullets"]) <= 4
      and all(b.startswith("**“") for b in m["bullets"]), m["bullets"])
check("12. the concrete asks win the 4 slots (games, performance, DSA, agentic)",
      all(any(k in b for b in m["bullets"]) for k in ("Flappy", "218 s", "LeetCode", "Claude Code")), m["bullets"])

# ── the resume it drives ─────────────────────────────────────────────────────────────────────
GEN.complete = lambda *a, **k: "LINE: Delivered production-grade game features."    # must never be asked
md, rep = GEN.generate_resume_ex(PROFILE, EA, "Software Engineer Intern", "Electronic Arts")
base, _ = GEN.generate_resume_ex(PROFILE, None)
check("13. a game studio gets the DEFAULT summary and headline, not the Ambassador ones",
      "DEFAULT SUMMARY" in md and "DEFAULT HEADLINE" in md and "AMBASSADOR" not in md)
check("14. his base resume (no job) is still his Ambassador one", "AMBASSADOR SUMMARY" in base)
check("15. AI coding tools asked for → the agentic line joins the summary", "I build with Claude Code every day" in md)
check("16. with 2+ matches the model is not asked at all", rep["tailor_line"] == "" and "Delivered" not in md)
check("17. an AI-titled role gets the AI family", GEN._family("We build agents.", "AI Engineer Intern") == "ai")
check("18. one 'AI' in a game posting is a tool, not the job", GEN._family(EA, "Software Engineer Intern") == "default")
ch, tot = M.changed_lines(md, base)
check("19. changed-vs-base is measured", 0 < ch <= tot, (ch, tot))
check("20. the role section sits right under the summary",
      md.index("## What I would bring") < md.index("## Projects") and md.index("## Summary") < md.index("## What I would bring"))

# ── honest status ────────────────────────────────────────────────────────────────────────────
check("21. status: evidence-matched", tailoring_status({"role_section": ["x"]}, "jd") == "evidence")
check("22. status: model only", tailoring_status({"tailor_line": "x"}, "jd") == "model")
check("23. status: FAILED says so", tailoring_status({}, "jd") == "failed")
check("24. status: no job", tailoring_status({}, "") == "none")

# ── 21 Oct: a backend posting, from the live Accesco Living pack ───────────────────────────────
import copy
BACKEND = """Requirements
Familiarity with REST API development, databases, and backend architecture is useful.
Strong interest in backend web development and willingness to learn through practical work.
Build, integrate, and test REST APIs using Node.js and Express.js."""
P2 = copy.deepcopy(PROFILE)
P2["basics"]["phone"] = "+91 90000 00000"
P2["projects"] += [
    {"x_resume_name": "TaskFlow", "x_source": "resume-2026-09", "x_tagline": "an execution engine", "x_when": "2026",
     "highlights": ["Its web dashboard runs on a JSON REST API I wrote on Python's standard-library http.server."]},
    {"x_resume_name": "LoopLab", "x_source": "resume-2026-09", "x_tagline": "a video looper", "x_when": "2026",
     "highlights": ["Lands within about 12 ms. 108 commits, 214 tests, live and in use."]}]
P2["x_resume"]["headline_variants"]["backend"] = "BACKEND HEADLINE | REST APIs"
P2["x_resume"]["summary_variants"]["backend"] = "BACKEND SUMMARY: builds the server side."
mb = M.match(BACKEND, P2)
rb = {l: (ev, proj) for _, l, ev, proj in mb["rows"]}
node = rb.get("Build, integrate, and test REST APIs using Node.js and Express.js.", ("", ""))
check("25. the second REST ask gets a second project's REST API — not LoopLab's test count",
      node[1] == "TaskFlow" and "REST API" in node[0], node)
check("26. 'strong interest in…' asks for a feeling: no row, no bullet",
      not any("Strong interest" in l for l in rb) and not any("Strong interest" in b for b in mb["bullets"]))
md2, rep2 = GEN.generate_resume_ex(P2, BACKEND, "Backend Web Development Internship", "Accesco Living")
quoted = [ev for _, _, ev, p in rep2["match_rows"] if p and ev and any(ev in b for b in rep2["role_section"])]
check("27. a sentence quoted under 'What I would bring' is not printed again under Projects (3 of 4 were)",
      quoted and all(md2.count(e) == 1 for e in quoted), [(e[:40], md2.count(e)) for e in quoted])
check("28. the phone is in the header (it lived in basics and was never printed)",
      "+91 90000 00000" in md2.split("## Summary")[0])
check("29. a backend job gets the backend headline and summary",
      rep2["family"] == "backend" and "BACKEND HEADLINE" in md2 and "BACKEND SUMMARY" in md2)
P3 = copy.deepcopy(P2)
del P3["x_resume"]["summary_variants"]["backend"]
md3, _ = GEN.generate_resume_ex(P3, BACKEND, "Backend Web Development Internship", "Accesco Living")
check("30. a family without its own variant falls back to default, never the Ambassador summary",
      "DEFAULT SUMMARY" in md3 and "AMBASSADOR SUMMARY" not in md3)
check("31. full-stack titles get the full-stack family — 'Backend Focus' included (he applied to two in Oct)",
      GEN._family("", "Full Stack Developer Internship - Backend Focus") == "fullstack"
      and GEN._family("", "Backend Web Development Internship") == "backend"
      and GEN._family("", "Software Engineer Intern") == "default")

from resume.match import capabilities_in
check("32. 'machine learning concepts and algorithms' is an ML ask — it was answered with his LeetCode count "
      "(Vortizo AI, 3 Nov)", capabilities_in("Understanding of machine learning concepts and algorithms.") == ["ml"],
      capabilities_in("Understanding of machine learning concepts and algorithms."))
check("33. ...while data structures and algorithms stays DSA, beside ML when both are asked",
      capabilities_in("Strong data structures and algorithms") == ["dsa"]
      and set(capabilities_in("Data structures, algorithms and machine learning")) == {"dsa", "ml"})

P3 = copy.deepcopy(PROFILE)
for p, url, private in zip(P3["projects"][:2], ("https://github.com/x/oph", "https://github.com/x/nova-cortex"),
                           (False, True)):
    p.update(x_techline="Python", url=url, private=private)
links_md = GEN.generate_resume_ex(P3, None)[0]
P4 = copy.deepcopy(P3); P4["projects"][0]["private"] = None             # added by hand: visibility unknown
unknown_md = GEN.generate_resume_ex(P4, None)[0]
check("34. a private repo is never linked — a recruiter gets a 404 (nova-cortex, in 15 packs until 5 Nov) — "
      "but the project still shows, and a public repo keeps its link",
      "github.com/x/nova-cortex" not in links_md and "**nova-cortex**" in links_md and "github.com/x/oph" in links_md)
check("35. a repo whose visibility the profile doesn't know is not linked either (linkedin-agent: None, private)",
      "github.com/x/oph" not in unknown_md and "**OPHunter**" in unknown_md and "*Python*" in unknown_md)

# ── 1 Jan 2027, read before sending: Karya's and SambaNova's packs ──
_edu = {**PROFILE, "education": [{"studyType": "B.Tech — Computer Science Engineering (AI & ML)", "startDate": "2025", "endDate": "2029"}]}
_jd = ("What You Bring\n**Must-Have:**\n- Currently pursuing or recently completed a Bachelor's or Master's in Computer Science, Machine "
       "Learning or NLP.\n- Pursuing an M.S. in Computer Science or Machine Learning\n- Familiarity with model serving frameworks such as vLLM or SGLang\n"
       "**Strong differentiators:**\n- Exposure to machine learning evaluation\nMindset:\n- Comfortable with ambiguity and messy models\n"
       "Karya is an equal opportunity employer; considered without regard to race, gender or model.\n")
_rows = {r[1][:20]: r for r in M.match(_jd, _edu)["rows"]}
_deg = _rows["Currently pursuing o"]
check("36. a degree ask is answered by his degree, not a project", "B.Tech" in _deg[2] and _deg[3] == "", str(_deg))
check("36b. ...and never becomes a resume bullet", not any("pursuing" in b.lower() for b in M.match(_jd, _edu)["bullets"]))
check("36c. a master's-only ask stays a gap", _rows["Pursuing an M.S. in "][2] == "", str(_rows["Pursuing an M.S. in "]))
check("37. 'model serving frameworks such as vLLM' is not answered by a benchmark", _rows["Familiarity with mod"][3] == "")
check("38. headings, mindset lines and the equal-opportunity paragraph are not asks",
      len(_rows) == 4, str(list(_rows)))

print("=" * 72)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 72)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
