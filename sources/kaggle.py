"""
Kaggle competitions (1 Jan 2027), from Kaggle's own API. Needs a free token: kaggle.com/settings/api.

The list's `deadline` is the day a competition ENDS. Joining often closes a week earlier (`newEntrantDeadline`):
on 1 Jan, "Name That LLM" ended on 14 Jan and stopped taking new people on 6 Jan. The card shows the day he can
still join. Left out: the "Getting Started" practice sets, which never close, and anything he has already entered.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import requests

import config
from models import Opportunity
from util import log

LIST = "https://www.kaggle.com/api/v1/competitions/list"
PAGES = 3          # 20 a page; 23 in all on 1 Jan, 11 of them practice sets
_COURSE = re.compile(r"\b(course|intensive|bootcamp)\b", re.I)
_MONTH_DAY = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b")


def _day(ts: str | None) -> date | None:
    """The last full day before a UTC time. 23:59 UTC is 05:29 the next morning in India: say the evening before."""
    try:
        return (datetime.fromisoformat((ts or "")[:19]) - timedelta(minutes=1)).date()
    except ValueError:
        return None


def to_opportunity(c: dict, today: date) -> Opportunity | None:
    title, about = (c.get("title") or "").strip(), (c.get("description") or "").strip()
    if not title or c.get("category") == "Getting Started" or c.get("submissionsDisabled") or c.get("userHasEntered"):
        return None
    ends, join = _day(c.get("deadline")), _day(c.get("newEntrantDeadline"))
    course = bool(_COURSE.search(title))
    if course and ends and (m := _MONTH_DAY.search(about)):      # "January 25 – 29, 2027": useless once it has begun
        join = datetime.strptime(f"{m[1]} {m[2]} {ends.year}", "%B %d %Y").date()
    act_by = join or ends
    if not act_by or act_by < today:
        return None
    prize = re.match(r"([\d,]+) usd$", (c.get("reward") or "").strip(), re.I)
    most, teams = c.get("maxTeamSize"), c.get("teamCount")
    parts = ["program" if course else "competition", f"Kaggle {c.get('category') or ''}".strip(), "online",
             f"prize: ${prize[1]}" if prize else "", f"Team size: 1-{most}" if most and most > 1 else "",
             f"{teams:,} teams so far" if teams else "", about[:300],
             f"ends {ends.day} {ends:%b}" if join and ends and join != ends else ""]
    return Opportunity(title=title, url=c.get("url") or f"https://www.kaggle.com/competitions/{c.get('ref')}", source="kaggle",
                       description=" | ".join(p for p in parts if p), deadline=act_by, native_id=f"kaggle:{c.get('id')}",
                       tags=["live course" if course else "competition"], raw={"platform": "Kaggle", "remote": True})


def fetch() -> list[Opportunity]:
    if not config.KAGGLE_API_TOKEN:
        log("[kaggle] no KAGGLE_API_TOKEN — skipped (free: kaggle.com/settings/api)", level="WARN")
        return []
    out, today = {}, date.today()
    for page in range(1, PAGES + 1):
        r = requests.get(LIST, params={"group": "general", "sortBy": "latestDeadline", "page": page},
                         headers={"User-Agent": config.USER_AGENT, "Authorization": f"Bearer {config.KAGGLE_API_TOKEN}"},
                         timeout=config.REQUEST_TIMEOUT)
        r.raise_for_status()
        rows = r.json()
        out.update({o.native_id: o for o in (to_opportunity(c, today) for c in rows) if o})
        if len(rows) < 20:
            break
    return list(out.values())


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for o in fetch():
        print(f"  {o.deadline}  {o.title[:60]}\n      {o.description[:190]}")
