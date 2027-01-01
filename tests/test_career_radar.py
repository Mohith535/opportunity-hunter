"""Tests for the big-company career radar (21 Oct 2026) — Workday, Amazon, Microsoft, Google, Avature.

Offline: every response below is the shape a live call returned on 20–21 Oct, trimmed. The parsers
are regexes over other people's HTML, so these are the checks that notice when one stops matching.

Run:  python tests/test_career_radar.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from sources import ats
from resume.eligibility import Candidate, NO, title_rules
import resume.apply as A

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

calls = []
def fake(responses):
    def _get(url, budget=25, body=None, text=False):
        calls.append((url, body))
        return responses.pop(0)
    return _get

real_get = ats._get_json
try:
    # ── Workday: a POST search, 20 a page; senior roles dropped; the job URL built from externalPath
    ats._get_json = fake([{"total": 3, "jobPostings": [
        {"title": "2027 Intern - Software Engineer", "externalPath": "/job/Bangalore/X_R1", "locationsText": "Bangalore", "postedOn": "Posted Today"},
        {"title": "Senior Software Engineer", "externalPath": "/job/Bangalore/X_R2", "locationsText": "Bangalore"},
        {"title": "PhD Intern, AI ML", "externalPath": "/job/India-Bengaluru/X_R3", "locationsText": "India, Bengaluru"}]}])
    got = ats._workday("adobe.wd5/adobe/external_experienced", "Adobe", 25, {"query": "intern"})
    check("1a. Workday keeps student roles only", [o.title for o in got] == ["2027 Intern - Software Engineer — Adobe", "PhD Intern, AI ML — Adobe"], [o.title for o in got])
    check("1b. ...as a POST with the entry's query", calls[-1][1] and calls[-1][1]["searchText"] == "intern" and "/wday/cxs/adobe/external_experienced/jobs" in calls[-1][0])
    check("1c. the listing URL and the native id the pack uses",
          got[0].url == "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/Bangalore/X_R1"
          and got[0].native_id == "workday:adobe.wd5/adobe/external_experienced:/job/Bangalore/X_R1")
    check("1d. a short page ends the paging (no wasted requests)", len(calls) == 1)

    # ── Amazon: loc_query is not a filter, so the country and a tech category are checked per job
    ats._get_json = fake([{"jobs": [
        {"title": "WHS Intern", "country_code": "ESP", "job_category": "Medical, Health, & Safety", "job_path": "/en/jobs/1/whs"},
        {"title": "Finance Intern", "country_code": "IND", "job_category": "Finance & Accounting", "job_path": "/en/jobs/2/f"},
        {"title": "SDE Intern", "country_code": "IND", "job_category": "Software Development", "job_path": "/en/jobs/3/sde",
         "normalized_location": "Bengaluru, KA, IND", "id_icims": "3"}]}])
    got = ats._amazon("IND", "Amazon", 25, {})
    check("2a. Amazon: only the Indian tech intern survives (Spain's WHS and a finance role do not)",
          [o.title for o in got] == ["SDE Intern — Amazon"] and got[0].url == "https://www.amazon.jobs/en/jobs/3/sde", [o.title for o in got])
    check("2b. ...and the country goes in the query, not loc_query", "normalized_country_code" in calls[-1][0] and "loc_query" not in calls[-1][0])

    # ── Microsoft (Eightfold pcsx)
    ats._get_json = fake([{"data": {"positions": [
        {"id": 1970393556978896, "name": "Research Sciences INTERN", "locations": ["India, Multiple Locations"]},
        {"id": 5, "name": "Principal Architect", "locations": ["India"]}]}}])
    got = ats._microsoft("India", "Microsoft", 25, {})
    check("3a. Microsoft: intern kept, principal dropped, URL from the id",
          len(got) == 1 and got[0].url == "https://apply.careers.microsoft.com/careers/job/1970393556978896"
          and got[0].raw["location"] == "India, Multiple Locations")

    # ── Google: page 1 HTML; the title lives in the link's aria-label
    page = ('<a class="WpHeLc" href="jobs/results/109976286780105414-software-engineering-phd-intern-summer-2027?q=intern&amp;location=India" '
            'aria-label="Learn more about Software Engineering PhD Intern, Summer 2027" jsname="hSRGPd"></a>'
            '<a href="jobs/results/1-staff-engineer" aria-label="Learn more about Staff Software Engineer"></a>')
    ats._get_json = fake([page])
    got = ats._google("India", "Google", 25, {})
    check("4a. Google: the title from aria-label, senior roles dropped",
          [o.title for o in got] == ["Software Engineering PhD Intern, Summer 2027 — Google"], [o.title for o in got])
    check("4b. ...first page only (robots.txt disallows ?page=)", len(calls) and "page=" not in calls[-1][0])

    # ── Avature (EA): a real result card, as served on 21 Oct
    card = ('<article class="article article--result article--non-toggle" id="article--1"> <div class="article__header"> '
            '<div class="article__header__text"> <h3 class="article__header__text__title title title--04 " data-au="ag-h3-6"> '
            '<a class="link link_result" href="https://jobs.ea.com/en_US/careers/JobDetail/Analytics-Intern/216252" data-au="ag-a-10"> '
            'Analytics Intern </a> </h3> <div class="article__header__text__subtitle"> <span class="list-item-location">Orlando, '
            'United States of America</span> </div> </div> </div> </article>')
    ats._get_json = fake([card * 1])
    got = ats._avature("jobs.ea.com/en_US/careers", "Electronic Arts", 25, {"query": "intern"})
    check("5a. Avature: title, link, location and role id from EA's card",
          len(got) == 1 and got[0].title == "Analytics Intern — Electronic Arts"
          and got[0].url.endswith("/JobDetail/Analytics-Intern/216252")
          and got[0].raw["location"] == "Orlando, United States of America"
          and got[0].native_id == "avature:jobs.ea.com/en_US/careers:216252", got and (got[0].title, got[0].raw))
    check("5b. ...a page with fewer than 20 cards is the last", len(calls) and calls[-1][0].endswith("jobOffset=0"))

    # ── one broken board never takes the others down
    def boom(*a, **k):
        raise ats.requests.HTTPError("429 Client Error: Too Many Requests")
    ats._get_json = boom
    check("6a. a 429 from one company (Salesforce, 21 Oct) returns [] instead of raising",
          ats._fetch_one({"platform": "workday", "slug": "salesforce.wd12/salesforce/External_Career_Site", "name": "Salesforce"}) == [])
finally:
    ats._get_json = real_get

# ── 31 Dec 2026: Adobe, Intel and NVIDIA (Workday) answered 429 in 10 of 10 daily cloud runs, Microsoft in 7,
# but not always in the hourly runs (14:50 UTC: only Intel) — a limit that comes and goes, not a block.
class _Raw:
    def __init__(self, code, body=b'{"ok": 1}', headers=None):
        self.status_code, self._b, self.headers = code, body, headers or {}
    def raise_for_status(self):
        if self.status_code >= 400:
            raise ats.requests.HTTPError(str(self.status_code), response=self)
    def iter_content(self, n): yield self._b
    def close(self): pass
def scripted(*resps):
    seq, sent = list(resps), []
    def go(url, **k):
        sent.append(url)
        return seq.pop(0)
    return go, sent
slept = []
_real = (ats.requests.get, ats.requests.post, ats.time.sleep)
ats.time.sleep = slept.append
try:
    ats.requests.get, sent = scripted(_Raw(429, headers={"Retry-After": "3"}), _Raw(200))
    check("6b. a board's 429 is waited out once (its Retry-After), then asked again",
          real_get("https://x/jobs") == {"ok": 1} and slept == [3.0] and len(sent) == 2, (slept, sent))
    slept.clear()
    ats.requests.post, sent = scripted(_Raw(429), _Raw(429))
    try:
        real_get("https://x/wday/cxs/t/s/jobs", body={"limit": 20})
        raised = False
    except ats.requests.HTTPError:
        raised = True
    check("6c. one retry only, after a short default wait when no Retry-After is given; a second 429 raises",
          raised and len(sent) == 2 and slept == [ats.RETRY_WAIT_SEC], (raised, sent, slept))
    slept.clear()
    ats.requests.get, sent = scripted(_Raw(429, headers={"Retry-After": "600"}))
    try:
        real_get("https://x/jobs")
    except ats.requests.HTTPError:
        pass
    check("6d. a Retry-After longer than the cap is not waited for", slept == [] and len(sent) == 1, (slept, sent))

    # The retry did not rescue them on GitHub's runners (31 Dec, 15:50 UTC). The bot asks from Cloudflare instead.
    WD, MS = "https://adobe.wd5.myworkdayjobs.com/wday/cxs/adobe/x/jobs", "https://apply.careers.microsoft.com/api/pcsx/search?q=i"
    _env = {k: os.environ.pop(k, None) for k in ("OH_WORKER_URL", "OH_WORKER_TOKEN")}
    slept.clear()
    ats.requests.post, sent = scripted(_Raw(429), _Raw(200))
    check("6e. no bot configured: Workday's 429 is still waited out and asked again",
          real_get(WD, body={"limit": 20}) == {"ok": 1} and sent == [WD, WD] and slept == [ats.RETRY_WAIT_SEC], (sent, slept))

    os.environ.update(OH_WORKER_URL="https://bot.example", OH_WORKER_TOKEN="s3cret")
    slept.clear(); ats._RELAYS.clear()
    seen_kw = []
    def post(url, **k):
        seen_kw.append((url, k))
        return _Raw(429) if url == WD else _Raw(200, b'{"total": 5}')
    ats.requests.post = post
    check("6f. with a bot, a 429 goes to it at once with the same url and body, and its answer is used",
          real_get(WD, body={"limit": 20}) == {"total": 5} and slept == [] and [u for u, _ in seen_kw] == [WD, "https://bot.example/relay"]
          and seen_kw[1][1]["json"] == {"url": WD, "body": {"limit": 20}}
          and seen_kw[1][1]["headers"]["Authorization"] == "Bearer s3cret", seen_kw)
    check("6g. ...the token goes to the bot only, never to the job site", "s3cret" not in str(seen_kw[0]))

    slept.clear()
    ats.requests.get, sent = scripted(_Raw(429))
    check("6h. Microsoft's GET is relayed too, without a body",
          real_get(MS) == {"total": 5} and seen_kw[-1][1]["json"] == {"url": MS, "body": None} and sent == [MS], seen_kw[-1])

    n = len(seen_kw)
    ats.requests.get, sent = scripted(_Raw(429), _Raw(200))
    check("6i. any other site's 429 never reaches the bot",
          real_get("https://api.lever.co/v0/postings/x?mode=json") == {"ok": 1} and len(seen_kw) == n and len(sent) == 2)

    # A bot that fails must not read as the company failing, nor put its address in a public log.
    slept.clear(); ats._RELAYS.clear()
    def post_down(url, **k):
        if url == WD:
            return _Raw(429)
        raise ats.requests.ConnectionError("Failed to reach https://bot.example/relay")
    ats.requests.post = post_down
    try:
        real_get(WD, body={"limit": 20})
        err = ""
    except ats.requests.HTTPError as e:
        err = str(e)
    check("6j. bot down: the wait-and-retry still runs, and the error is the job site's own 429",
          err == "429" and slept == [ats.RETRY_WAIT_SEC] and ats._RELAYS == ["ConnectionError"], (err, slept, ats._RELAYS))
    ats.requests.post = lambda url, **k: _Raw(429) if url == WD else _Raw(401)
    ats._RELAYS.clear()
    try:
        real_get(WD, body={"limit": 20})
    except ats.requests.HTTPError as e:
        err = str(e)
    check("6k. a bot that refuses us (401) is recorded as that, not as Adobe answering 401",
          err == "429" and ats._RELAYS == ["401"], (err, ats._RELAYS))

    lines, _log, _load = [], ats.log, ats._load_companies
    ats.log = lines.append
    ats._load_companies = lambda: [{"platform": "workday", "slug": "adobe.wd5/adobe/x", "name": "Adobe"}]
    ats.requests.post = lambda url, **k: _Raw(429) if "/wday/" in url else _Raw(200, b'{"total": 0, "jobPostings": []}')
    ats.fetch()
    ats.log, ats._load_companies = _log, _load
    check("6l. the log says how the bot's answers went, as counts, with no address or token",
          "via the bot: 1x 200" in lines[-1] and "bot.example" not in " ".join(lines) and "s3cret" not in " ".join(lines), lines)

    # Reading ONE posting (packs, and the digest's full-posting check) hits the same limit.
    ats.requests.get, sent = scripted(_Raw(429))
    ats.requests.post = lambda url, **k: _Raw(200, b'{"jobPostingInfo": {"jobDescription": "<p>Python</p>", "location": "Bangalore"}}')
    got = A._workday_detail("adobe.wd5/adobe/x", "/job/Bangalore/X_R1")
    check("6m. a Workday posting refused with 429 is read through the bot", "Python" in got["description"] and got["location"] == "Bangalore", got)
    ats.requests.get, sent = scripted(_Raw(429))
    ats.requests.post = lambda url, **k: _Raw(200, b'{"data": {"jobDescription": "<p>Azure</p>", "locations": ["Hyderabad"]}}')
    got = A._microsoft_detail("123")
    check("6n. ...and so is a Microsoft posting, asked for by id", "Azure" in got["description"] and "position_id=123" in sent[0], (got, sent))
    for k, v in _env.items():
        os.environ.pop(k, None)
        if v is not None:
            os.environ[k] = v
finally:
    ats.requests.get, ats.requests.post, ats.time.sleep = _real

# ── eligibility from the title, where these boards state the degree
C = Candidate()
check("7a. 'PhD Intern' is not for a bachelor's student", [l for l, _ in title_rules("Software Engineering PhD Intern, Summer 2027", C)] == [NO])
check("7b. '- Masters -' in EA's title is not either",
      [l for l, _ in title_rules("AI/ML Software Engineer Intern (Summer 2027 - 8-Months - Masters - QVS)", C)] == [NO])
check("7c. 'Master Data Management Intern' and 'PhD or Bachelor' are fine",
      title_rules("Master Data Management Intern", C) == [] and title_rules("PhD or Bachelor Research Intern", C) == [])
check("7d. a Workday item's pack reads the employer's own posting",
      A.ats_native({"native_id": "workday:adobe.wd5/adobe/external_experienced:/job/Bangalore/X_R1"}).startswith("workday:")
      and "workday" in A._ATS)

# ── the same role must not score 5 points lower because a board says "Intern" (21 Oct)
from filters import focus
from filters.scorer import score_item
from models import Opportunity
board = ats._opp("Software Engineer Intern", "https://x", "Adobe", "Workday", "Bangalore")
unstop = Opportunity("Software Engineer Internship", "https://y", "unstop",
                     "internship | Adobe | Bangalore", tags=["internship"])
check("8a. a board's 'Intern' title is an internship (it was tagged 'job')", focus.kind_of(board) == "internship")
check("8b. ...and scores within a point of the same role titled 'Internship' (it was 4 vs 9)",
      abs(score_item(board) - score_item(unstop)) <= 1, (score_item(board), score_item(unstop)))
check("8c. a board role without 'intern' stays a job", focus.kind_of(ats._opp("New Grad Engineer", "u", "S", "Lever")) == "job")

# ── EA's full posting: the job description, not the company blurb or the page footer (21 Oct)
from resume.eligibility import text_rules, CHECK
FIELD = '<div class="article__content__view__field__value">'
page = (f'<article>{FIELD}Electronic Arts creates next-level entertainment experiences.</div></article>'
        f'<article>{FIELD}<p>Project Management Intern – JD</p><p>Key Responsibilities</p><p>Support project tracking.</p>'
        f'<p>Skills &amp; Experience</p><p>Currently pursuing an MBA with a specialization in Operations, IT Project '
        f'Management, or a closely related field with undergrad degree in B. Tech/B.Sc</p></div></article>'
        f'<article>{FIELD}1449 - Back to Role List - Apply - Share this role - LinkedIn - X - WhatsApp - Email - '
        f'Facebook - Copy link - Privacy - Terms - Cookies - Accessibility - Careers home - Students - Teams</article>'
        + "<footer>" + "x " * 400 + "</footer>")
real_req = A.requests.get
class _P:
    def __init__(self, t): self.text = t
A.requests.get = lambda *a, **k: _P(page)
try:
    full = A._avature_detail("jobs.ea.com/en_US/careers", "216036")
finally:
    A.requests.get = real_req
check("9a. EA: the job description is taken, not the company blurb or the page footer",
      full["description"].startswith("Project Management Intern") and "MBA" in full["description"], full["description"][:60])
check("9b. 'currently pursuing an MBA' rules out a bachelor's student (the EA Hyderabad intern)",
      [l for l, _ in text_rules(full["description"], C)] == [NO])
gpage = ('<div>header ' * 50 + 'preferred working location from the following: <b>Bengaluru, Karnataka, India; '
         'Pune, Maharashtra, India</b>.</span><br/><h3>Minimum qualifications:</h3><ul><li>Pursuing a PhD program in '
         'computer science.</li></ul><h3>About the job</h3><p>A 12+ week paid internship.</p><h3>Responsibilities</h3>'
         '<ul><li>Build things.</li></ul><footer>' + "x " * 400 + '</footer>')
A.requests.get = lambda *a, **k: _P(gpage)
try:
    gfull = A.fetch_full_jd({"native_id": "google:109976286780105414", "source": "ats", "url": ""})
finally:
    A.requests.get = real_req
check("9f. Google: the qualifications through Responsibilities, its cities, none of the footer (22 Oct)",
      gfull["description"].startswith("**Minimum qualifications:**") and "Build things" in gfull["description"]
      and "x x" not in gfull["description"] and gfull["location"].startswith("Bengaluru"), gfull)
check("9g. ...and 'Pursuing a PhD program' there rules a bachelor's student out",
      {l for l, _ in text_rules(gfull["description"], C)} == {NO}, text_rules(gfull["description"], C))
import json as _json
_ms = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "msft_position_details.json"),
                      encoding="utf-8"))   # the real reply for "Research Sciences INTERN", 22 Oct
A.requests.get = lambda *a, **k: _Raw(200, _json.dumps(_ms).encode())
try:
    mfull = A.fetch_full_jd({"native_id": "msft:1970393556641091", "source": "ats", "url": ""})
finally:
    A.requests.get = real_req
check("9h. Microsoft: the full posting, on-site, its India location (title alone scored it 9/10)",
      "Required Qualifications" in mfull["description"] and mfull["workplace"] == "Fully on-site"
      and mfull["location"].startswith("India"), {k: v for k, v in mfull.items() if k != "description"})
mr = text_rules(mfull["description"], C)
check("9i. ...and its 'pursuing a Master's or a Doctorate' rules a bachelor's student out, with one-line reasons",
      NO in {l for l, _ in mr} and all("\n" not in why for _, why in mr), mr)
check("9c. ...but 'a Master's or Bachelor's degree' does not",
      text_rules("Currently pursuing a Master's or Bachelor's degree in Computer Science.", C) == []
      and text_rules("Students pursuing B.Tech or M.Tech are welcome.", C) == [])
# Microsoft's "Product Management INTERN", India, read 31 Dec: no verdict at all, because it spells the degree out.
check("9j. 'pursuing a Master of Business Administration (MBA)' is an MBA role",
      text_rules("Required Qualifications (RQs):\n- Currently pursuing a Master of Business Administration (MBA)", C)
      == [(NO, "for students pursuing an MBA")])
check("9k. ...a Master of Science is a master's, unless a bachelor's is accepted, also on its own '- OR' line",
      [l for l, _ in text_rules("Currently pursuing a Master of Science in Computer Science.", C)] == [NO]
      and text_rules("Pursuing a Master of Science or Bachelor of Science in Computer Science.", C) == []
      and text_rules("- Currently pursuing a Master of Science in Computer Science\n- OR Bachelor's Degree in Computer Science", C) == []
      and text_rules("- Currently pursuing a Master's Degree in Computer Science\n\n- OR currently pursuing a Bachelor's Degree", C) == [])
check("9d. EA packs read EA's own posting", "avature" in A._ATS
      and A.ats_native({"native_id": "avature:jobs.ea.com/en_US/careers:216036"}).startswith("avature:"))

# ── remote jobs open to India (Himalayas, 22 Oct) ──────────────────────────────────────────────
import sources.remote as RM
job = {"title": "Machine Learning (ML) Engineer Intern - (Paid - India/Remote)", "companyName": "Peakflo",
       "guid": "https://himalayas.app/companies/peakflo/jobs/ml-engineer-intern", "employmentType": "Intern",
       "applicationLink": "https://himalayas.app/companies/peakflo/jobs/ml-engineer-intern?utm_source=x",
       "locationRestrictions": ["India"], "excerpt": "Build ML models."}
o = RM.to_opportunity(job)
check("10a. Himalayas: an internship, its apply link UNCHANGED (their terms), credited as the source",
      o and o.tags == ["internship"] and o.url == job["applicationLink"] and "via Himalayas" in o.description)
check("10b. ...and a native id the pack can refetch the full posting with",
      o.native_id == "himalayas:peakflo:ml-engineer-intern" and "himalayas" in A._ATS)
check("10c. where a candidate may be: no restriction = worldwide; else the countries",
      RM.place({"locationRestrictions": []}) == "Remote (worldwide)"
      and RM.place({"locationRestrictions": ["Canada", "Germany"]}) == "Remote — Canada, Germany")
from resume.eligibility import location_rules, YES as _Y, CHECK as _C
check("10d. which the eligibility rules read: worldwide/India ✅, Canada+Germany only ⚠ for him",
      location_rules("Remote (worldwide)", None, C)[0][0] == _Y and location_rules("Remote — India", None, C)[0][0] == _Y
      and location_rules("Remote — Canada, Germany", None, Candidate(open_to_relocate=True))[0][0] == _C)
check("10e. only tech roles: a co-founder / CMO 'internship' and sales are left out",
      RM.to_opportunity({**job, "title": "AI Research Lab Co-Founder / CMO (100 % remote)"}) is None
      and RM.to_opportunity({**job, "title": "Inside Sales Intern"}) is None)

# ── HackerEarth challenges (22 Oct): hackathons, and hiring tests filed as jobs ───────────────
import sources.hackathons as HK
from datetime import date as _d, timedelta as _td
soon = (_d.today() + _td(days=20)).isoformat() + " 18:29:00+00:00"
past = (_d.today() - _td(days=2)).isoformat() + " 18:29:00+00:00"
feed = {"response": [
    {"title": "Agentic Banking Hackathon", "url": "https://www.hackerearth.com/challenges/hackathon/agentic-banking-hackathon-2/",
     "challenge_type": "Monthly Challenges", "end_utc_tz": soon, "status": "ONGOING", "college": "False", "description": "<p>Build agents</p>"},
    {"title": "Acme Backend Hiring Challenge", "url": "https://www.hackerearth.com/challenges/hiring/acme/",
     "challenge_type": "Hiring Challenges", "end_utc_tz": soon, "status": "UPCOMING", "college": "False", "description": ""},
    {"title": "Old one", "url": "u3", "challenge_type": "Hackathon", "end_utc_tz": past, "status": "ONGOING", "college": "False"},
    {"title": "One college only", "url": "u4", "challenge_type": "Hackathon", "end_utc_tz": soon, "status": "UPCOMING", "college": "True"},
    {"title": "Finished", "url": "u5", "challenge_type": "Hackathon", "end_utc_tz": soon, "status": "FINISHED", "college": "False"}]}
class _HR:
    def raise_for_status(self): pass
    def json(self): return feed
_g = HK.requests.get
HK.requests.get = lambda *a, **k: _HR()
try:
    he = HK.fetch_hackerearth()
finally:
    HK.requests.get = _g
check("11a. HackerEarth: live hackathons in, with the end date as the deadline",
      [o.title for o in he][:1] == ["Agentic Banking Hackathon"] and he[0].deadline and he[0].tags == ["hackathon"])
check("11b. a hiring challenge is a company recruiting by test — filed as a job",
      any(o.title == "Acme Backend Hiring Challenge" and o.tags == ["job"] for o in he))
check("11c. ended, finished, and one-college-only events are left out",
      not any(o.title in ("Old one", "One college only", "Finished") for o in he))

# ── Hack2Skill (22 Oct): open registrations only; a bootcamp is learning, a paid ticket is said ──
h2s = {"data": {
    "flagshipEvents": [
        {"title": "Build with AI: PromptWars", "eventUrl": "promptwars", "customEventUrl": "https://promptwars.in/promptwars.html?ref=x",
         "registrationEnd": soon, "tags": {"mode": {"value": "virtual"}, "ticket": {"value": "FREE"}}},
        {"title": "Closed Challenge", "eventUrl": "closed", "registrationEnd": past, "tags": {}}],
    "communityEvents": [
        {"title": "Build with AI: Bootcamps", "eventUrl": "bootcamps", "registrationEnd": soon,
         "tags": {"mode": {"value": "Offline"}, "ticket": {"value": "PAID"}}}]}}
class _H2:
    def raise_for_status(self): pass
    def json(self): return h2s
HK.requests.get = lambda *a, **k: _H2()
try:
    hs = HK.fetch_hack2skill()
finally:
    HK.requests.get = _g
check("11d. Hack2Skill: an open build is a hackathon, online, linked without tracking params",
      [o.title for o in hs] == ["Build with AI: PromptWars", "Build with AI: Bootcamps"]
      and hs[0].tags == ["hackathon"] and hs[0].raw["remote"] and hs[0].url == "https://promptwars.in/promptwars.html", hs)
check("11e. a bootcamp is learning, a paid ticket is said, a closed registration is left out",
      hs[1].tags == ["learning"] and "paid ticket" in hs[1].description
      and hs[1].url == "https://hack2skill.com/event/bootcamps" and not hs[1].raw["remote"])

# 4 Nov: EDI matches "did I apply to Zenotalent?" — Unstop's title is "Data Analyst Internship"; only the
# organiser names the employer, and it reached the description but never a field.
_pg = HK._unstop_page
HK._unstop_page = lambda cat, page: ([{"id": 1, "title": "Data Analyst Internship", "public_url": "x",
                                       "organisation": {"name": " Zenotalent "}}, {"id": 2, "title": "Quiz"}]
                                     if page == 1 else [])
try:
    us = HK._fetch_unstop_category("internships")
finally:
    HK._unstop_page = _pg
from models import Opportunity as _O  # noqa: E402
check("11f. Unstop: the organiser is the item's company, and lands in history's facts; none → no company",
      us[0].raw["company"] == "Zenotalent" and us[0].to_dict()["facts"]["company"] == "Zenotalent"
      and "company" not in (us[1].to_dict().get("facts") or {}), [u.raw.get("company") for u in us])

# ── a round that closed last month is closed, whatever the calendar year (UTRIP, 25 Dec 2026 → 1 Jan 2027) ──
import json as _json, tempfile as _tf  # noqa: E401,E402
from datetime import date as _d, timedelta as _td  # noqa: E402
from pathlib import Path as _P  # noqa: E402
from sources import programs as _prog  # noqa: E402
_keep, _prog.PROGRAMS_FILE = _prog.PROGRAMS_FILE, _P(_tf.mkdtemp()) / "p.json"
try:
    _month = _prog._MONTH_ABBR[_d.today().month - 1]
    _prog.PROGRAMS_FILE.write_text(_json.dumps([{"title": n, "url": "u", "window": f"~{_month}", "round_closed": (_d.today() - _td(days=k)).isoformat()}
                                                for n, k in (("just", 7), ("lastyear", 340))]), encoding="utf-8")
    _got = {o.title: o.tags[-1] for o in _prog.fetch()}
    check("R1. closed a week ago = closed; closed 11 months ago = this year's window is open",
          _got == {"just": "round-closed", "lastyear": "in-season"}, str(_got))
finally:
    _prog.PROGRAMS_FILE = _keep

print("=" * 72)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 72)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
