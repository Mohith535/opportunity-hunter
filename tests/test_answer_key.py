"""Tests for the ranking's answer key (filters/answer_key.py): which past listings he is asked about, and how
a ranking is marked against his answers.

Run:  python tests/test_answer_key.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from filters import answer_key as K, outcomes, target
outcomes.reset_cache({"likes": {}, "avoids": {}, "signals": 0})     # never his live taps
target._CACHE = {}

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

def it(n, ai, tag="internship", day="2026-12-20", title=None, **k):
    return {"key": f"{n:012x}", "title": title or f"Engineer {n} Internship", "url": f"https://x/{n}", "source": "unstop",
            "description": f"{tag} | online | Pay: Rs 10,000/month | Location: Pune | Team size: 1-1 | By Co {n} | Build things {n}.",
            "tags": [tag], "ai_score": ai, "score": 8, "facts": {"company": f"Co {n}", "pay_min": 10000, "pay_max": 10000, "cities": ["Pune"]},
            "_day": day, **k}

# ── which listings are asked about
pool = [it(i, i % 11) for i in range(300)] + [it(1000 + i, i % 11, "hackathon", title=f"Hack {i}") for i in range(120)]
got = K.pick(pool, tapped=set(), n=50)
bands = [sum(lo <= c["score"] <= hi for c in got) for lo, hi in K.BANDS]
check("1a. 50 cards, 35 of them internships or jobs", len(got) == 50 and sum(c["kind"] == "internship" for c in got) == 35)
check("1b. as many the hunt ranked low as high: rating only its top picks can't show what it buries",
      max(bands) - min(bands) <= 2, bands)
check("1c. the cards are shuffled, so their order doesn't give the score away",
      [c["score"] for c in got] != sorted((c["score"] for c in got), reverse=True) and len({c["score"] for c in got[:10]}) > 3)
check("1d. the same history gives the same cards (an answer key that moved could not be compared)",
      [c["key"] for c in got] == [c["key"] for c in K.pick(pool, set(), n=50)])
few = K.pick([it(i, 9) for i in range(60)] + [it(100 + i, 1) for i in range(4)], set(), n=50)
check("1e. a band that runs short is filled from the others", len(few) == 50 and sum(c["score"] == 1 for c in few) == 4)
mixed = [it(1, 5), it(2, -1), it(3, 5), it(4, 5, title="Engineer 1 Internship", facts={"company": "Co 1"}), it(5, 5, "news", title="Some news"),
         it(6, 5, title="PhD Research Intern")]
keys = {c["key"] for c in K.pick(mixed, {f"{3:012x}"}, n=50)}
check("1f. left out: unread by the model, already tapped, a second copy, news, and what he can't apply to",
      keys in ({f"{1:012x}"}, {f"{4:012x}"}), keys)

# ── what a card shows
c = K.card(it(7, 3))
check("2a. a card says who, where and how much, and its text starts at the posting, not at Unstop's form fields",
      (c["company"], c["place"], c["pay"]) == ("Co 7", "Pune", "₹10,000/month") and c["text"] == "Build things 7.", c)
c = K.card(it(8, 3, title="ML Intern — Waymo", description="internship | Waymo | Irvine, CA", facts={"company": "Waymo", "location": "Irvine, CA"}))
check("2b. a company already in the title is not repeated, unstated pay stays blank, a listing with no text says so with none",
      (c["company"], c["place"], c["pay"], c["text"]) == ("", "Irvine, CA", "", ""), c)
check("2c. nothing the model wrote is shown (its summary would sway him)",
      "elite" not in str(K.card(it(9, 9, ai_summary="an elite role"))))

# ── marking a ranking
T, F = True, False
check("3a. every wanted one above every unwanted one = 100%; the reverse = 0%; all tied = 50%, a coin toss",
      K.order_right([(9, T), (8, T), (2, F)]) == 1 and K.order_right([(1, T), (8, F)]) == 0 and K.order_right([(5, T), (5, F), (5, F)]) == .5)
check("3b. only one kind of answer: nothing to compare, and it says so instead of dividing by zero",
      K.order_right([(9, T), (3, T)]) is None and K.order_right([]) is None)
check("3c. top 2, with a tie across the cut shared fairly", K.in_top([(9, T), (7, T), (7, F), (1, T)], 2) == 1.5, K.in_top([(9, T), (7, T), (7, F), (1, T)], 2))
import random
rnd = random.Random(1)
lo, hi = K.spread([(rnd.randint(4, 10), T) for _ in range(20)] + [(rnd.randint(0, 7), F) for _ in range(30)])
check("3d. fifty answers leave a real margin, and it is stated", 0.5 < lo < hi <= 1 and hi - lo > .08, (lo, hi))

# ── a past listing is judged as of the day it was found: its deadline has passed by now
import resume.apply as A
old = it(1, 5, "workshop", title="YODHA 2.0", description="A day of building.", facts={}, deadline="2026-12-22")   # plain, so no cap
check("4a. a deadline two days away then still counts as urgent when it is scored again later",
      A.rescore(old, today=date(2026, 12, 20)) > A.rescore(old, today=date(2027, 3, 1)),
      (A.rescore(old, today=date(2026, 12, 20)), A.rescore(old, today=date(2027, 3, 1))))

# ── the report
items = [it(1, 9), it(2, 8), it(3, 1), it(4, 2), it(5, 5)]
ans = {f"{1:012x}": {"v": "yes"}, f"{2:012x}": {"v": "no", "why": "role"}, f"{3:012x}": {"v": "yes"}, f"{4:012x}": {"v": "no", "why": "place"},
       f"{5:012x}": {"v": "unsure"}, "f" * 12: {"v": "yes"}}
text = K.report(items, ans, {"as shown": {i["key"]: i["ai_score"] for i in items}})
check("5a. it counts the answers it can place, and leaves 'not sure' out of the marking",
      "2 wanted, 2 not wanted, 1 not sure" in text and "1 answer" in text, text)
check("5b. it names what was wanted but ranked low, and what was not wanted but ranked high, with why",
      "Engineer 3" in text.split("buried")[1].split("shouldn't")[0] and "Engineer 2" in text.split("shouldn't")[1] and "role" in text.split("shouldn't")[1], text)
check("5c. no answers yet: it says what to do", "Rate" in K.report(items, {}, {}))

width = 72
print("=" * width)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"\n          -> {detail}" if not ok and detail != "" else ""))
print("=" * width)
print(f"{sum(ok for _, ok, _ in R)}/{len(R)} passed")
sys.exit(0 if all(ok for _, ok, _ in R) else 1)
