"""
Hackathon sources (CLAUDE.md §5.1).

Phase: Devpost now; MLH + Unstop added later (most fragile, so last).

Devpost's `.atom` feed is hard-blocked (HTTP 406 for non-browser clients), so we
use its public JSON API instead — which is richer anyway: it carries location,
submission dates, prize amount, and themes. That makes Devpost the first source
with a real, parseable deadline, which feeds the deadline-urgency scoring and
makes items genuinely dump-worthy (TaskFlow path).
"""

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests

import config
from models import Opportunity

DEVPOST_API = "https://devpost.com/api/hackathons"
DEVFOLIO_API = "https://api.devfolio.co/api/hackathons"
DEVFOLIO_PAGES = 5   # 32 open on 1 Jan 2027, 20 a page
IST = timezone(timedelta(hours=5, minutes=30))
# Devpost 406s the bot UA; use a browser-like UA for this source.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def _strip(text: str) -> str:
    # unescape entities too - stripping tags but leaving "&ndash;" in the text is half a job,
    # and that text goes straight to the ranker.
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))).strip()


def _parse_deadline(period: str):
    """'May 19 - Aug 17, 2026' -> date(2026, 8, 17). Returns None if unparseable."""
    if not period:
        return None
    end = period.split("-")[-1].strip()  # take the closing date
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(end, fmt).date()
        except ValueError:
            continue
    return None


def fetch_devpost() -> list[Opportunity]:
    resp = requests.get(DEVPOST_API, headers=_HEADERS, timeout=config.REQUEST_TIMEOUT)
    resp.raise_for_status()
    hackathons = resp.json().get("hackathons", [])

    items: list[Opportunity] = []
    for h in hackathons:
        location = _strip(h.get("displayed_location", {}).get("location")
                          if isinstance(h.get("displayed_location"), dict)
                          else h.get("displayed_location"))
        dates = _strip(h.get("submission_period_dates"))
        prize = _strip(h.get("prize_amount"))
        themes = ", ".join(t.get("name", "") for t in h.get("themes", []) if t.get("name"))
        # Fold all signal into description so the keyword filter/scorer see it:
        # "hackathon" guarantees an interest match; location feeds remote/online;
        # prize feeds the money bonus; themes feed topical relevance.
        description = (
            f"hackathon | {location} | {dates} | prize {prize} | themes: {themes}"
        )
        items.append(
            Opportunity(
                title=_strip(h.get("title")),
                url=h.get("url", ""),
                source="devpost",
                description=description,
                deadline=_parse_deadline(dates),
                native_id=str(h.get("id", "")) or h.get("url", ""),
                tags=["hackathon"],
                raw={
                    "open_state": h.get("open_state"),
                    "time_left": _strip(h.get("time_left_to_submission")),
                    "prize_amount": prize,
                },
            )
        )
    return items


# Convenience alias for the registry.
fetch = fetch_devpost


# ─── DEVFOLIO (India-focused hackathon platform) ─────────────────────
def _parse_iso(ts: str):
    """Parse Devfolio's ISO timestamps ('2026-06-20T02:30:00.000Z')."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


HACKEREARTH_EVENTS = "https://www.hackerearth.com/chrome-extension/events/"


def fetch_hackerearth() -> list[Opportunity]:
    """HackerEarth's live and upcoming challenges (22 Oct 2026) — the public JSON its own browser
    extension reads; robots.txt leaves it open. None of the three it listed that day (an "Agentic Banking
    Hackathon", an AI & Data hackathon, GoDaddy's) was anywhere in OPH's history: clist only carries
    HackerEarth's competitive-programming contests. A "Hiring" challenge is a company recruiting by test,
    so it is filed as a job, not a hackathon."""
    resp = requests.get(HACKEREARTH_EVENTS, headers=_HEADERS, timeout=config.REQUEST_TIMEOUT)
    resp.raise_for_status()
    today = date.today()
    items: list[Opportunity] = []
    for e in resp.json().get("response") or []:
        if str(e.get("status", "")).upper() not in ("ONGOING", "UPCOMING") or str(e.get("college")) == "True":
            continue                                   # finished, or a single college's private event
        ends = _parse_iso(str(e.get("end_utc_tz") or "").replace(" ", "T"))
        if ends and ends.date() < today:
            continue
        ctype = str(e.get("challenge_type") or "")
        kind = "job" if "hiring" in ctype.lower() else "contest" if "competitive" in ctype.lower() else "hackathon"
        desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", e.get("description") or ""))).strip()
        items.append(Opportunity(
            title=(e.get("title") or "").strip(),
            url=e.get("url") or "",
            source="hackerearth",
            description=f"{kind} | online | HackerEarth {ctype} | ends {str(e.get('end_utc_tz') or '')[:10]} | {desc[:300]}",
            deadline=ends.date() if ends else None,
            native_id=e.get("url") or e.get("title"),
            tags=[kind],
            raw={"platform": "HackerEarth", "challenge_type": ctype, "remote": True},
        ))
    return items


HACK2SKILL_EVENTS = "https://hack2skill.com/api/v1/innovator/public/event/list"


def fetch_hack2skill() -> list[Opportunity]:
    """Hack2Skill's events with registration still open (22 Oct 2026): the public list its homepage
    reads (robots.txt disallows only dashboards). It runs many Google-backed builds in India — "Build
    with AI: PromptWars" was open that day, as was a health-innovation challenge. A bootcamp is learning,
    not a hackathon; a paid ticket is said on the card, never hidden."""
    resp = requests.get(HACK2SKILL_EVENTS, headers={**_HEADERS, "Accept": "application/json"},
                        timeout=max(config.REQUEST_TIMEOUT, 25))
    resp.raise_for_status()
    data = resp.json().get("data") or {}
    today = date.today().isoformat()
    items: list[Opportunity] = []
    for e in (data.get("flagshipEvents") or []) + (data.get("communityEvents") or []):
        reg_end = str(e.get("registrationEnd") or "")[:10]
        if not reg_end or reg_end < today or not e.get("title"):
            continue
        tags = e.get("tags") or {}
        mode = str((tags.get("mode") or {}).get("value") or "").lower()
        ticket = str((tags.get("ticket") or {}).get("value") or "").upper()
        title = e["title"].strip()
        kind = "learning" if re.search(r"bootcamp|workshop|masterclass|webinar", title, re.I) else "hackathon"
        url = (e.get("customEventUrl") or f"https://hack2skill.com/event/{e.get('eventUrl', '')}").split("?")[0]
        items.append(Opportunity(
            title=title,
            url=url,
            source="hack2skill",
            description=(f"{kind} | {mode or 'mode not stated'} | Hack2Skill | registration closes {reg_end}"
                         + (" | paid ticket" if ticket == "PAID" else "")),
            deadline=date.fromisoformat(reg_end),
            native_id=f"h2s:{e.get('eventUrl') or title}",
            tags=[kind],
            raw={"platform": "Hack2Skill", "remote": mode in ("online", "virtual")},   # live data says "virtual"
        ))
    return items


def _ist_date(ts) -> date | None:
    """The calendar day in India: 18:29 UTC is 23:59 there, the last minute of a closing day."""
    t = _parse_iso(str(ts or ""))
    return t.astimezone(IST).date() if t else None


def _closing_day(ts) -> date | None:
    """The last day he can still apply. "2 Jan 00:00" is the START of 2 January, so 1 January is the last day:
    116 of 181 open Unstop listings closed at midnight on 1 Jan 2027, and all 8 saved ones dated
    "1 Jan 00:00" already said FINISHED that day, when the app still read "closes today"."""
    t = _parse_iso(str(ts or ""))
    if t and t.tzinfo is None:
        t = t.replace(tzinfo=IST)
    return (t.astimezone(IST) - timedelta(minutes=1)).date() if t else None


def _devfolio_record(slug: str) -> dict:
    """The event's own record: description, team size, how many registered. {} when it can't be read."""
    try:
        r = requests.get(f"{DEVFOLIO_API}/{slug}", headers=_HEADERS, timeout=config.REQUEST_TIMEOUT)
        return r.json() if r.ok else {}
    except (requests.RequestException, ValueError):
        return {}


def fetch_devfolio() -> list[Opportunity]:
    """Hackathons on Devfolio with registration open, from its JSON API.

    The deadline is reg_ends_at, the day registration closes. Until 1 Jan 2027 the event's START was used:
    Innerve 11.0 read "29 Jan" while registration closed on 2 Jan, and a date that far off also lost it its
    place in the day's 40. Only page 1 was read, 20 of the 32 open that day.

    The list itself says nothing about an event but "themes: No Restrictions", so Unstop's hackathons, which
    come with a description, took every place. Each event's own record fills that in.
    """
    items: list[Opportunity] = []
    now, page, pages = datetime.now(timezone.utc), 1, 1
    while page <= min(pages, DEVFOLIO_PAGES):
        resp = requests.get(DEVFOLIO_API, headers=_HEADERS, params={"filter": "application_open", "page": page},
                            timeout=config.REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        pages, page = int(data.get("pages") or 1), page + 1
        for h in data.get("result") or []:
            closes = _parse_iso((h.get("hackathon_setting") or {}).get("reg_ends_at"))
            if closes and closes < now:
                continue
            online, slug = bool(h.get("is_online")), h.get("slug", "")
            location = "online" if online else ", ".join(p for p in (h.get("city"), h.get("country")) if p)
            themes = ", ".join(t.get("name", "") for t in (h.get("themes") or []) if t.get("name"))
            starts = _ist_date(h.get("starts_at"))
            items.append(Opportunity(
                title=_strip(h.get("name")),
                url=f"https://{slug}.devfolio.co" if slug else "https://devfolio.co",
                source="devfolio",
                description=f"hackathon | {location} | starts {starts} | themes: {themes}",
                deadline=_closing_day(closes.isoformat()) if closes else starts,
                native_id=h.get("uuid") or slug,
                tags=["hackathon"],
                raw={"platform": "Devfolio", "remote": online, "location": "" if online else location},
            ))
    with ThreadPoolExecutor(max_workers=6) as ex:
        for it, d in zip(items, ex.map(lambda i: _devfolio_record(i.url.split("//")[1].split(".")[0]), items)):
            lo, hi, n = d.get("team_min"), d.get("team_size"), d.get("participants_count")
            extra = [f"Team size: {lo or 1}-{hi}" if hi else "", f"{n:,} registered" if isinstance(n, int) and n else "", _strip(d.get("desc"))[:500]]
            it.description = " | ".join([it.description.removesuffix(" | themes: No Restrictions"), *filter(None, extra)])
    return items


# ─── MLH (Major League Hacking) ──────────────────────────────────────
# The season page carries its events as JSON in <script data-page="app"> (1 Jan 2027). Before that we matched
# links to events.mlh.io, which the page no longer has: 0 events from pages listing 24.
MLH_SEASON_URL = "https://mlh.io/seasons/{year}/events"
_MLH_DATA_RE = re.compile(r'<script data-page="app"[^>]*>(.*?)</script>', re.S)
_CLOSED_RE = re.compile(r"registrations?\b[\w\s'.-]{0,40}\bclosed\b", re.I)


def _says_closed(url: str) -> bool:
    """The event's own page says registration is closed. MLH still read "Registration Open" for two of
    January 2027's four events in India after their sites had closed it. False when the page can't be read."""
    try:
        return bool(_CLOSED_RE.search(_strip(requests.get(url, headers=_HEADERS, timeout=config.REQUEST_TIMEOUT).text)))
    except requests.RequestException:
        return False


def fetch_mlh() -> list[Opportunity]:
    """Upcoming MLH events he could attend: online anywhere, in person in India. (Most of the list is
    weekend events on campuses in the US and Canada.) Raises when no page has the events block, so a
    redesign shows up as a failure and not as a quiet day."""
    found, readable = {}, False
    for year in (date.today().year, date.today().year + 1):      # seasons roll over mid-year
        try:
            resp = requests.get(MLH_SEASON_URL.format(year=year), headers=_HEADERS, timeout=config.REQUEST_TIMEOUT)
        except requests.RequestException:
            continue
        m = _MLH_DATA_RE.search(resp.content.decode("utf-8", "replace"))
        events = (json.loads(m.group(1)).get("props") or {}).get("upcomingEvents") if m else None
        readable = readable or events is not None
        found.update({e["id"]: e for e in events or [] if e.get("id") and e.get("name")})
    if not readable:
        raise ValueError("MLH's season page no longer has its events block")

    items: list[Opportunity] = []
    for e in found.values():
        online = "digital" in str(e.get("formatType") or "")          # digital / physical / hybrid_physical
        if not online and (e.get("venueAddress") or {}).get("country") != "IN":
            continue
        url = e.get("websiteUrl") or "https://www.mlh.com" + (e.get("url") or "/events")
        if _says_closed(url):
            continue
        place = "online" if online else _strip(e.get("location"))
        items.append(Opportunity(
            title=_strip(e["name"]),
            url=url,
            source="mlh",
            description=f"hackathon | {place} | MLH event | starts {_ist_date(e.get('startsAt'))}",
            deadline=_ist_date(e.get("startsAt")),               # MLH states no closing date: before it starts
            native_id=f"mlh-{e['id']}",
            tags=["hackathon"],
            raw={"platform": "MLH", "remote": online, "location": "" if online else place},
        ))
    return items


# ─── UNSTOP (India-focused opportunities) ────────────────────────────
# Same public JSON API across categories — so beyond hackathons we also pull
# internships, competitions, and scholarships (where Google/Microsoft/Amazon
# student programs and AI challenges are routinely posted). One category failing
# never kills the others; ids are deduped across categories.
UNSTOP_API = "https://unstop.com/api/public/opportunity/search-result"
# Probed against the live API (Sep 2026): these are the categories that actually return data.
# workshops/conferences give him the MEETUPS he asked for and jobs gives full-time roles — all
# through the adapter we already had, so neither needed a new scraper. Categories returning 0
# (webinars, courses, mentorships, cultural-events) are left out rather than fetched pointlessly.
UNSTOP_CATEGORIES = ("hackathons", "internships", "competitions", "scholarships",
                     "jobs", "workshops", "conferences")
# Singular labels for the ones whose plural does not simply lose an "s".
UNSTOP_LABELS = {"conferences": "conference"}
# We used to take the top 8 per category, once. Measured against the live API that was 4% of
# open hackathons and 1.3% of open competitions — which is exactly how "Fund My Crazy" (Google
# Gemini, Rs 1 crore, listed on Unstop) was never seen: it sat in the other 98.7%.
#
# The API is paginated and free, so we now read several pages. This does NOT cost more LLM
# quota — llm_scorer caps itself at LLM_MAX_ITEMS and picks the best of what it is given, so a
# wider net only improves what that cap gets to choose from. config.INTAKE_BUDGET is the
# downstream guard for everything else.
UNSTOP_PER_CATEGORY = 30
UNSTOP_PAGES = 3


def _elig_text(raw) -> str:
    """Unstop returns eligibility as a JSON blob. Dumping it raw wastes tokens and reads like
    noise; parsed, it is one of the most useful signals we have - it is what lets the scorer's
    eligibility gate correctly reject school-only or PhD-only listings."""
    if not raw:
        return ""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return _strip(raw)[:200]
    if not isinstance(data, dict):
        return _strip(str(data))[:200]

    bits = []
    for key, label in (("sector", "open to: "), ("others", ""), ("experience", "experience: ")):
        vals = [str(v) for v in (data.get(key) or []) if v and str(v) != "all"]
        if vals:
            bits.append(label + ", ".join(vals[:4]))
    courses, years = [], set()
    if "allCourses" in (data.get("engineering") or []):
        courses.append("allEngineering")           # every engineering course, B.Tech included
    for group in ("engineering", "bSchools", "arts", "medicine", "law", "others"):
        for entry in data.get(group) or []:
            if not isinstance(entry, dict):
                continue
            c = str(entry.get("course") or "")
            if c and c not in courses:
                courses.append(c)                  # engineering first: it is the group that decides
            for y in entry.get("passoutYear") or []:
                if str(y) != "all":
                    years.add(str(y))
    for y in data.get("studentPassoutYearsSelected") or []:     # e.g. [2027, 2028, 2029, 2030]
        if str(y).isdigit():
            years.add(str(y))
    # This line used to be `sorted(courses)[:6]`. Alphabetically, btech comes after artsOthers, ba,
    # barch, bba, bca and bdes — so it was cut from nearly every list, and the eligibility check
    # read "courses: artsOthers, ba, barch, bba, bca, bdes" as "not open to B.Tech" and hid 33 real
    # internships and hackathons from him. Engineering first now, and a cut list SAYS it was cut.
    # Short, decisive fields first — who, experience, passout — and the long course list last, so the
    # 200-character cap in the description never cuts "open to: fresher" down to "open to: fr" again.
    if years:
        bits.append("passout: " + ", ".join(sorted(years)))
    if courses:
        more = len(courses) - 6
        bits.append("courses: " + ", ".join(courses[:6]) + (f" (+{more} more)" if more > 0 else ""))
    return "; ".join(bits)[:220]


def _unstop_deadline(o: dict):
    """The registration deadline Unstop hands us in every listing. The old parser ignored it,
    which is why only 9% of the whole corpus ever had a deadline to score against."""
    reg = o.get("regnRequirements") or {}
    for raw in (reg.get("end_regn_dt"), o.get("end_date")):
        if not raw:
            continue
        try:
            return _closing_day(datetime.fromisoformat(str(raw)).isoformat())
        except (ValueError, TypeError):
            continue
    return None


def _unstop_pay_location(o: dict) -> dict:
    """Pull PAY and PLACE out of the listing — the two facts that decide whether a paid role in a
    specific city is even worth reading. Both were being discarded, same as the deadline was.

    `jobDetail` carries min_salary / max_salary / currency / locations / type (wfh|in_office).
    Returns {pay_min, pay_max, remote, cities} with pay normalised to RUPEES PER MONTH.

    NOTE on `isPaid`: do not use it. Measured across 235 live listings it was false/absent on
    every single one, including listings quoting a 25,000/month stipend. A filter built on it
    would reject everything. `max_salary > 0` is the honest signal.

    ponytail: annual-vs-monthly is a threshold heuristic (>= 100000 means annual CTC), because
    the API does not say which unit it used. Internship stipends are monthly and job salaries
    are usually annual, so the split is right for the common case and wrong for a 1.2L/yr job.
    Upgrade path: read `subtype` per listing if that ever matters more than it does now."""
    jd = o.get("jobDetail") or {}
    cities = [str(c).strip() for c in (jd.get("locations") or []) if c]
    if not cities:
        cities = [str(l.get("city", "")).strip() for l in (o.get("locations") or [])
                  if isinstance(l, dict) and l.get("city")]

    def per_month(v):
        try:
            n = int(v or 0)
        except (TypeError, ValueError):
            return 0
        return round(n / 12) if n >= 100_000 else n

    # `region` is "online" on every internship and job (60 of 60 live, Sep 2026) — it is how you
    # register. Where the work happens is `jobDetail.type`: wfh, in_office, hybrid or on_field. Reading
    # region made 33 in-office roles "remote", so the Mumbai lever never fired on a Mumbai job. Region
    # only decides for listings with no jobDetail type: hackathons and other events.
    jtype = str(jd.get("type") or "").lower()
    remote = jtype == "wfh" if jtype else str(o.get("region", "")).lower() == "online"
    return {
        "pay_min": per_month(jd.get("min_salary")),
        "pay_max": per_month(jd.get("max_salary")),
        "remote": remote,
        "cities": [c for c in cities if c],
    }


def _unstop_description(o: dict, label: str, region: str, tag_text: str) -> str:
    """A real description built from fields the API already returns: event details, prize money,
    eligibility and team size. The old code synthesised '<label> | <region> | India | tags: ' -
    about 34 characters - so the ranker was effectively judging on the title alone."""
    parts = [f"{label} | {region or 'India'}"]
    if tag_text:
        parts.append(f"tags: {tag_text}")

    # Pay and place, stated plainly. In the text as well as in `raw` so the LLM scorer and the
    # brief can both see it, not just the target filter.
    pl = _unstop_pay_location(o)
    if pl["pay_max"]:
        lo, hi = pl["pay_min"], pl["pay_max"]
        parts.append(f"Pay: Rs {lo:,}-{hi:,}/month" if lo and lo != hi else f"Pay: Rs {hi:,}/month")
    if pl["cities"]:
        parts.append("Location: " + ", ".join(pl["cities"][:4]))
    if pl["remote"]:
        parts.append("Remote/WFH")

    reg = o.get("regnRequirements") or {}
    elig = _elig_text(reg.get("eligibility"))
    if elig:
        parts.append(f"Eligibility: {elig[:200]}")
    lo, hi = reg.get("min_team_size"), reg.get("max_team_size")
    if lo or hi:
        parts.append(f"Team size: {lo or 1}-{hi or lo}")

    cash = 0
    for p in o.get("prizes") or []:
        try:
            cash = max(cash, int(p.get("cash") or 0))
        except (TypeError, ValueError):
            continue
    if cash:
        # Also feeds the rule scorer's "prize/stipend mentioned" point, which could never fire
        # before because the synthetic description contained no money at all.
        parts.append(f"Prize: cash {cash}")

    skills = [s.get("name", "") if isinstance(s, dict) else str(s)
              for s in (o.get("required_skills") or [])]
    skills = [s for s in skills if s]
    if skills:
        parts.append("Skills: " + ", ".join(skills[:8]))

    org = _unstop_org(o)
    if org:
        parts.append(f"By {org}")

    details = _strip(o.get("details") or "")
    if details:
        parts.append(details[:700])
    return " | ".join(parts)


def _unstop_org(o: dict) -> str:
    return ((o.get("organisation") or {}).get("name") or "").strip() if isinstance(o.get("organisation"), dict) else ""


def _unstop_page(category: str, page: int) -> list:
    """One page of listings, or [] when the page is past the end."""
    resp = requests.get(
        UNSTOP_API, headers={**_HEADERS, "Accept": "application/json"},
        params={"opportunity": category, "page": page,
                "per_page": UNSTOP_PER_CATEGORY, "oppstatus": "open"},
        timeout=config.REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json().get("data", {})
    listings = data.get("data") if isinstance(data, dict) else data
    return listings or []


def _fetch_unstop_category(category: str) -> list[Opportunity]:
    listings: list = []
    for page in range(1, UNSTOP_PAGES + 1):
        try:
            batch = _unstop_page(category, page)
        except requests.RequestException:
            break  # keep whatever earlier pages gave us; a partial read beats none
        if not batch:
            break  # ran off the end of this category
        listings.extend(batch)

    # hackathons -> hackathon, internships -> internship, conferences -> conference
    label = UNSTOP_LABELS.get(category, category.rstrip("s"))
    items: list[Opportunity] = []
    for o in listings:
        seo = o.get("seo_url") or ""
        url = seo if seo.startswith("http") else f"https://unstop.com/{o.get('public_url', '')}"
        region = o.get("region", "")
        tags = o.get("tags") or []
        tag_text = ", ".join(t.get("name", "") for t in tags if isinstance(t, dict) and t.get("name"))
        items.append(
            Opportunity(
                title=_strip(o.get("title")),
                url=url,
                source="unstop",
                description=_unstop_description(o, label, region, tag_text),
                deadline=_unstop_deadline(o),
                native_id=str(o.get("id", "")),
                tags=[label],
                # company → facts.company in history (4 Nov): Unstop titles rarely name the employer, so
                # EDI's "did I apply to Zenotalent?" had only the URL slug to match.
                raw={"status": o.get("status"), "region": region, "category": category, "company": _unstop_org(o),
                     "posted": o.get("approved_date"),     # when Unstop published it; updated_at moves on edits
                     "registrations": o.get("registerCount"), "views": o.get("viewsCount"),
                     **_unstop_pay_location(o)},
            )
        )
    return items


def fetch_unstop_jobs() -> list[Opportunity]:
    """Internships and jobs only: the hourly fresh watcher's slice of Unstop (2 categories, not 8)."""
    return [it for c in ("internships", "jobs") for it in _fetch_unstop_category(c)]


def fetch_unstop() -> list[Opportunity]:
    """Open opportunities across Unstop categories, deduped by id."""
    seen: set[str] = set()
    items: list[Opportunity] = []
    for category in UNSTOP_CATEGORIES:
        try:
            for it in _fetch_unstop_category(category):
                if it.native_id and it.native_id in seen:
                    continue
                seen.add(it.native_id)
                items.append(it)
        except requests.RequestException:
            continue  # this category failed; keep the others
    return items


if __name__ == "__main__":
    from filters.scorer import score_item

    print("===== Devpost =====")
    dp = fetch_devpost()
    for o in dp:
        o.score = score_item(o)
    for o in sorted(dp, key=lambda x: x.score, reverse=True):
        dl = f"deadline {o.deadline}" if o.deadline else "no deadline"
        print(f"  [{o.score}] {o.title[:50]}  ({dl})")

    print(f"\n===== Devfolio ({len(fetch_devfolio())} upcoming) =====")
    df = fetch_devfolio()
    for o in df:
        o.score = score_item(o)
    for o in sorted(df, key=lambda x: x.score, reverse=True)[:12]:
        loc = o.raw.get("country") or ("online" if o.raw.get("is_online") else "?")
        print(f"  [{o.score}] {o.title[:40]:40}  start/deadline {o.deadline}  ({loc})")
