"""Kaggle source: the card shows the last day he can JOIN, not the day the competition ends.

Run:  python tests/test_kaggle.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import sources
from filters import focus
from sources import kaggle as K

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

T = date(2027, 1, 1)
BASE = {"id": 1, "ref": "name-that-llm", "title": "Name That LLM", "category": "Featured", "reward": "50,000 Usd",
        "deadline": "2027-01-14T23:59:00.817Z", "newEntrantDeadline": "2027-01-06T23:59:00Z", "maxTeamSize": 5,
        "teamCount": 12557, "description": "Identify the model behind the text", "submissionsDisabled": False}
make = lambda **kw: K.to_opportunity({**BASE, **kw}, T)

o = make()
check("1. the date is the last day to join", o.deadline == date(2027, 1, 6), str(o.deadline))
check("2. the card still says when it ends", "ends 14 Jan" in o.description, o.description)
check("3. dollars stay dollars, and team size is the wording prep reads", "prize: $50,000" in o.description and "Team size: 1-5" in o.description)
check("4. no separate joining date: the end date", make(newEntrantDeadline=None).deadline == date(2027, 1, 14))
check("5. midnight UTC is the day before", make(newEntrantDeadline="2027-01-06T00:00:00Z").deadline == date(2027, 1, 5))
check("6. joining already closed: not shown, though it is still running", make(newEntrantDeadline="2026-12-30T23:59:00Z") is None)
check("7. practice sets, closed ones and ones he entered are left out",
      not any([make(category="Getting Started"), make(submissionsDisabled=True), make(userHasEntered=True)]))
check("8. swag and kudos are not called a prize", "prize" not in make(reward="Swag").description)
c = make(title="5-Day AI Evaluation Intensive Course with Google", description="January 25 – 29, 2027", reward="Kudos",
         deadline="2027-01-29T12:59:59Z", newEntrantDeadline=None, maxTeamSize=1)
check("9. a course is acted on by the day it starts", c.deadline == date(2027, 1, 25), str(c.deadline))
check("10. a competition is a contest and a course is a program", (focus.kind_of(o), focus.kind_of(c)) == ("contest", "program"),
      f"{focus.kind_of(o)} {focus.kind_of(c)}")
check("11. a broken date is skipped, not a crash", make(deadline="soon", newEntrantDeadline=None) is None)

calls = []
class Resp:
    def __init__(self, rows): self.rows = rows
    def raise_for_status(self): pass
    def json(self): return self.rows
K.requests = type("Q", (), {"get": staticmethod(lambda url, **kw: (calls.append(kw), Resp([{**BASE, "id": len(calls) * 100 + i, "deadline": "2999-01-01T00:00:00Z", "newEntrantDeadline": None} for i in range(20 if len(calls) == 1 else 3)]))[1])})
config.KAGGLE_API_TOKEN = ""
check("12. no token: nothing is asked and nothing breaks", K.fetch() == [] and not calls)
config.KAGGLE_API_TOKEN = "KGAT_test"
got = K.fetch()
check("13. reads on until a short page, token in the header only", len(got) == 23 and len(calls) == 2
      and "KGAT_test" in calls[0]["headers"]["Authorization"] and "KGAT_test" not in str(calls[0]["params"]), f"{len(got)} {len(calls)}")
check("14. it is in the daily set", "kaggle" in sources.get_sources(None))

for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print(f"{sum(ok for _, ok, _ in R)}/{len(R)} passed")
sys.exit(0 if all(ok for _, ok, _ in R) else 1)
