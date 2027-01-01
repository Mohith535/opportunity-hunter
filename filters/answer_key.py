"""
The ranking's answer key (1 Jan 2027). Until now a ranking change was judged by reading a few listings and
deciding it looked better. This asks Mohith once about ~50 past listings ("would you have wanted to see this?",
the Rate tab of the Telegram app) and marks any ranking against his answers.

    py -m filters.answer_key --make      choose the cards and send them to the app (his answers are kept)
    py -m filters.answer_key             mark the ranking he was shown, and today's rules, against his answers
    py -m filters.answer_key --llm       ...and the model with today's prompt (about 7 of the free 100 calls a day)

His answers must never teach the ranking: a test it has seen the answers to proves nothing. That is why listings
he already tapped (filters/outcomes.py learns from those) are left out.

Limits, so a number is not read for more than it is: the cards come from what reached history, so a listing the
hunt dropped earlier is not here; and they are spread evenly over low, middle and high scores, so "4 of the top
10" describes this test, not his daily digest. Compare two rankings on it; don't quote one alone.
"""
from __future__ import annotations

import json
import random
import re
import sys
from datetime import date, timedelta

import config
from filters.policy import blend

SINCE_DAYS = 45
EMPLOYMENT_SHARE = 0.7                       # his target hunts internships and jobs
BANDS = ((7, 10), (4, 6), (0, 3))
NOT_ASKED = {"news", "learning", "research"}  # nothing to apply to
WHY = {"role": "wrong role", "place": "wrong place", "pay": "pay", "fake": "looks fake"}


def _kind(d: dict) -> str:
    from filters import focus  # noqa: PLC0415
    from resume.apply import _as_opp  # noqa: PLC0415
    return focus.kind_of(_as_opp(d))


def card(d: dict) -> dict:
    """What the app shows. Nothing the model wrote, and the score goes along only for the marking."""
    f, title = d.get("facts") or {}, d.get("title", "")
    company = f.get("company", "")
    lo, hi = f.get("pay_min") or 0, f.get("pay_max") or 0
    desc = re.sub(r"\s+", " ", d.get("description") or "")
    # Unstop's line starts with its form fields and ends them with "By <organiser> | "; the boards' lines are
    # only fields. Programs have no fields at all.
    body = re.split(r"\| By [^|]+\| ", desc, maxsplit=1)
    text = body[1] if len(body) == 2 else ("" if " | " in desc else desc)
    return {"key": d["key"], "title": title, "url": d.get("url", ""), "kind": _kind(d), "found": d.get("_day", ""),
            "company": "" if company.lower() in title.lower() else company,
            "place": f.get("location") or ", ".join((f.get("cities") or [])[:3]) or ("Online" if f.get("remote") else ""),
            "pay": f"₹{lo:,}–{hi:,}/month" if 0 < lo < hi else f"₹{hi:,}/month" if hi else "",
            "text": text[:420].strip(), "score": d["ai_score"]}


def pick(items: list[dict], tapped: set[str], n: int = 50, seed: int = 2027) -> list[dict]:
    """n cards: 70% internships and jobs, a third of each group from what the hunt scored low, middle and high."""
    from filters.target import EMPLOYMENT_KINDS  # noqa: PLC0415
    from resume.apply import _candidate, eligibility_of  # noqa: PLC0415
    cand, rnd, seen = _candidate(), random.Random(seed), set()
    pool = sorted(items, key=lambda d: d["key"])
    rnd.shuffle(pool)
    groups: dict = {}
    for d in pool:
        same = (re.sub(r"\W+", " ", d.get("title", "").lower()).strip(), ((d.get("facts") or {}).get("company") or "").lower())
        if d.get("ai_score", -1) < 0 or d["key"] in tapped or same in seen:
            continue
        kind = _kind(d)
        if kind in NOT_ASKED or eligibility_of(d, None, cand).level == "NO":
            continue                          # the hunt hides what he can't apply to before it ranks anything
        seen.add(same)
        band = next(i for i, (lo, hi) in enumerate(BANDS) if lo <= d["ai_score"] <= hi)
        groups.setdefault((kind in EMPLOYMENT_KINDS, band), []).append(d)
    jobs = round(n * EMPLOYMENT_SHARE)
    out = []
    for is_job, quota in ((True, jobs), (False, n - jobs)):
        for band in range(3):
            out += groups.get((is_job, band), [])[:quota // 3 + (band < quota % 3)]
        # A band that ran short is filled from the same group's others, so the 70/30 split holds.
        rest = [d for b in range(3) for d in groups.get((is_job, b), []) if d not in out]
        out += rest[:quota - sum((_kind(d) in EMPLOYMENT_KINDS) == is_job for d in out)]
    out += [d for g in groups.values() for d in g if d not in out][:n - len(out)]
    rnd.shuffle(out)
    return [card(d) for d in out]


# ─── marking ────────────────────────────────────────────────────────────────────────────────────
# A ranking is a list of (score, wanted). "Not sure" is not in it.
def order_right(marks: list[tuple]) -> float | None:
    """Take one he wanted and one he didn't: how often is the wanted one higher? 1 = always, 0.5 = a coin toss."""
    good, bad = [s for s, w in marks if w], [s for s, w in marks if not w]
    if not good or not bad:
        return None
    return sum((g > b) + 0.5 * (g == b) for g in good for b in bad) / (len(good) * len(bad))


def in_top(marks: list[tuple], k: int = 10) -> float:
    """How many of the top k he wanted. Scores are whole numbers, so a tie across the cut is shared out."""
    got, left = 0.0, k
    for s in sorted({s for s, _ in marks}, reverse=True):
        level = [w for x, w in marks if x == s]
        take = min(left, len(level))
        got, left = got + take * sum(level) / len(level), left - take
    return got


def spread(marks: list[tuple], rounds: int = 1000) -> tuple[float, float]:
    """The range order_right could plausibly have had with 50 other listings (90%, bootstrap)."""
    rnd = random.Random(0)
    xs = sorted(x for x in (order_right(rnd.choices(marks, k=len(marks))) for _ in range(rounds)) if x is not None)
    return xs[int(len(xs) * .05)], xs[int(len(xs) * .95) - 1]


def report(items: list[dict], ratings: dict, rankings: dict[str, dict]) -> str:
    by = {d["key"]: d for d in items}
    said = {k: r for k, r in ratings.items() if k in by}
    if not said:
        return "No answers yet. Open OPH in Telegram → the Rate tab, and tap through the cards."
    yes, no = ({k for k, r in said.items() if r["v"] == v} for v in ("yes", "no"))
    out = [f"{len(said)} answers: {len(yes)} wanted, {len(no)} not wanted, {len(said) - len(yes) - len(no)} not sure."]
    if len(ratings) > len(said):
        out.append(f"({len(ratings) - len(said)} answer(s) are for listings not in this laptop's history: left out.)")
    for name, score in rankings.items():
        marks = [(score[k], k in yes) for k in yes | no if k in score]
        right = order_right(marks)
        if right is None:
            out.append(f"  {name}: can't be marked until there are both wanted and not-wanted answers.")
            continue
        lo, hi = spread(marks)
        out.append(f"  {name:<34} order right {right:.0%} (50% = a coin toss; could be {lo:.0%}–{hi:.0%})"
                   f" · of its top 10, wanted {in_top(marks):.1f}")
    shown = next(iter(rankings.values()), {})
    line = lambda k: f"    {shown.get(k, '?')}/10  {by[k]['title'][:70]}"  # noqa: E731
    out.append("\n  Wanted, but buried (the first ranking gave 3 or less):")
    out += [line(k) for k in sorted(yes, key=lambda k: shown.get(k, 99)) if shown.get(k, 99) <= 3] or ["    none"]
    out.append("\n  Not wanted, but shouldn't have been high (7 or more):")
    out += [line(k) + (f"  — {WHY[said[k]['why']]}" if said[k].get("why") else "")
            for k in sorted(no, key=lambda k: -shown.get(k, 0)) if shown.get(k, 0) >= 7] or ["    none"]
    return "\n".join(out)


# ─── the bot ────────────────────────────────────────────────────────────────────────────────────
def _bot_call(method: str, body: dict | None = None, path: str = "/rate") -> dict:
    import requests  # noqa: PLC0415
    from filters.target import _bot  # noqa: PLC0415
    url, tok = _bot()
    if not url:
        sys.exit("The bot isn't configured: OH_WORKER_URL and OH_WORKER_TOKEN are missing from .env.")
    r = requests.request(method, url + path, json=body, timeout=30,
                         headers={"Authorization": f"Bearer {tok}", "User-Agent": config.USER_AGENT})
    if not r.ok:
        sys.exit(f"The bot answered {r.status_code}.")
    return r.json()


def _history(since: str = "") -> list[dict]:
    """Every listing once, as it was when last shown, with the day it was found in _day."""
    runs = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))["runs"]
    return list({d["key"]: {**d, "_day": r["date"]} for r in runs if r["date"] >= since
                 for d in r["items"] if d.get("key")}.values())


def _rules(d: dict) -> int:
    from filters.target import EMPLOYMENT_KINDS  # noqa: PLC0415
    from resume.apply import eligibility_of, rescore  # noqa: PLC0415
    from resume.eligibility import capped  # noqa: PLC0415
    return capped(rescore(d, today=date.fromisoformat(d["_day"])), eligibility_of(d), _kind(d) in EMPLOYMENT_KINDS)


def _model(items: list[dict]) -> dict:
    from filters import llm_scorer  # noqa: PLC0415
    from resume.apply import _as_opp  # noqa: PLC0415
    from user_profile import load_profile  # noqa: PLC0415
    opps = {d["key"]: _as_opp(d) for d in items}
    todo = list(opps.values())
    for i in range(0, len(todo), config.LLM_MAX_ITEMS):   # the scorer reads at most this many per call
        llm_scorer.score_items(todo[i:i + config.LLM_MAX_ITEMS], load_profile())
    return {k: o.ai_score for k, o in opps.items() if o.ai_score >= 0}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--make" in sys.argv:
        since = (date.today() - timedelta(days=SINCE_DAYS)).isoformat()
        cards = pick(_history(since), set(_bot_call("GET", path="/tracker")))
        _bot_call("PUT", {"items": cards})
        print(f"{len(cards)} cards sent to the app's Rate tab.")
    else:
        ratings = _bot_call("GET")["ratings"]
        rated = [d for d in _history() if d["key"] in ratings]
        rankings = {"The ranking he was shown": {d["key"]: d["ai_score"] if d.get("ai_score", -1) >= 0 else d["score"] for d in rated},
                    "Today's rules, without the model": {d["key"]: _rules(d) for d in rated}}
        if "--llm" in sys.argv:
            ai, rules = _model(rated), rankings["Today's rules, without the model"]
            rankings["The model, asked again today"] = ai
            rankings["Model + rules: what he is shown"] = {k: blend(v, rules[k]) for k, v in ai.items()}
        print(report(rated, ratings, rankings))
