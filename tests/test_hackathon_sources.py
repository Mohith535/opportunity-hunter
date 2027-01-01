"""Hackathon sources: the date a card shows must be the day registration closes (1 Jan 2027).

Why these exist: Devfolio's API always carried reg_ends_at and we showed the event's START instead. Innerve 11.0
read "29 Jan" while registration closed on 2 Jan, and Electrothon read "5 Mar" for 15 Jan. Only page 1 was read
too: 20 of the 32 hackathons open that day. MLH moved its events into a data block, so the old link pattern found
nothing on pages full of events. And a listing whose organiser extended the date stayed "closed" for good.

Run:  python tests/test_hackathon_sources.py
"""
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import store
from models import Opportunity
from sources import hackathons as H

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

now = datetime.now(timezone.utc)
iso = lambda days: (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.ok = status, status < 400
        self.content = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body).encode()
        self.text = self.content.decode("utf-8")
    def json(self): return json.loads(self.content)
    def raise_for_status(self):
        if not self.ok: raise H.requests.HTTPError(str(self.status_code))

# ── Devfolio
def event(n, ends, **kw):
    return {"name": f"Hack {n}", "slug": f"hack{n}", "uuid": f"u{n}", "starts_at": iso(28), "ends_at": iso(29), "city": "Pune",
            "country": "India", "is_online": False, "themes": [{"name": "AI"}],
            "hackathon_setting": {"reg_starts_at": iso(-9), "reg_ends_at": ends}, **kw}
# 18:29 UTC is 23:59 in India: the last minute of that day, and still that date.
close = (now + timedelta(days=3)).strftime("%Y-%m-%dT18:29:59.000Z")
late = (now + timedelta(days=3)).strftime("%Y-%m-%dT18:30:00.000Z")          # 00:00 IST of the next day: still over at the end of this one
pages = {1: [event(i, close) for i in range(20)], 2: [event(99, late), event(98, iso(-0.1))]}
asked = []
def devfolio(url, params=None, **kw):
    if not params:
        return Resp({"desc": "**AI** agents, cash prizes", "team_min": 2, "team_size": 4, "participants_count": 4295}) if url.endswith("/hack1") else Resp({}, 500)
    asked.append(params)
    return Resp({"result": pages.get(params["page"], []), "count": 22, "pages": 2})
H.requests.get = devfolio
got = {i.title: i for i in H.fetch_devfolio()}
check("1. Devfolio's date is the day registration closes, not the day the event starts",
      got["Hack 1"].deadline == (now + timedelta(days=3)).date(), str(got["Hack 1"].deadline))
check("1b. ...read in Indian time, and midnight is the end of the day before", got["Hack 99"].deadline == (now + timedelta(days=3)).date(), str(got["Hack 99"].deadline))
check("1f. the event's own record is on the card: team, how many registered, what it is about",
      "Team size: 2-4 | 4,295 registered | " in got["Hack 1"].description and "agents, cash prizes" in got["Hack 1"].description, got["Hack 1"].description)
check("1g. ...and one that can't be read keeps its listing", got["Hack 2"].description.startswith("hackathon | Pune, India | starts"), got["Hack 2"].description)
un = lambda ts: H._unstop_deadline({"regnRequirements": {"end_regn_dt": ts}})
check("1h. Unstop's \"2 Jan 00:00\" closes at the end of 1 January; 23:59 is that day",
      un("2027-01-02T00:00:00+05:30") == date(2027, 1, 1) and un("2027-01-08T23:59:00+05:30") == date(2027, 1, 8) and un("") is None and un("soon") is None)
check("1c. ...every page of the open ones is read, not the first 20", len(got) == 21 and {p["page"] for p in asked} == {1, 2}
      and all(p["filter"] == "application_open" for p in asked), f"{len(got)} {asked}")
check("1d. one whose registration closed an hour ago is left out", "Hack 98" not in got)
check("1e. the card says when it starts and where", iso(28)[:10] in got["Hack 1"].description
      and got["Hack 1"].raw.get("location") == "Pune, India", got["Hack 1"].description)

# ── MLH
def mlh_event(name, fmt="physical", country="IN", site="https://open.example", start=10):
    return {"id": name, "slug": name.lower(), "name": name, "status": "pending", "startsAt": iso(start), "endsAt": iso(start + 1),
            "url": f"/events/{name.lower()}/prizes", "location": "Pune, Maharashtra", "formatType": fmt, "websiteUrl": site,
            "venueAddress": {"country": country} if country else None}
page = {"props": {"upcomingEvents": [mlh_event("BrébeufHx", country="CA"), mlh_event("Innerve"), mlh_event("Shut", site="https://shut.example"),
                                     mlh_event("GHW", "digital", None, "https://ghw.example")]}}
html = '<html><script>var x = {};</script><script data-page="app" type="application/json">' + json.dumps(page) + "</script></html>"
def mlh(url, **kw):
    if "seasons" in url: return Resp(html) if str(date.today().year) in url else Resp("<html>not found</html>", 404)
    return Resp("<p>SEASON 05 · REGISTRATIONS</p> <b>CLOSED</b>" if "shut" in url else "<p>Apply now. Registrations close on 9 Jan.</p>")
H.requests.get = mlh
got = {i.title: i for i in H.fetch_mlh()}
check("2. MLH's events are read from the page's data block", set(got) == {"Innerve", "GHW"}, str(set(got)))
check("2b. ...in person abroad is left out; online anywhere is kept", "BrébeufHx" not in got and got["GHW"].raw.get("remote") is True)
check("2c. ...one whose own site says registrations are closed is left out", "Shut" not in got)
check("2d. ...with a date, a place and the event's own page",
      got["Innerve"].deadline == (now + timedelta(days=10, hours=5, minutes=30)).date() and got["Innerve"].url == "https://open.example"
      and got["Innerve"].raw.get("location") == "Pune, Maharashtra", str(got["Innerve"]))
H.requests.get = lambda url, **kw: Resp("<html>redesigned</html>")
try: H.fetch_mlh(); raised = ""
except ValueError as e: raised = str(e)
check("2e. a page with no events block is an error, never a quiet day", "MLH" in raised, raised)

# ── A date that moved
tmp = Path(tempfile.mkdtemp())
config.HISTORY_FILE = tmp / "history.json"
opp = lambda i, d: Opportunity(title=f"T{i}", url=f"https://x.example/{i}", source="unstop", native_id=str(i), deadline=d)
store._save(config.HISTORY_FILE, {"runs": [{"date": "2026-12-27", "items": [opp(1, date(2026, 12, 31)).to_dict(), opp(2, date(2027, 1, 5)).to_dict()]},
                                           {"date": "2026-12-28", "items": [opp(1, date(2026, 12, 31)).to_dict(), opp(3, None).to_dict()]}]})
n = store.refresh_deadlines([opp(1, date(2027, 1, 10)), opp(2, None), opp(3, date(2027, 2, 1)), opp(4, date(2027, 1, 1))])
runs = store._load(config.HISTORY_FILE)["runs"]
dates = [[i["deadline"] for i in r["items"]] for r in runs]
check("3. an extended deadline reaches every saved copy, and a newly stated one is filled in",
      n == 2 and dates == [["2027-01-10", "2027-01-05"], ["2027-01-10", "2027-02-01"]], f"{n} {dates}")
before = config.HISTORY_FILE.stat().st_mtime_ns
check("3b. nothing moved: the file is not rewritten", store.refresh_deadlines([opp(1, date(2027, 1, 10))]) == 0
      and config.HISTORY_FILE.stat().st_mtime_ns == before)

# ── The same hackathon from two places
import main
a = Opportunity(title="Innerve 11.0", url="https://innerve.devfolio.co", source="devfolio", deadline=date(2027, 1, 2), tags=["hackathon"])
b = Opportunity(title="Innerve 11.0 ", url="https://www.innerve.tech/", source="mlh", deadline=date(2027, 1, 29), tags=["hackathon"])
b.score = 9
kept, folded = main._fold_copies([b, a, Opportunity(title="Innerve 11.0", url="https://u.example", source="unstop")])
check("4. a hackathon on MLH and Devfolio is one entry, with Devfolio's real closing date",
      folded == 1 and [k.source for k in kept] == ["devfolio", "unstop"], str([(k.source, k.deadline) for k in kept]))

ok = sum(c for _, c, _ in R)
for name, c, d in R:
    print(("  PASS  " if c else "  FAIL  ") + name + ("" if c else f"   -> {d}"))
print(f"\n{ok}/{len(R)} passed")
sys.exit(0 if ok == len(R) else 1)
