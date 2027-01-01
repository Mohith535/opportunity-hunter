"""
PREP SHEET: what a hackathon, contest or program needs instead of a resume (1 Jan 2027).

    dates       worked back from the day it closes: team, idea, registration, each round
    the prizes  with pre-placement interviews and internships first (8 of 40 Unstop events that day had one)
    a start     which of his projects is closest to the theme, in his own words

Everything comes from the organiser's own record (resume/apply.fetch_full_jd) and career_profile.json. No model
writes any of it, and what the organiser doesn't state is said to be unstated.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KINDS = {"hackathon", "contest", "program", "scholarship", "grant", "startup", "ambassador"}
BUILDS = {"hackathon", "contest"}


def _d(ts) -> date | None:
    from sources.hackathons import _ist_date  # noqa: PLC0415
    return _ist_date(ts)


def day(d: date) -> str:
    return f"{d.day} {d:%b}"


def money(amount, currency: str = "INR") -> str:
    """₹1,20,000 the way it is written in India; any other currency as it stands."""
    n = f"{int(amount):,}"
    if currency != "INR":
        return f"{currency} {n}"
    s = str(int(amount))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        head, tail = head[:-2], head[-2:] + "," + tail
    return "₹" + (f"{head},{tail}" if head else tail)


def steps(today: date, closes: date | None, starts: date | None, team: tuple, rounds: list, builds: bool = True) -> list[tuple[date, str]]:
    """(day, what to do), soonest first. Nothing lands before today: a listing found a day before it closes
    gets "register" first and everything else after it."""
    out, verb = [], "register" if builds else "apply"
    if closes:
        need = team[0] - 1 if team and team[0] else 0
        early = lambda n: max(today, closes - timedelta(days=n))   # noqa: E731
        if (closes - today).days <= 1:
            out.append((today, f"{verb.capitalize()} first. It closes " + ("tonight." if closes == today else "tomorrow night.")))
            if need:
                out.append((today, f"You need {need} more {'person' if need == 1 else 'people'} on the team. Ask now."))
        else:
            if need:
                out.append((early(7), f"Find {need} more {'person' if need == 1 else 'people'}. Agree who registers."))
            out.append((early(4 if builds else 14), "Write the one-page idea below and let one person poke holes in it." if builds
                        else "Finish a first draft of the application and let one person read it."))
            out.append((early(2), f"{verb.capitalize()}. Don't leave the form for the last evening."))
            out.append((closes, f"Last day to {verb}."))
    for title, a, b in rounds:
        if b and b >= today:
            out.append((max(a or b, today), f"{title}: {day(a) + ' to ' if a and a != b else ''}{day(b)}."))
    if starts and starts >= today:
        if builds and (starts - today).days > 2:
            out.append((starts - timedelta(days=2), "Empty repo, API keys and a page that deploys: ready before it starts."))
        out.append((starts, "It starts."))
    return sorted(out, key=lambda s: s[0])


def closest_projects(profile: dict, text: str, n: int = 2) -> list[tuple[str, str, str]]:
    """(name, his line about it, the words it shares with this event). His own resume projects only."""
    from .generate import LEXICON, _present, _relevance  # noqa: PLC0415
    low, out = (text or "").lower(), []
    for p in profile.get("projects") or []:
        if not p.get("x_tagline"):
            continue
        mine = " ".join([p["x_tagline"], p.get("x_techline") or "", *(p.get("highlights") or []), *(p.get("keywords") or [])]).lower()
        shared = [t for t in LEXICON if (len(t) > 2 or t in ("ai", "ml")) and _present(t, low) and _present(t, mine)][:4]
        out.append((_relevance(p, low), p.get("x_resume_name") or p["name"], p["x_tagline"], ", ".join(shared)))
    return [x[1:] for x in sorted(out, key=lambda x: -x[0])[:n]]


def build(item: dict, full: dict, verdict, profile: dict, today: date | None = None) -> tuple[str, str]:
    """(the sheet in Markdown, the Telegram caption as plain text)."""
    from filters.focus import kind_of  # noqa: PLC0415
    from sources.hackathons import _closing_day  # noqa: PLC0415
    from .apply import _as_opp  # noqa: PLC0415
    today = today or _d(datetime.now(timezone.utc).isoformat())          # the Indian day, also on a cloud runner
    opp, ev = _as_opp(item), full.get("event") or {}
    kind, starts = kind_of(opp), _d(ev.get("starts"))
    closes, builds = _closing_day(full.get("closes")) or opp.deadline, kind in BUILDS     # a saved date can be days old
    lo, hi = (list(ev.get("team") or []) + [0, 0])[:2]
    team = "alone" if hi == 1 else f"team of {lo}–{hi}" if hi and lo != hi else f"team of {hi}" if hi else ""
    rounds = [(t, _d(a), _d(b)) for t, a, b in ev.get("rounds") or []]
    place = full.get("location") or (item.get("facts") or {}).get("location") or ("online" if (item.get("facts") or {}).get("remote") else "")
    left = (closes - today).days if closes else None
    when = "" if closes is None else f"closes {day(closes)}" + (" (today)" if left == 0 else " (tomorrow)" if left == 1 else f" ({left} days)" if left > 0 else " (closed)")
    title, prizes = item.get("title", ""), list(ev.get("prizes") or [])
    facts = [x for x in (when, f"starts {day(starts)}" if starts else "", place, team) if x]
    near = closest_projects(profile, f"{title} {full.get('description') or item.get('description', '')}")

    md = [f"# {title}", "", " · ".join(facts), "", item.get("url", ""), "", "## Can you enter?", "", f"{verdict.icon} {verdict.label}"]
    md += [f"- {why}" for level, why in verdict.reasons]
    if place and "online" not in place.lower():
        md.append("- It is in person. Count travel, a place to sleep and the classes you miss before you register.")
    md += ["", "## Dates", ""]
    todo = steps(today, closes, starts, (lo, hi), rounds, builds)
    md += [f"- [ ] **{day(d)}** {what}" for d, what in todo] or ["The organiser states no dates. Open the page and write them here."]
    md += ["", "## What you can win", ""] + ([f"- {p}" for p in prizes[:8]] or ["No prizes are stated in the listing."])
    md += ["", "## Start from something you already built", ""]
    if near and not near[0][2]:
        md += ["The listing names no topic your projects share, so judge the fit yourself.", ""]
    md += [f"- **{name}**: {line}" + (f" (both mention {shared})" if shared else "") for name, line, shared in near] or ["Your profile has no project to show yet."]
    if builds:
        md += ["", "## The idea, on one page", "", "If the first round is an idea or a slide deck, this is it. Two lines each.", "",
               "1. Who has the problem, and what do they do about it today?", "2. What will you show working at the end?",
               "3. What is the one part nobody else will have?", "4. What do you reuse, and what do you build during the event?",
               "5. What could break in the demo, and what will you show if it does?"]
    md += ["", "## Check on the page before you register", "", "- Is there an entry fee? Skip it if there is, unless you chose it."]
    md += (["- Can the team mix colleges and years?"] if hi > 1 else []) + \
          ["- Do the rules allow code you wrote before the event?" if builds else "- What do they ask for: an essay, your marks, a letter? Ask the person writing a letter first."]
    if full.get("description"):
        md += ["", "## What the organiser says", "", full["description"].strip()[:6000]]

    lines = [f"🗺 Prep sheet: {title[:110]}", " · ".join(facts), f"{verdict.icon} {verdict.label}"]
    if prizes:
        lines.append("🏆 " + prizes[0][:140])
    if todo:
        lines.append(f"First: {todo[0][1]}")
    if near and near[0][2]:
        lines.append(f"Start from: {near[0][0]}")
    return "\n".join(md) + "\n", "\n".join(x for x in lines if x)[:1000]
