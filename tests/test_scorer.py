"""Tests for the rule scorer (filters/scorer.py) — specifically the domain-fit and
naming-asymmetry fixes.

Why these exist: Mohith reported "I used to get good hackathons, now I get internships."
Measured on live Unstop data the cause was structural, not random — the word "Internship" is
itself one of config.INTERESTS and appears in nearly every internship's title, so an internship
banked +5 before anything relevant was judged, while "NASA Space Apps Challenge" banked 0. A
Video Editor internship outranked it. These tests hold that fix in place.

Run:  python tests/test_scorer.py
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from filters.scorer import score_item
from models import Opportunity

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

SOON = date.today() + timedelta(days=12)

def opp(title, desc="", source="unstop", tags=None, deadline=SOON):
    return Opportunity(title=title, url="https://x/" + title[:8], source=source,
                       description=desc, deadline=deadline, tags=list(tags or []))

# The two real listings that exposed the bug, with their real Unstop descriptions.
NASA = opp("NASA Space Apps Challenge 2026",
           "hackathon | hybrid | Eligibility: students | Team size: 1-6 | By Chandigarh University",
           tags=["hackathon"])
VIDEO = opp("Video Editor Internship",
            "internship | online | Eligibility: students, fresher; courses: artsOthers, ba, bba, bcom "
            "| By Dezainahub | stipend",
            tags=["internship"])

# 1 - THE REGRESSION TEST. A famous hackathon must outrank a video-editing internship.
check("1. hackathon outranks an off-domain internship",
      score_item(NASA) > score_item(VIDEO),
      f"NASA={score_item(NASA)} video={score_item(VIDEO)}")

# 2 - a brand-named hackathon is not punished for omitting the word "hackathon"
anon = opp("YODHA 2.0", "hackathon | online | Team size: 1-4", tags=["hackathon"])
check("2. brand-named hackathon still scores", score_item(anon) >= 5, str(score_item(anon)))

# 3 - the technical internship he DOES want still scores high
tech = opp("Artificial Intelligence Internship",
           "internship | online | Eligibility: students | stipend", tags=["internship"])
check("3. AI internship scores high", score_item(tech) >= 9, str(score_item(tech)))

# 4 - ...and clearly outranks the non-technical one
check("4. technical internship beats non-technical",
      score_item(tech) > score_item(VIDEO), f"{score_item(tech)} vs {score_item(VIDEO)}")

# 5 - the off-domain penalty is judged on the TITLE, so a technical role at a
#     marketing company is not punished for its employer's description
at_agency = opp("Python Developer Internship",
                "internship | online | By a digital marketing agency | social media clients",
                tags=["internship"])
check("5. off-domain words in the body do not sink a technical title",
      score_item(at_agency) >= 9, str(score_item(at_agency)))

# 6 - conversely a marketing title is penalised even when the body sounds technical
mktg = opp("Digital Marketing Internship",
           "internship | online | Eligibility: btech, engineering students | analytics tools",
           tags=["internship"])
check("6. marketing title is penalised despite a technical-sounding body",
      score_item(mktg) <= 5, str(score_item(mktg)))

# 7 - "Video Editor" must actually match the off-domain pattern. The first version used the
#     bare prefix "video edit" inside a group closed by \b, which can never match "Editor";
#     that single bug let this listing score 10.
check("7. 'Video Editor' matches off-domain (the \\b prefix bug)",
      score_item(VIDEO) <= 5, str(score_item(VIDEO)))
for role in ("Content Writing Internship", "Graphic Designer Internship",
             "Telecaller Internship", "Social Media Internship"):
    r = opp(role, "internship | online | Eligibility: students", tags=["internship"])
    check(f"7.{role.split()[0].lower()} penalised", score_item(r) <= 5, f"{role}={score_item(r)}")

# 8 - a CTF is in-domain (security is his field) and outranks the video editor
ctf = opp("SecLeaf Q4 CTF 2026", "hackathon | online | 24-hour Capture The Flag", tags=["hackathon"])
check("8. CTF scores as technical", score_item(ctf) >= 8 and score_item(ctf) > score_item(VIDEO),
      str(score_item(ctf)))

# 9 - scores stay inside 0-10 even with the penalty applied
floor = opp("Insurance Sales Internship", "internship", tags=["internship"], deadline=None)
check("9. score never goes negative", 0 <= score_item(floor) <= 10, str(score_item(floor)))

# 10 - genuinely irrelevant content still scores 0
check("10. irrelevant content scores 0",
      score_item(Opportunity("Random local news", "u", "news", "nothing relevant here")) == 0)

# 11 - an urgent deadline still lifts an otherwise equal item (the original rule survives)
urgent = opp("Q Hackathon", "hackathon | online", tags=["hackathon"],
             deadline=date.today() + timedelta(days=3))
later = opp("Q Hackathon", "hackathon | online", tags=["hackathon"],
            deadline=date.today() + timedelta(days=200))
check("11. nearer deadline still ranks higher", score_item(urgent) > score_item(later),
      f"{score_item(urgent)} vs {score_item(later)}")

# 12 - three titles found at 10/10 in `resume.apply --list` on 2026-09-27, none of them a CSE role
for t in ("SEO Internship", "Caller Internship", "Public Relations Internship"):
    o = opp(t, "internship | online | Eligibility: students | stipend", tags=["internship"])
    check(f"12. '{t}' no longer reaches the top", score_item(o) <= 6, f"{t}={score_item(o)}")
check("12b. ...while a technical title is untouched",
      score_item(opp("Backend Developer Internship", "internship | online | Eligibility: students | stipend",
                     tags=["internship"])) >= 9)

# 13 - six of the 45 packs sent 20 Oct – 3 Nov (3 a day) went to roles outside his field
for t in ("Strategic Partner Management Internship", "Account Management Operations Internship",
          "Outreach Internship", "Founder’s Office Internship – Growth Management & Perception Building",
          "Product and Brand Designer Internship", "Corporate Partnership Internship"):
    o = opp(t, "internship | online | Eligibility: students | stipend", tags=["internship"])
    check(f"13. '{t[:40]}' no longer takes a pack slot", score_item(o) <= 6, f"{t}={score_item(o)}")
from filters.scorer import _DOMAIN_RE
check("13c. 'data scien' / 'data analy' / 'web dev' / 'app dev' were prefixes behind a closing \\b — "
      "they never matched Data Scientist, Data Analyst, Web Development, App Development",
      all(_DOMAIN_RE.search(t) for t in ("Data Scientist Intern", "Data Analyst Internship",
                                          "Web Development Internship", "App Development Internship")))
for t in ("Data Scientist Intern — Ensemble Health Partners", "Amazon Selling Partner API Integration Challenge"):
    o = opp(t, "internship | online | Eligibility: students | stipend", tags=["internship"])
    check(f"13d. '{t[:40]}' is a tech role whatever its company or API is called", score_item(o) >= 9,
          f"{t}={score_item(o)}")
for t in ("Developer Advocate Internship: AI Observability", "Full Stack Developer Internship",
          "AI Product & Technology Operations Internship", "Software Testing / QA Internship"):
    o = opp(t, "internship | online | Eligibility: students | stipend", tags=["internship"])
    check(f"13b. '{t[:40]}' keeps its place", score_item(o) >= 9, f"{t}={score_item(o)}")

# 14 - 1 Jan 2027, his 50 answers + 3 weeks of history: 222 of the model's 374 Unstop job reads went to jobs whose
# title names no technical role. Rule scores then: HR 10, Campus Relations 10, Content Creator 9, Medical Rep 9.
for t in ("Human Resource Internship", "Lead Generation Internship", "Content Creator Internship",
          "Campus Relations Internship", "Medical Representative Internship", "Community Manager Internship",
          "Talent Management Internship", "Industrial Training Internship"):
    o = opp(t, "internship | online | Eligibility: btech students | stipend | software company", tags=["internship"])
    check(f"14. '{t}' names no technical role: 3 at most", score_item(o) <= 3, f"{t}={score_item(o)}")
# ...the same rule must not sink a role he could do whose title lacks the obvious word
for t in ("Applied Scientist Intern — Ramp", "Student Researcher, 2027 — Google", "Technology Internship",
          "Product Management Intern — Salesforce", "Automation Internship", "CTO’s Office Internship",
          "Bioinformatics Internship", "UX Designer Internship", "QA Internship", "Artifical Inteligence Internship",
          "Customer Threat Advisor - Intern (Offensive) — CloudSEK"):
    o = opp(t, "internship | online | Eligibility: students | stipend", tags=["internship"])
    check(f"14b. '{t}' is not sunk", score_item(o) >= 6, f"{t}={score_item(o)}")
check("14d. a hand-picked program is never capped for its name",
      score_item(opp("Kleiner Perkins Fellows", "remote | stipend", source="programs", tags=["program", "internship"])) > 3)
check("14c. a hackathon has no job title to read: untouched", score_item(anon) >= 5, str(score_item(anon)))

from filters.policy import blend, effective_score
check("15. his target reaches the final score: a 6 he can take in his city beats a 6 he can't", blend(6, 10) == 7 > blend(6, 4))
check("15b. a middling job is not lifted to HIGH by keywords", blend(5, 10) == 6)
check("15c. 'not eligible' and 'pay to work' (0-2) can't be undone", [blend(a, 10) for a in (0, 1, 2)] == [0, 1, 2])
check("15d. no model: the rule score, as before", effective_score(tech) == tech.score and blend(-1, 8) == 8)

print("=" * 70)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 70)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
