"""
Opportunity Hunter — entry point, pipeline orchestrator, and scheduler.

Pipeline:  sources -> relevance filter -> score -> dedup -> policy
           -> (notify + TaskFlow dump) -> daily brief -> history

CLI:
    python main.py --now                      run once, full side effects
    python main.py --test                     dry run: no dumps, no phone push
    python main.py --now --sources arxiv       run only the named sources
    python main.py --recap                    re-print the last run's brief
    python main.py                            start the daily scheduler (08:00)
"""

import argparse
import os
import sys
import html
import textwrap
import time
from datetime import date, datetime

import daily_brief
import store
import verifier
import config
from filters import focus, policy
from filters.relevance import is_relevant
from filters.scorer import score_item
from notifiers import telegram
from resume.prep import KINDS as PREP_KINDS
from notifiers.desktop import send_desktop
from notifiers.ntfy import send_phone
from sources import available_sources, get_sources
from taskflow import integration
from util import fetch_status, log, report_degraded


def _gather(source_names, counts=None):
    """Fetch from each enabled source, counting how many succeeded, and name the ones that didn't.
    `counts` is filled with {source: items found, or None when it failed} for health.py."""
    sources = get_sources(source_names)
    items, ok, degraded = [], 0, {}
    for name, fetch_fn in sources.items():
        results, status = fetch_status(name, fetch_fn)
        if status == "ok":
            ok += 1
        else:
            degraded[name] = status
        if counts is not None:
            counts[name] = None if status == "error" else len(results)
        items.extend(results)
    report_degraded(degraded, len(sources))
    return items, ok, len(sources)


def _deadline_phrase(item) -> str:
    """Human deadline countdown, e.g. 'today', 'tomorrow', '5 days left', '12 Jul'."""
    if not item.deadline:
        return ""
    days = (item.deadline - date.today()).days
    if days < 0:
        return "closed"
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    if days <= 14:
        return f"{days} days left"
    return item.deadline.strftime("%d %b")


# Category emoji per source — tells you the TYPE of opportunity at a glance,
# independent of the score tier (the closest thing to colour a push allows).
_CATEGORY_EMOJI = {
    "devpost": "🏆", "devfolio": "🏆", "mlh": "🏆",   # 🏆 Hackathon
    "unstop": "💼",                                    # 💼 Student program / fellowship
    "internships": "🏢",                               # 🏢 Internship (aggregator, verified)
    "programs": "🎓",                                  # 🎓 Flagship program (curated)
    "clist": "💻", "kaggle": "💻",                     # 💻 Coding contest
    "arxiv": "📄",                                     # 📄 Research paper
    "github": "🔧",                                    # 🔧 Trending repo
    "reddit": "💬", "hackernews": "💬",                # 💬 Discussion
}


def _cat_emoji(source: str) -> str:
    return _CATEGORY_EMOJI.get(source, "📌")


def _md_link(it, no_deadline: str = "rolling") -> str:
    """A Markdown line: category emoji + clickable link + deadline suffix.

    Titles are shortened at a word boundary (textwrap.shorten), never mid-word.
    Items without a parsed deadline get the `no_deadline` fallback so every line
    has a consistent suffix.
    """
    text = textwrap.shorten(it.title, width=42, placeholder="…")
    text = text.replace("[", "(").replace("]", ")")        # keep link text valid
    url = it.url.replace("(", "%28").replace(")", "%29")
    suffix = _deadline_phrase(it) or no_deadline
    return f"{_cat_emoji(it.source)} [{text}]({url}) — {suffix}"


def _by_deadline(items):
    from datetime import date as _date
    return sorted(items, key=lambda it: (it.deadline or _date.max,
                                          -policy.effective_score(it)))


def _item_block(it, with_plan: bool) -> str:
    """One push block: the clickable link, the LLM 'why it matters' line, and —
    for the elite items — the suggested mini action plan as a numbered list."""
    parts = [_md_link(it)]
    if it.ai_summary:
        parts.append(f"_{it.ai_summary}_")                      # why it matters
    if with_plan and it.action_plan:
        parts.append("  \n".join(f"{n}. {step}"
                                 for n, step in enumerate(it.action_plan, 1)))
    return "  \n".join(parts)


def _format_main(critical, high, cap=6) -> str:
    """Main-push body: CRITICAL + HIGH only, max `cap` combined, soonest first.

    Each item shows its 'why it matters' line; CRITICAL items also show their
    action plan. Tiers are separated by blank lines for CommonMark spacing."""
    pool = _by_deadline(critical + high)
    selected = pool[:cap]
    crit = [i for i in selected if policy.classify(policy.effective_score(i)) == "CRITICAL"]
    hi = [i for i in selected if policy.classify(policy.effective_score(i)) == "HIGH"]

    blocks = []
    if crit:
        body = "\n\n".join(_item_block(i, with_plan=True) for i in crit)
        blocks.append("🔥 **CRITICAL**\n\n" + body)
    if hi:
        body = "\n\n".join(_item_block(i, with_plan=False) for i in hi)
        blocks.append("⚡ **HIGH**\n\n" + body)
    body = "\n\n".join(blocks)

    remaining = len(pool) - len(selected)
    if remaining > 0:
        body += f"\n\n_+{remaining} more — open Nova Scout_"
    return body.strip()


def _format_learning(items, cap=3) -> str:
    """Low-priority body: top `cap` medium/low items + a single count line."""
    ordered = _by_deadline(items)
    body = "  \n".join(_md_link(i, no_deadline=i.source) for i in ordered[:cap])
    rest = len(ordered) - cap
    if rest > 0:
        body += f"\n\n_+{rest} more research/contest items today_"
    return body.strip()


def _actions_header(items) -> str:
    """ntfy 'Actions' header: a tap-to-open 'view' button for the top 3 items.

    Must be ASCII (HTTP headers are latin-1) and free of the ',' / ';' that
    delimit the short action format, so labels are sanitized.
    """
    actions = []
    for it in sorted(items, key=policy.effective_score, reverse=True)[:3]:
        if not it.url:
            continue
        label = it.title.encode("ascii", "ignore").decode()
        for ch in (",", ";", '"', "'"):
            label = label.replace(ch, " ")
        label = " ".join(label.split())[:22] or it.source
        actions.append(f"view, {label}, {it.url}, clear=true")
    return "; ".join(actions)


def _tg_escape(s: str) -> str:
    return html.escape(s or "")


def _telegram_digest(crit, high, cap=6):
    """Build the Telegram message (HTML) + inline keyboard for the urgent set.
    Each item gets an 'Open' (link) and a 'Plan in TaskFlow' (callback) button;
    the callback carries the dedup_key so the listener can find and dump it."""
    pool = _by_deadline(crit + high)[:cap]
    parts, buttons = [], []

    def _block(label, items):
        if not items:
            return
        parts.append(label)
        for it in items:
            dl = _deadline_phrase(it) or "rolling"
            title = _tg_escape(textwrap.shorten(it.title, width=60, placeholder="…"))
            from filters.fresh import badge as _badge
            new = _badge(it)
            seg = f"{_cat_emoji(it.source)} <b>{title}</b> — {dl}" + (f" · <b>{new}</b>" if new else "")
            try:
                from filters.pitch import pitch as _pitch
                hook = _pitch(it, personal=True)      # his chat is private: his floor and fit belong here
            except Exception:  # noqa: BLE001
                hook = ""
            if hook:
                seg += "\n   " + _tg_escape(hook).replace("\n", " · ")
            if it.ai_summary:
                seg += f"\n   <i>{_tg_escape(it.ai_summary)}</i>"
            sure = str((it.raw or {}).get("checked") or "")       # says so only when it was tried
            if sure:
                seg += "\n   Couldn't open the full posting" if sure == "failed" else "\n   ✔ Full posting read today"
            parts.append(seg)
            key = it.dedup_key()
            row1 = []
            if it.url:
                row1.append({"text": "🔗 Open", "url": it.url})
            row1.append({"text": "➕ Plan", "callback_data": f"plan:{key}"})
            row1.append({"text": "✍️ Draft", "callback_data": f"draft:{key}"})
            # One tap -> the Cloudflare bot starts the cloud build -> resume + job file arrive here.
            from filters import target as _t
            if focus.kind_of(it) in _t.EMPLOYMENT_KINDS:
                row1.append({"text": "📦 Pack", "callback_data": f"pack:{key}"})
            elif focus.kind_of(it) in PREP_KINDS:
                row1.append({"text": "🗺 Prep", "callback_data": f"pack:{key}"})
            buttons.append(row1)
            # Application-tracker row: act on it and the agent remembers.
            buttons.append([
                {"text": "✅ Applied", "callback_data": f"applied:{key}"},
                {"text": "⏭ Skip", "callback_data": f"skip:{key}"},
                {"text": "⏰ Remind", "callback_data": f"remind:{key}"},
            ])

    _block("🔥 <b>CRITICAL</b>", [i for i in pool
                                  if policy.classify(policy.effective_score(i)) == "CRITICAL"])
    _block("⚡ <b>HIGH</b>", [i for i in pool
                             if policy.classify(policy.effective_score(i)) == "HIGH"])
    return "\n\n".join(parts), buttons


def _notify(new_items, test):
    """Send a focused main push (CRITICAL+HIGH) plus a separate low-priority
    learning push (medium/low), to phone + desktop + Telegram (two-way)."""
    if not new_items:
        return
    from collections import Counter

    def _lvl(it):
        return policy.classify(policy.effective_score(it))

    crit = [i for i in new_items if _lvl(i) == "CRITICAL"]
    high = [i for i in new_items if _lvl(i) == "HIGH"]
    medium = [i for i in new_items if _lvl(i) == "MEDIUM"]
    learning = [i for i in new_items if _lvl(i) in ("MEDIUM", "LOW")]

    # Title = short, useful stat line (NOT repeated in the body).
    stat = []
    if crit:
        stat.append(f"{len(crit)} Critical")
    if high:
        stat.append(f"{len(high)} High")
    if medium:
        stat.append(f"{len(medium)} worth a look")
    stat_line = " · ".join(stat) or f"{len(new_items)} new opportunities"

    src_line = " · ".join(f"{s} {n}" for s, n in Counter(it.source for it in new_items).most_common())
    send_desktop("Opportunity Hunter", f"{len(new_items)} new — {src_line}")
    if test:  # --test suppresses phone pushes
        return

    # 1) MAIN push — CRITICAL + HIGH only, with top-3 action buttons.
    if crit or high:
        prio, tags = ("urgent", "fire") if crit else ("high", "zap")
        top = max(crit + high, key=policy.effective_score)
        send_phone(stat_line, _format_main(crit, high),
                   priority=prio, tags=tags, click=top.url,
                   actions=_actions_header(crit + high), markdown=True)

    # 2) LEARNING push — medium/low, low priority, separate notification.
    if learning:
        send_phone(f"{len(learning)} more to explore", _format_learning(learning),
                   priority="low", tags="books", markdown=True)

    # 3) TELEGRAM (two-way) — the urgent set with tap-to-act buttons. Tapping
    # "Plan in TaskFlow" is handled by telegram_listener.py running locally.
    if telegram.is_configured() and (crit or high):
        text, buttons = _telegram_digest(crit, high)
        head = f"<b>{_tg_escape(stat_line)}</b>\n\n{text}"
        # Telegram refuses a whole message over one bad tag; the digest must never be lost to the extra line.
        if not telegram.send_telegram(f"{head}\n\n{_posts_line()}", buttons=buttons):
            telegram.send_telegram(head, buttons=buttons)
        # EDI, his one chat, gets one line; the list and its buttons stay here.
        top = max(crit + high, key=policy.effective_score)
        telegram.tell("digest", f"🌅 OPH found {_tg_escape(stat_line)} today. Top: <b>{_tg_escape(top.title[:90])}</b>. "
                                "The full list is in OPH's chat.", fallback=False)


def fresh_alert(it) -> tuple[str, list]:
    """One loud message for one just-posted role: when, what, why him, and the buttons to act now."""
    from filters import fresh as _fresh
    from filters.pitch import pitch as _pitch
    try:
        hook = _pitch(it, personal=True)
    except Exception:  # noqa: BLE001 — a pitch never blocks an alert
        hook = ""
    when = _fresh.badge(it).replace("🆕 ", "") or "just now"
    name = f"<b>{_tg_escape(it.title[:110])}</b>"
    if it.url:   # the title is the link too: EDI's chat keeps tap buttons only, not 🔗 Open
        name = f'<a href="{_tg_escape(it.url)}">{name}</a>'
    text = (f"🚨🆕 <b>FRESH — {_tg_escape(when.upper())}</b>\n{name}"
            + (f"\n{_tg_escape(hook).replace(chr(10), ' · ')}" if hook else "")
            + (f"\n<i>{_tg_escape(it.ai_summary)}</i>" if it.ai_summary else "")
            + ("\n⚠ Check first: its rules aren't stated, or it's abroad. Ask if they take students from India."
               if "eligibility:verify" in it.tags else "")
            + "\n\n⏱ Apply today: early applications are read first.")
    key = it.dedup_key()
    row = ([{"text": "🔗 Open", "url": it.url}] if it.url else []) + [{"text": "📦 Pack", "callback_data": f"pack:{key}"}]
    return text, [row, [{"text": "✅ Applied", "callback_data": f"applied:{key}"},
                        {"text": "⏭ Skip", "callback_data": f"skip:{key}"}]]


def _notify_fresh(items, test):
    """Each fresh role is its own message, so a just-posted one never hides inside a list."""
    sent = 0
    for it in items:
        text, buttons = fresh_alert(it)
        if test:
            log(f"[fresh] would alert: {it.title[:60]}" if not config.PUBLIC_LOGS else "[fresh] would alert 1")
        elif telegram.tell("fresh", text, buttons):
            sent += 1
    if items and not test:
        log(f"[fresh] sent {sent} of {len(items)} alerts")     # a count, never a title: the log is public


def fresh_pick(items, checked: dict) -> list:
    """The watcher's candidates for the model: employment roles the employer posted in the last
    FRESH_HOURS that already score HIGH, best first, and not one the model turned down this window."""
    from filters import fresh as _fresh
    from filters import target as _t
    return sorted((i for i in items if focus.kind_of(i) in _t.EMPLOYMENT_KINDS and _fresh.is_fresh(i)
                   and policy.effective_score(i) >= config.HIGH_SCORE and i.dedup_key() not in checked),
                  key=policy.effective_score, reverse=True)[:FRESH_MAX + 3]   # the model may drop some


def _posts_line() -> str:
    """Today's "hiring intern" posts, as links (4 Nov). His first non-remote target city joins them;
    the message goes to his private chat only, never to a log."""
    from filters import target as _t
    from resume.outreach import hiring_posts
    city = next((c for c in (_t.load().get("locations") or []) if c and c.lower() != "remote"), "")
    links = " · ".join(f'<a href="{_tg_escape(u)}">{_tg_escape(lbl)}</a>' for lbl, u in hiring_posts(city.title()))
    return f"🔎 Hiring posts, last 24 h: {links}" + (f"\n{_t.date_passed()}" if _t.date_passed() else "")


def _show_target(target) -> None:
    """`--target`: what is currently being aimed at, and where to change it."""
    synced = target.sync_with_bot()
    if synced:
        print(f"  (phone copy: {synced})")
    t = target.load()
    if not t:
        print("No standing target.\n")
        print(f"  Create one:  copy hunt_target.example.json -> hunt_target.json")
        print(f"  Location:    {target.TARGET_FILE}")
        print("  That file is gitignored, so your goal stays off GitHub.")
        return
    print(f"\nSTANDING TARGET — every hunt applies this, no flags needed\n{'=' * 60}")
    print(f"  Goal      {t.get('goal') or '(none written)'}")
    print(f"  By        {target.describe().split('[')[-1].rstrip(']') if t.get('by') else '(open-ended)'}")
    print(f"  Hunting   {', '.join(target.focus_kinds()) or '(everything)'}")
    print(f"  Locations {', '.join(str(c) for c in (t.get('locations') or [])) or '(anywhere)'}")
    floor = t.get("min_pay_per_month")
    print(f"  Pay floor {f'Rs {int(floor):,}/month' if floor else '(none)'}"
          + ("  (unpaid listings pushed down)" if t.get("require_pay") else ""))
    print(f"\n  Edit      {target.TARGET_FILE}")
    print("  Phone     /target in Telegram  (whichever copy changed last wins)")
    print("  Cloud     py sync_secrets.py   (sends this file to the bot and the fallback secret)")
    print(f"  Skip once py main.py --now --no-target")
    print(f"  Turn off  set \"active\": false\n")


def _rotate_by_kind(items: list, budget: int) -> list:
    """Take `budget` items without letting one category swallow the lot.

    Ranking purely by score looked correct until we widened intake and watched it happen:
    Unstop alone has ~687 open internships, so a straight top-60 came back as sixty sales and
    marketing internships, and the two hackathons that mattered were 61st and 74th. That is
    precisely the "I am drowning in internships and missing the good stuff" failure.

    So the budget is shared. Each kind is sorted by score and we take one from each in turn,
    strongest kind first. A category with depth still wins more slots overall — it just cannot
    take every slot before another category gets its first."""
    if budget <= 0:
        return []
    by_kind: dict[str, list] = {}
    for it in items:
        by_kind.setdefault(focus.kind_of(it), []).append(it)
    for bucket in by_kind.values():
        bucket.sort(key=lambda it: it.score, reverse=True)

    queues = sorted(by_kind.values(), key=lambda b: b[0].score, reverse=True)
    chosen: list = []
    while len(chosen) < budget and any(queues):
        for q in queues:
            if not q:
                continue
            chosen.append(q.pop(0))
            if len(chosen) >= budget:
                break
    return chosen


def _fill_budget(items: list, budget: int) -> list:
    """Choose which `budget` items get the expensive treatment (verification, LLM, history).

    With a focus set, most of the budget is RESERVED for what he asked to hunt — otherwise
    "find me more interns" would still return an even spread across every kind, which is the
    opposite of what he asked for. The remainder goes to everything else, still rotated by kind
    so the "also worth your time" zone stays varied rather than being one category again.
    Unused focus budget spills over, so asking for a niche with only three live items does not
    waste fifty-seven slots."""
    if not focus.active():
        return sorted(_rotate_by_kind(items, budget), key=lambda it: it.score, reverse=True)

    on_topic, other = focus.split(items)
    share = max(1, round(budget * getattr(config, "FOCUS_SHARE", 0.70)))
    picked_on = _rotate_by_kind(on_topic, share)
    picked_other = _rotate_by_kind(other, budget - len(picked_on))
    return sorted(picked_on + picked_other, key=lambda it: it.score, reverse=True)


def _fold_copies(items: list) -> tuple[list, int]:
    """One posting, one entry. The same job arrives through two sources (Cloudflare's intern via
    SimplifyJobs AND its own Greenhouse board), or twice from one (West Monroe x3): 20 of 481 job items
    in 14 runs (21 Oct), each eating an intake slot. Folded only when company, exact title AND place
    match — TikTok's five "ML Engineer Intern" postings are different teams and stay apart. The
    company's own board (source "ats") is kept over an aggregator; then the higher score.
    A hackathon on both MLH and Devfolio has no company: the title alone matches, and Devfolio is kept,
    because it states the day registration closes."""
    import re as _re
    def key(it):
        raw = getattr(it, "raw", None) or {}
        co = str(raw.get("company") or "").strip().lower()
        if not co and it.source not in ("mlh", "devfolio"):
            return None
        # The boards write "Software Engineer Intern — Cloudflare", SimplifyJobs "Cloudflare — Software
        # Engineer Intern": the company is dropped from whichever side carries it.
        parts = [p for p in _re.split(r"\s+—\s+", it.title or "") if p.strip().lower() != co]
        title = _re.sub(r"[^a-z0-9]+", " ", " ".join(parts).lower()).strip()
        where = _re.sub(r"[^a-z0-9]+", " ", str(raw.get("location") or "").lower()).strip() if co else ""
        return co, title, where
    best: dict = {}
    order = []
    for it in items:
        k = key(it)
        if k is None:
            order.append(it)
            continue
        cur = best.get(k)
        if cur is None:
            best[k] = it
            order.append(k)
        elif (it.source in ("ats", "devfolio"), it.score) > (cur.source in ("ats", "devfolio"), cur.score):
            best[k] = it
    out = [best[x] if isinstance(x, tuple) else x for x in order]
    return out, len(items) - len(out)


def _flag_fees(items: list) -> int:
    """A job or internship that charges the candidate (a "training fee", "registration fee", a refundable
    deposit) drops to 2/10, is tagged fee-risk and says why on its card. The same tells the inbox uses
    (inbox.scan.scam_tell); a hackathon's entry fee is real, so only employment kinds are judged. Measured
    31 Dec: 2 such listings in 9,824 — "Industry Training & Internship Program" (₹8,000–12,000, non-
    refundable) and a Full Stack internship with a ₹6,000 training fee, which the model had scored 5/10."""
    from filters import target as _t
    from inbox.scan import scam_tell
    n = 0
    for it in items:
        if focus.kind_of(it) not in _t.EMPLOYMENT_KINDS:
            continue
        why = scam_tell(it.title, it.description or "")
        if not why:
            continue
        it.score = min(it.score, 2)
        if it.ai_score >= 0:
            it.ai_score = min(it.ai_score, 2)
        if "fee-risk" not in it.tags:
            it.tags.append("fee-risk")
        it.ai_summary = (f"⚠ Likely pay-to-work: {why}" + (f" · {it.ai_summary}" if it.ai_summary else ""))[:140]
        n += 1
    return n


def _drop_ineligible(items: list) -> tuple[list, dict]:
    """(items he can apply to, {category: count} of the ones he cannot). A no-op without a career
    profile: the verdict needs his graduation year and course, and in a fresh clone of this public
    repo the only facts available would be somebody else's defaults."""
    if not getattr(config, "HIDE_INELIGIBLE", True) or not items:
        return items, {}
    from collections import Counter
    try:
        from resume.apply import _candidate, _profile, eligibility_of
        from resume.eligibility import reason_bucket
    except ImportError:
        return items, {}
    prof = _profile()
    if not prof.get("education"):
        return items, {}
    cand = _candidate(prof)
    from filters import focus, target
    from resume.eligibility import capped
    kept, why = [], Counter()
    for it in items:
        v = eligibility_of(it.to_dict(), None, cand)
        if v.level == "NO":
            why[reason_bucket(next(w for lvl, w in v.reasons if lvl == "NO"))] += 1
            continue
        # A 9-10 means "go": for a job that needs a verdict saying he can apply. StackAdapt reached
        # him as 10/10 beside "RULES NOT STATED". Unknown stays visible, at most an 8, and says so.
        new = capped(it.score, v, focus.kind_of(it) in target.EMPLOYMENT_KINDS)
        it.score = min(it.score, new)
        # Tagged whenever its rules need checking, capped or not: Shield AI's 7/10 Dallas internship
        # (4 Nov) went out as a fresh alert with no word that abroad means "ask if they take you".
        if v.level in ("CHECK", "NOT_STATED") and focus.kind_of(it) in target.EMPLOYMENT_KINDS \
                and "eligibility:verify" not in it.tags:
            it.tags.append("eligibility:verify")
        kept.append(it)
    return kept, dict(why)


FULL_CHECK = ("msft:", "google:", "avature:", "workday:")   # boards whose listing is only a title
FULL_CHECK_MAX = 10                                          # calls a run: these sites rate-limit
# Greenhouse / Lever / Ashby postings — behind SimplifyJobs AND the company boards — have public JSON APIs and
# their own budget. Measured 31 Dec: 17 of 27 such postings ruled him out in words the listing never carried.
OPEN_ATS = ("gh", "lever", "ashby")
OPEN_CHECK_MAX = 25


def _check_full_postings(items: list) -> tuple[list, list]:
    """NEW big-company roles: the posting decides, not the title. Microsoft's "Research Sciences
    INTERN" reached him at 9/10 (21 Oct) — its posting says "pursuing a Master's or a Doctorate".
    Only new items pay for this, at most FULL_CHECK_MAX calls; a failed fetch keeps the item.
    Returns (kept, dropped). The caller marks the dropped ones seen: re-read daily, the same Adobe
    roles would take the 10 calls every morning and no newer role would ever be checked."""
    import time
    try:
        from filters.llm_scorer import role_text
        from resume.apply import _candidate, _profile, ats_native, eligibility_of, fetch_full_jd
    except ImportError:
        return items, []

    def lane(it) -> str:
        native = str(it.native_id or "")
        if native.startswith(FULL_CHECK):
            return "slow"
        return "open" if ats_native({"native_id": native, "url": it.url}).split(":", 1)[0] in OPEN_ATS else ""

    lanes = {id(it): lane(it) for it in items}
    if not any(lanes.values()):
        return items, []
    prof = _profile()
    if not prof.get("education"):
        return items, []
    cand = _candidate(prof)
    left = {"slow": FULL_CHECK_MAX, "open": OPEN_CHECK_MAX}
    no = set()
    for it in sorted(items, key=lambda i: i.score, reverse=True):     # the cap goes to the best first
        ln = lanes[id(it)]
        if not ln or left[ln] <= 0:
            continue
        if str(it.native_id or "").startswith("msft:") and left["slow"] < FULL_CHECK_MAX:
            time.sleep(3)                        # two quick calls got "Please try again later" (22 Oct)
        left[ln] -= 1
        d = it.to_dict()
        full = fetch_full_jd(d)
        if full and eligibility_of(d, full, cand).level == "NO":
            no.add(id(it))
        elif full:                               # for the model, in this run only: raw is not written to history
            it.raw["role_text"] = role_text(full.get("description") or "")
        it.raw["checked"] = date.today().isoformat() if full else "failed"     # the card says how sure it is
    return [i for i in items if id(i) not in no], [i for i in items if id(i) in no]


# The hourly watcher (--fresh, 4 Nov): the sources whose boards say WHEN a role was posted.
FRESH_SOURCES = ["ats", "internships", "remote", "unstop_jobs"]
FRESH_MAX = 5                    # alerts a run; each is its own loud message


def run(source_names=None, test=False, fresh=False):
    """Execute one full hunt. fresh=True is the hourly watcher: only roles the employer posted in the
    last filters.fresh.FRESH_HOURS, that he can apply to and that score HIGH, each sent as its own alert."""
    mode = ("TEST (dry run)" if test else "LIVE") + (" · fresh watcher" if fresh else "")
    log(f"=== Opportunity Hunter run started [{mode}] ===")
    if fresh and not source_names:
        source_names = FRESH_SOURCES

    # 0. A target changed from the phone (/target) reaches this run first; one changed here goes
    # to the bot. No-op unless OH_WORKER_URL + OH_WORKER_TOKEN are set (they are not in the cloud,
    # where the workflow already fetched the bot's copy).
    from filters import target as _target
    synced = _target.sync_with_bot()
    if synced:
        log(f"[target] {synced}")

    # 1. Gather
    counts = {}
    all_items, sources_ok, sources_total = _gather(source_names, counts)

    # 2. Relevance filter. Pre-vetted sources bypass the keyword gate and go straight to the
    # scorer, which then ranks them. "programs" is a hand-picked watchlist; "ats" reads career
    # boards from a hand-picked company list, so the curation already happened at the company
    # level — the keyword gate was dropping 128 of 163 roles including "Data Science Intern",
    # because "intern" is in INTERESTS but "Intern" (no -ship) is not the same word.
    # Noisy sources still pass through the keyword filter as before.
    # remote: tech titles only, filtered at the source. kaggle: official competitions only; "mechanical" in the
    # text of Google's $400,000 agent contest would have hidden it.
    trusted = {"programs", "ats", "remote", "kaggle"}
    relevant = [it for it in all_items if it.source in trusted or is_relevant(it)]

    # 3. Score
    for it in relevant:
        it.score = score_item(it)

    # 3a. TARGET — the standing goal from hunt_target.json (city, pay floor, by-date). Runs
    # BEFORE focus so the target's own focus kinds are in play, and before the intake budget so
    # a Mumbai role paying above the floor actually competes for a slot. Nudges scores only;
    # nothing is ever dropped for missing the target.
    from filters import target
    if target.active():
        moved = target.apply(relevant)
        log(f"[target] {target.describe()} — adjusted {moved}/{len(relevant)} items")

    # 3a2. OUTCOMES — what his own ✅/⏭ taps taught (filters/outcomes.py): small nudges from title
    # words he keeps planning or keeps skipping, only where the target doesn't already speak. The
    # learned words go back to the bot so the app can offer them as rules. Counts only in the log.
    from filters import outcomes
    learned = outcomes.learned()
    if learned["signals"]:
        moved = outcomes.apply(relevant)
        log(f"[outcomes] learned from {learned['signals']} taps: {len(learned['likes'])} liked, "
            f"{len(learned['avoids'])} skipped words — nudged {moved} items")
        if not test and not fresh:
            outcomes.publish(learned)

    # 3b. Focus — "what am I hunting this week?". Re-ranks (and in "only" mode filters)
    # the pool around the active kinds. No focus set = no-op. Applied BEFORE the intake
    # budget so that when he says "hackathons", hackathons are what fill the budget.
    relevant = focus.apply(relevant)
    if focus.active():
        log(f"[focus] {focus.describe()} — {len(relevant)} items after focus")

    # 3c. ELIGIBILITY — drop what a stated rule excludes him from (graduation year, "not students",
    # years of experience, a senior title...). The morning digest was still showing a Mumbai
    # "Commodity Advisor" job for graduates. Before the intake budget, so the 60 slots go to things
    # he can actually apply to. Dropped items are not marked seen: if a listing's rules change, it
    # comes back. Counts by category are logged — never the reasons' values (public cloud log).
    relevant, hidden = _drop_ineligible(relevant)
    if hidden:
        log(f"[eligibility] hid {sum(hidden.values())} you cannot apply to — "
            + ", ".join(f"{n} {k}" for k, n in sorted(hidden.items(), key=lambda kv: -kv[1])))
    relevant, folded = _fold_copies(relevant)
    if folded:
        log(f"[dedupe] folded {folded} copies of a posting already in this run")

    # 4. Dedup (skip already-seen unless it qualifies to resurface)
    seen = store.load_seen()
    new_items = [
        it for it in relevant
        if not store.is_seen(seen, it) or store.should_resurface(it)
    ]
    new_items, deep = _check_full_postings(new_items)
    for it in deep:                  # the posting said no: settled, so it is not read again tomorrow
        store.mark_seen(seen, it)
    if deep:
        log(f"[eligibility] hid {len(deep)} more after reading the full posting")

    # 4-fresh. The watcher keeps only what the EMPLOYER posted recently, that he can apply to, and that
    # already scores HIGH. Everything else is left exactly as it was (not seen), for the daily run.
    if fresh:
        from filters import fresh as _fresh
        before, checked = len(new_items), _fresh.load_checked()
        new_items = fresh_pick(new_items, checked)
        log(f"[fresh] {len(new_items)} of {before} new items were posted in the last {_fresh.FRESH_HOURS} h "
            f"and score HIGH" + (f" ({len(checked)} the model turned down are not read again)" if checked else ""))

    # 4a. INTAKE FUNNEL. Sources now fetch wide (hundreds of candidates), so the cheap
    # local rule score decides who pays the expensive costs below. Items under the line
    # are dropped WITHOUT being marked seen, so they return tomorrow re-ranked — closer
    # deadlines climb on their own. See config.INTAKE_BUDGET.
    budget = getattr(config, "INTAKE_BUDGET", 60)
    if len(new_items) > budget:
        before = len(new_items)
        new_items = _fill_budget(new_items, budget)
        log(f"[intake] {before} candidates -> kept {len(new_items)} across "
            f"{len({focus.kind_of(i) for i in new_items})} kinds "
            f"(the rest are not marked seen and return tomorrow)")

    # 4b. Verify aggregator items — drop clearly-dead application links before we
    # spend LLM calls on them (trusted sources pass straight through).
    new_items = verifier.filter_dead(new_items)

    # 4c. LLM scoring (Phase 2) — the "filter by Mohith" brain. Only the fresh,
    # deduped items are scored (quota-frugal); falls back to rule scores if the
    # LLM is unavailable. effective_score() then prefers ai_score automatically.
    if config.USE_LLM_SCORING and new_items:
        from filters import llm_scorer
        from user_profile import load_profile

        prof = load_profile()
        log(f"[profile] scoring against Mohith — layers: {', '.join(prof.sources)}")
        if llm_scorer.score_items(new_items, prof):
            for it in new_items:      # the model was up but missed this one: keywords alone don't make it HIGH
                if it.ai_score < 0:
                    it.score = min(it.score, config.HIGH_SCORE - 1)

    # 4d. Offload-aware down-weighting — respect TaskFlow's ophunter_read permission
    # and de-prioritise categories the user repeatedly drops/offloads. No-op when the
    # permission is off, tasks.json is unreadable, or no repeated pattern exists.
    if new_items:
        from taskflow import prefs
        prefs.apply_downweight(new_items)

    # 4d2. A job that charges the candidate is no job: capped after the model, so its score can't undo it.
    fees = _flag_fees(new_items)
    if fees:
        log(f"[fees] {fees} listing(s) charge the candidate — capped at 2/10, tagged fee-risk")

    # 4d-fresh. The model has now read them: a role it scores below HIGH is no alert (4 Nov dry run: all five
    # rule-score picks came back 6/10 or lower). Not marked seen, so the daily run still ranks them.
    if fresh:
        before = len(new_items)
        down = [i.dedup_key() for i in new_items if policy.effective_score(i) < config.HIGH_SCORE]
        new_items = sorted((i for i in new_items if policy.effective_score(i) >= config.HIGH_SCORE),
                           key=policy.effective_score, reverse=True)[:FRESH_MAX]
        if before != len(new_items):
            log(f"[fresh] {before - len(new_items)} dropped after the model scored them below HIGH")
        # Remembered for this window only; never marked seen, so the daily run still ranks them.
        if _fresh.remember(checked, down) and not test:
            _fresh.save_checked(checked)

    # 4e. The public pitch (job facts only) travels with the item into history/feed — the Mini App's
    # Today tab shows it. The personal one (vs his floor, his roles) is built only for Telegram.
    from filters.pitch import pitch as _pitch
    for it in new_items:
        try:
            it.pitch = _pitch(it)
        except Exception:  # noqa: BLE001 — a pitch never breaks a run
            it.pitch = ""

    # 5. Policy -> side effects
    taskflow_ready = (not test) and integration.is_available()
    dumped_keys, dumps, high_priority = set(), 0, 0
    for it in new_items:
        decision = policy.decide(it)
        if decision.level in ("CRITICAL", "HIGH"):
            high_priority += 1
        if not test and decision.dump_to_taskflow and taskflow_ready:
            if integration.dump(it, policy.effective_score(it)):
                dumped_keys.add(it.dedup_key())
                dumps += 1
        store.mark_seen(seen, it)
    # A dry run must not persist state, or a later real run would treat
    # everything as already-seen and show nothing.
    # The hourly watcher writes only when it alerted (or settled a ⛔), so a quiet hour commits nothing.
    if not test and not fresh:
        moved = store.refresh_deadlines(all_items)
        if moved:
            log(f"[deadlines] {moved} saved listing(s) moved to the date their source gives today")
    if not test and (not fresh or new_items or deep):
        store.save_seen(seen)
        if new_items:  # don't record empty runs (keeps --recap meaningful)
            store.append_history(new_items)
        store.write_feed(hunted=not fresh)   # the compact feed the cloud bot reads (its taps find titles here)

    # 6. Notify
    if fresh:
        _notify_fresh(new_items, test)
    else:
        _notify(new_items, test)
        # Only the cloud's full morning hunt: a laptop or one-source run says nothing about its health.
        if not test and not source_names and os.environ.get("GITHUB_ACTIONS"):
            _record_health(len(all_items), len(relevant), sum(hidden.values()), len(new_items), high_priority, counts)

    # 7. Brief
    stats = {
        "scanned": len(all_items),
        "relevant": len(relevant),
        "ineligible": sum(hidden.values()),
        "high_priority": high_priority,
        "dumps": dumps,
        "sources_ok": sources_ok,
        "sources_total": sources_total,
    }
    daily_brief.render(new_items, stats, dumped_keys)
    log(f"=== run finished: {len(all_items)} scanned, {len(relevant)} relevant, "
        f"{len(new_items)} new, {dumps} dumped ===")


def _record_health(scanned, could_apply, hidden, kept, high, counts):
    import health
    from filters import llm_scorer
    from sources import ats
    try:
        health.record({"date": date.today().isoformat(), "scanned": scanned, "could_apply": could_apply, "hidden": hidden,
                       "kept": kept, "high": high, "sources": counts,
                       "boards": {"total": len(ats._load_companies()), "failed": dict(ats._ERRORS)}, "ai": dict(llm_scorer.LAST)},
                      send=lambda text: telegram.tell("health", text))
    except Exception as e:  # noqa: BLE001 — watching the hunt must never break it
        log(f"[health] not recorded: {type(e).__name__}", level="WARN")


def recap():
    """Re-render the most recent run from history.json."""
    from models import Opportunity

    data = store._load(config.HISTORY_FILE)
    runs = data.get("runs", [])
    if not runs:
        print("No history yet. Run `python main.py --now` first.")
        return
    last = runs[-1]
    items = []
    for d in last["items"]:
        dl = d.get("deadline")
        item = Opportunity(
            title=d["title"], url=d.get("url", ""), source=d.get("source", ""),
            description=d.get("description", ""), tags=d.get("tags", []),
            native_id=d.get("native_id"),
        )
        item.score = d.get("score", 0)
        item.ai_score = d.get("ai_score", -1)
        item.ai_summary = d.get("ai_summary", "")
        item.action_plan = d.get("action_plan", [])
        item.dimensions = d.get("dimensions", {})
        if dl:
            try:
                item.deadline = date.fromisoformat(dl)
            except ValueError:
                pass
        items.append(item)
    stats = {"scanned": len(items), "relevant": len(items),
             "high_priority": 0, "dumps": 0, "sources_ok": 0, "sources_total": 0}
    print(f"(recap of last run: {last['date']})\n")
    daily_brief.render(items, stats)


def scheduler():
    """Run once a day at config.DAILY_RUN_TIME (local time)."""
    log(f"Scheduler started — daily run at {config.DAILY_RUN_TIME}. Ctrl+C to stop.")
    last_run_date = None
    while True:
        now = datetime.now()
        if now.strftime("%H:%M") == config.DAILY_RUN_TIME and last_run_date != now.date():
            run()
            last_run_date = now.date()
        time.sleep(30)


def main():
    # Windows consoles default to cp1252, and when stdout is REDIRECTED (Nova launches us as a
    # detached subprocess, GitHub Actions captures logs, or you pipe us) Python falls back to the
    # locale encoding. The daily brief contains emoji, so printing it would raise UnicodeEncodeError
    # AFTER the whole hunt had already run - the work succeeded but we exited 1 and Nova saw a
    # failed run. Force UTF-8 so the brief can always be written.
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Opportunity Hunter")
    parser.add_argument("--now", action="store_true", help="run once immediately")
    parser.add_argument("--test", action="store_true",
                        help="dry run: no TaskFlow dumps, no phone notifications")
    parser.add_argument("--recap", action="store_true", help="re-show last run's brief")
    parser.add_argument("--sources", type=str, default=None,
                        help=f"comma-separated subset of: {','.join(available_sources())}")
    # Nova calls `main.py --now [--test] [--sources ...]`; these are additive, so that
    # contract is untouched (see CLAUDE.md 4.1).
    parser.add_argument("--focus", type=str, default=None,
                        help=f"what to hunt this week: {','.join(focus.KINDS)}")
    parser.add_argument("--focus-mode", choices=("first", "boost", "only"), default=None,
                        help="first (default): focus kinds on top, everything else BELOW; "
                             "boost: one blended list; "
                             f"only: hide off-topic (anything scoring {focus.KEEP_ANYWAY}+ still shows)")
    parser.add_argument("--focus-only", action="store_true",
                        help="shorthand for --focus-mode only")
    parser.add_argument("--target", action="store_true",
                        help="show the standing target from hunt_target.json and exit")
    parser.add_argument("--no-target", action="store_true",
                        help="ignore hunt_target.json for this run")
    parser.add_argument("--fresh", action="store_true",
                        help="the hourly watcher: alert only on roles posted in the last 48 h (with --now)")
    args = parser.parse_args()

    from filters import target
    if args.no_target:
        target.TARGET_FILE = config.BASE_DIR / "_disabled_"
        target.reset_cache()
    if args.target:
        _show_target(target)
        return

    # Set focus before run() reads it. A CLI flag beats the .env default for this run only.
    if args.focus:
        config.FOCUS = [f.strip().lower() for f in args.focus.split(",") if f.strip()]
        unknown = [f for f in config.FOCUS if f not in focus.KINDS]
        if unknown:
            parser.error(f"unknown focus {unknown} — pick from: {', '.join(focus.KINDS)}")
    if args.focus_mode:
        config.FOCUS_MODE = args.focus_mode
    if args.focus_only:
        config.FOCUS_MODE = "only"

    source_names = [s.strip() for s in args.sources.split(",")] if args.sources else None

    if args.recap:
        recap()
    elif args.now or args.test:
        run(source_names=source_names, test=args.test, fresh=args.fresh)
    else:
        scheduler()


if __name__ == "__main__":
    main()
