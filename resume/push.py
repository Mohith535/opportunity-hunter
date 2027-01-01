"""
PHASE 5A — the day's best applications, on your phone, with the laptop off.

After the daily cloud hunt, this picks the best NEW internships and jobs from that run, builds the
same pack `py -m resume.apply <n>` builds, and sends it to Telegram:

    the resume PDF   with the card as its caption — verdict, fit, place, pay, deadline, why — and
                     the buttons the Cloudflare bot already handles: ✅ Applied · ⏭ Skip · ⏰ Remind
    the DOCX         for Workday / Taleo / iCIMS, sent silently as a reply
    job.md           the full posting and the checklist, sent silently as a reply

One loud message per pack, so three packs is three notifications, not nine.

Which jobs get a pack:
    - only this run's items (history's latest run, dated today) — each item is new exactly once, so
      nothing is sent twice and no "already sent" state has to live in the public repo
    - internships, jobs and fellowships only; a hackathon does not need a resume
    - today's score at least --min-score (default 7), with your target applied
    - never ⛔, and the verdict is checked AGAIN against the full listing before anything is built —
      the stored line can say ❔ where the full listing says "open to MBA only"

Privacy: the cloud run's log is public (public repo), so under config.PUBLIC_LOGS nothing from your
profile, your target or the packs is printed — only counts, page numbers and font names. The packs
exist only on the runner, which is thrown away when the job ends; they are never workflow artifacts.

    py -m resume.push                    # today's run, up to 3 packs, sent
    py -m resume.push --dry              # build them, send nothing
    py -m resume.push --n 1 --any-day    # use the latest run even if it is not today's (testing)
    py -m resume.push --key 1a2b3c4d5e6f # one pack for one item — what a 📦 tap / `/pack 3` runs
    py -m resume.push --intake 1a2b3c4d5e6f  # a job EDI handed over (packet fetched from the bot)
"""

from __future__ import annotations

import contextlib
import html
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

import requests

import config
from util import log

DEFAULT_N = 3
DEFAULT_MIN_SCORE = 7
_CAPTION_MAX = 1024          # Telegram: "Document caption, 0-1024 characters after entities parsing"
_SEND_TIMEOUT = 60


# ─── choosing ─────────────────────────────────────────────────────────────────────────────
def latest_run(any_day: bool = False, today: date | None = None) -> list[dict]:
    """The items of history's newest run — only if that run is today's, unless any_day. main.py does
    not record empty runs, so on a day with nothing new the newest run is yesterday's, and yesterday's
    items were already sent yesterday."""
    try:
        data = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    runs = data.get("runs") if isinstance(data, dict) else None
    if not runs:
        return []
    run = runs[-1]
    if not any_day and str(run.get("date")) != (today or date.today()).isoformat():
        return []
    return list(run.get("items") or [])


def pick(rows: list[tuple], min_score: int = DEFAULT_MIN_SCORE) -> list[tuple]:
    """From ranked_items() rows, the ones worth a pack, best first. A row is
    (number, item, score, verdict, off_focus)."""
    from filters import focus, target  # noqa: PLC0415
    from .apply import _as_opp  # noqa: PLC0415
    out = []
    for row in rows:
        _, item, score, verdict, off = row
        if off or verdict.level == "NO" or score < min_score:
            continue
        if focus.kind_of(_as_opp(item)) not in target.EMPLOYMENT_KINDS:
            continue
        out.append(row)
    return out


# ─── the card ─────────────────────────────────────────────────────────────────────────────
def _visible_len(s: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", s)))


def card(item: dict, score: int, verdict, pack: dict, fit_rows: list, note: str = "") -> str:
    """The caption on the PDF: everything needed to decide in five seconds whether to open it."""
    from .fit import BUILT, LEARNED  # noqa: PLC0415
    e = html.escape
    full = pack.get("full") or {}
    facts = item.get("facts") or {}
    where = full.get("location") or facts.get("location") or ", ".join(facts.get("cities") or [])
    pay = full.get("pay_note") or ""
    who = " · ".join(x for x in [pack.get("company") or "", where, pay] if x)

    lines = [f"📄 <b>{e((item.get('title') or 'Untitled')[:110])}</b>"]
    try:
        from filters.pitch import pitch  # noqa: PLC0415
        hook = pitch(item, personal=True)
        if hook:
            lines.append(e(hook.replace("\n", " · ")[:220]))
    except Exception:  # noqa: BLE001 — the card goes out without a pitch rather than not at all
        pass
    if who:
        lines.append(e(who[:140]))
    from .apply import recommendation  # noqa: PLC0415
    rep = pack.get("report") or {}
    word, why = recommendation(verdict, rep.get("match_rows"))
    lines.append(f"→ <b>{word}</b> — {e(why[:150])}")
    # Which of its asks his own projects answer — the decision in one glance (plan: WHY_MOHITH_MATCHES).
    from .apply import _clip  # noqa: PLC0415
    hits = [(ask, proj) for _, ask, ev, proj in rep.get("match_rows") or [] if proj and ev][:2]
    if hits:
        lines.append(e("Why you: " + "; ".join(f"“{_clip(a, 50)}” ← {p}" for a, p in hits)))
    lines.append(f"{verdict.icon} <b>{e(verdict.label)}</b> · {score}/10")
    if fit_rows:
        b = sum(1 for r in fit_rows if r[1] == BUILT)
        s = sum(1 for r in fit_rows if r[1] == LEARNED)
        gaps = [r[0] for r in fit_rows if r[1] not in (BUILT, LEARNED)]
        fit = f"Fit: {b + s} of {len(fit_rows)} skills backed ({b} built, {s} studied)"
        if gaps:
            fit += f" · gap: {', '.join(gaps[:3])}"
        lines.append(e(fit[:200]))
    if note:
        lines.append(e(note[:200]))
    dl = str(item.get("deadline") or full.get("closes") or "")[:10]
    if dl:
        try:
            left = (date.fromisoformat(dl) - date.today()).days
            lines.append(f"⏳ closes {e(dl)} ({left} day{'s' if left != 1 else ''})")
        except ValueError:
            lines.append(f"⏳ closes {e(dl)}")
    ch = rep.get("changed")
    how = {"evidence": f"Tailored: your own sentences answer {len(rep.get('role_section') or [])} of its asks",
           "model": "Thinly tailored: few asks matched, one verified model sentence added",
           # "failed" with lines changed is not a base resume — the card said both at once (StackAdapt:
           # "this is your base resume · 4 of 43 lines changed"). Partial, and say what is missing.
           "failed": ("⚠ Tailoring PARTIAL: your evidence does not answer its main asks" if ch and ch[0]
                      else "⚠ Tailoring failed: this is your base resume")}.get(rep.get("tailoring", ""), "")
    if how:
        lines.append(e(how + (f" · {ch[0]} of {ch[1]} lines changed for this job" if ch else "")))
    lines.append("<i>Resume PDF + DOCX + job.md attached. Read job.md's checklist, then apply by hand. "
                 "outreach.md: who to ask for a referral, and what to say.</i>")

    text = "\n".join(lines)
    while _visible_len(text) > _CAPTION_MAX and len(lines) > 3:     # drop the least important lines
        lines.pop(-2)
        text = "\n".join(lines)
    return text


def buttons(item: dict, pack: dict) -> list:
    """The listing link, plus the three taps the Cloudflare bot already handles for the digest —
    so Applied / Skip / Remind on a pack land in the same tracker, with no Worker change."""
    from models import dedup_key_from_dict  # noqa: PLC0415
    rows = []
    url = (pack.get("full") or {}).get("apply_url") or item.get("url") or ""
    if url.startswith(("http://", "https://")):
        rows.append([{"text": "🔗 Open the listing", "url": url}])
    if pack.get("company"):           # SRM alumni there, on LinkedIn: a search he opens, never one OPH runs
        from .outreach import links, people_to_find  # noqa: PLC0415
        rows.append([{"text": "👥 Find people there", "url": links(people_to_find(pack["company"], "")[0][2], "")["LinkedIn"]}])
    key = item.get("key") or dedup_key_from_dict(item)
    rows.append([{"text": "✅ Applied", "callback_data": f"applied:{key}"},
                 {"text": "⏭ Skip", "callback_data": f"skip:{key}"},
                 {"text": "⏰ Remind", "callback_data": f"remind:{key}"}])
    return rows


# ─── sending ──────────────────────────────────────────────────────────────────────────────
def _send_document(path: Path, name: str, caption: str = "", keyboard: list | None = None,
                   reply_to: int | None = None, silent: bool = False, record: list | None = None) -> int | None:
    """sendDocument; returns the message id, or None. Errors are logged by type and Telegram's own
    description only — a requests exception's text contains the URL, and the URL contains the token."""
    data = {"chat_id": config.TELEGRAM_CHAT_ID, "disable_notification": "true" if silent else "false"}
    if caption:
        data.update(caption=caption, parse_mode="HTML")
    if keyboard:
        data["reply_markup"] = json.dumps({"inline_keyboard": keyboard})
    if reply_to:
        data["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendDocument"
    try:
        with open(path, "rb") as fh:
            r = requests.post(url, data=data, files={"document": (name, fh)}, timeout=_SEND_TIMEOUT)
    except (OSError, requests.RequestException) as e:
        log(f"[push] sendDocument failed: {type(e).__name__}", level="WARN")
        return None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if not body.get("ok"):
        log(f"[push] Telegram refused a file: HTTP {r.status_code} {str(body.get('description', ''))[:120]}",
            level="WARN")
        return None
    res = body.get("result") or {}
    if record is not None and (res.get("document") or {}).get("file_id"):
        record.append({"name": name, "file_id": res["document"]["file_id"]})   # for the laptop sync
    return res.get("message_id")


def _send_text(text: str) -> None:
    try:
        requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                      json={"chat_id": config.TELEGRAM_CHAT_ID, "text": text,
                            "disable_notification": True}, timeout=config.REQUEST_TIMEOUT)
    except requests.RequestException as e:
        log(f"[push] sendMessage failed: {type(e).__name__}", level="WARN")


def _fonts(pdf: Path | None) -> str:
    """Font families embedded in the PDF ("Carlito, Liberation Serif") — safe to log, and the only way
    to see from a public log whether the cloud runner rendered with the right faces."""
    if not pdf:
        return ""
    try:
        import fitz  # noqa: PLC0415
        with fitz.open(pdf) as d:
            names = {f[3].split("+")[-1].split("-")[0] for p in d for f in p.get_fonts()}
        return ", ".join(sorted(n for n in names if n))
    except Exception:  # noqa: BLE001 — diagnostics only
        return ""


# ─── the run ──────────────────────────────────────────────────────────────────────────────

def pack_one(item: dict, score: int, profile: dict, dry: bool = False, requested: bool = False,
             full: dict | None = None) -> str:
    """Build one pack and (unless dry) send it. Returns "sent", "built", "skipped" or "failed".
    `requested` is a pack he asked for by tapping 📦 — it is built even when the full listing says ⛔,
    because he asked; the card says so."""
    from filters import target  # noqa: PLC0415
    from .apply import _as_opp, build_pack, eligibility_of, fetch_full_jd  # noqa: PLC0415
    from .fit import skill_evidence  # noqa: PLC0415
    say = print
    label = "" if config.PUBLIC_LOGS else f" {item.get('title', '')[:60]}"
    full = fetch_full_jd(item) if full is None else full
    verdict = eligibility_of(item, full)
    if verdict.level == "NO" and not requested:
        say(f"[push] skipped{label}: the full listing rules you out")
        return "skipped"
    try:
        with contextlib.redirect_stdout(io.StringIO()):    # build_resume prints profile-derived notes
            pack = build_pack(item, full)
    except Exception as e:  # noqa: BLE001 — one broken pack must not stop the others
        say(f"[push] build failed{label}: {type(e).__name__}")
        return "failed"
    if pack["missing"]:
        say(f"[push] renderer not installed ({pack['missing']}) — pip install -r requirements-resume.txt")
    pdf = pack["pdf"]
    status = (f"{pack['pages']}-page PDF, fonts: {_fonts(pdf) or '?'}" if pdf
              else "no PDF (read-back gate: " + "; ".join(pack["problems"][:2]) + ")" if not pack["missing"]
              else "no PDF")
    # The list's score came from the stored summary; the full listing can turn ✅ into ⚠ (Unstop's
    # "registration limited to specific cities"), and a ⚠ never shows as 10/10.
    from .eligibility import capped  # noqa: PLC0415
    score = capped(score, verdict, True)
    caption = card(item, score, verdict, pack,
                   skill_evidence(full.get("description") or item.get("description", ""), profile),
                   target.note(_as_opp(item)))
    if dry:
        say(f"[push] built{label}: {status}")
        if not config.PUBLIC_LOGS:              # the card carries his floor and target — never in a public log
            print(re.sub(r"<[^>]+>", "", html.unescape(caption)) + "\n")
        return "built"
    slug = pack["out"].name
    files = [(p, p.name) for p in (pdf, pack["docx"]) if p]
    files.append((pack["out"] / "job.md", f"{slug}-job.md"))
    for extra in ("cover.md", "outreach.md"):
        if (pack["out"] / extra).exists():
            files.append((pack["out"] / extra, f"{slug}-{extra}"))
    if not pdf and not pack["docx"]:
        files.append((pack["out"] / "resume.md", f"{slug}-resume.md"))
    sent: list = []
    first = _send_document(files[0][0], files[0][1], caption, buttons(item, pack), record=sent)
    if first is None:
        say(f"[push] could not send pack{label}")
        return "failed"
    for path, name in files[1:]:
        _send_document(path, name, reply_to=first, silent=True, record=sent)
    synced = record_pack(item, slug, sent)
    say(f"[push] sent{label}: {status}" + ("" if synced else " (not recorded for laptop sync)"))
    # EDI, his one chat, hears that it came; the files stay in OPH's chat (a file id belongs to one bot).
    from notifiers.telegram import tell  # noqa: PLC0415
    tell("pack_ready", f"📦 Your resume pack for <b>{html.escape(item.get('title', '')[:90])}</b> is in OPH's chat.",
         fallback=False)
    return "sent"


def prep_one(item: dict, profile: dict, dry: bool = False) -> str:
    """A prep sheet (resume/prep.py) for what needs no resume: a hackathon, a contest, a program."""
    from . import prep  # noqa: PLC0415
    from .apply import APPLICATIONS_DIR, _slug, eligibility_of, fetch_full_jd  # noqa: PLC0415
    full = fetch_full_jd(item)
    md, caption = prep.build(item, full, eligibility_of(item, full), profile)
    out = APPLICATIONS_DIR / _slug("prep", item.get("title", ""), date.today().isoformat())
    out.mkdir(parents=True, exist_ok=True)
    (out / "prep.md").write_text(md, encoding="utf-8")
    if dry:
        print("[push] built a prep sheet" + ("" if config.PUBLIC_LOGS else f": {out / 'prep.md'}\n{caption}"))
        return "built"
    sent: list = []
    if _send_document(out / "prep.md", f"{out.name}.md", html.escape(caption), buttons(item, {}), record=sent) is None:
        print("[push] could not send the prep sheet")
        return "failed"
    record_pack(item, out.name, sent)
    print("[push] sent a prep sheet")
    return "sent"


def record_pack(item: dict, slug: str, files: list[dict]) -> bool:
    """Tell the bot which Telegram files make up this pack, so `py -m resume.sync` on the laptop can
    put them in applications/<slug>/. His words, 4 Oct: "when I went back to the application folders
    to apply, there is no resume for the one I got a message for … everything should be in one folder"."""
    from filters.target import _bot  # noqa: PLC0415
    url, tok = _bot()
    if not url or not files:
        return False
    try:
        r = requests.put(f"{url}/packs", headers={"Authorization": f"Bearer {tok}", "User-Agent": config.USER_AGENT},
                         json={"slug": slug, "key": item.get("key") or "", "title": (item.get("title") or "")[:140],
                               "files": files}, timeout=config.REQUEST_TIMEOUT)
        return r.ok
    except requests.RequestException:
        return False


def find_by_key(key: str) -> dict | None:
    """The newest history item with this dedup key. The bot's /top and digest buttons come from
    feed.json — the last 12 runs — so a key can be older than the top-150 that resolve() ranks."""
    from models import dedup_key_from_dict  # noqa: PLC0415
    try:
        data = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for run in reversed((data.get("runs") if isinstance(data, dict) else None) or []):
        for d in run.get("items") or []:
            if (d.get("key") or dedup_key_from_dict(d)) == key:
                return d
    return None


def fetch_intake(key: str) -> dict | None:
    """The packet EDI handed over, from the bot (GET /intake/<key>, bearer token). Never a workflow
    input — this repo is public and run inputs are visible."""
    from filters.target import _bot  # noqa: PLC0415
    url, tok = _bot()
    if not url or not re.fullmatch(r"[0-9a-f]{12}", key or ""):
        return None
    try:
        r = requests.get(f"{url}/intake/{key}", headers={"Authorization": f"Bearer {tok}",
                                                       "User-Agent": config.USER_AGENT}, timeout=config.REQUEST_TIMEOUT)
        return r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None


def intake_item(key: str, p: dict) -> tuple[dict, dict]:
    """(item, full) from EDI's IntakePacket v1 — the shapes build_pack already takes."""
    kind = "internship" if re.search(r"intern", f"{p.get('worker_type') or ''} {p.get('title') or ''}", re.I) else "job"
    item = {"key": key, "title": f"{p.get('title', '')} — {p.get('company', '')}", "url": p.get("url") or "",
            "source": "edi", "description": p.get("jd", ""), "tags": [kind, "edi"],
            "requirements": p.get("requirements") or {}, "research": p.get("research"),
            "facts": {k: v for k, v in {"company": p.get("company"), "location": p.get("location"),
                                        "remote": (p.get("work_model") or "").lower() == "remote"}.items() if v}}
    full = {"description": p.get("jd", ""), "company": p.get("company", ""), "location": p.get("location") or "",
            "apply_url": p.get("url") or "", "team": p.get("team") or "",
            "employment_type": " · ".join(x for x in [p.get("worker_type"), p.get("work_model")] if x),
            "pay_note": "paid" if p.get("paid") is True else "unpaid" if p.get("paid") is False else "",
            "closes": p.get("deadline") or "",
            "remote": (p.get("work_model") or "").lower() == "remote"}
    return item, full


def run_intake(key: str, dry: bool = False) -> int:
    """A job EDI handed over: fetch the packet, build its pack, send it to the OPH chat."""
    from .apply import _profile, rescore  # noqa: PLC0415
    profile = _profile()
    if not profile.get("basics"):
        print("[push] no career_profile.json here — set OH_CAREER_PROFILE (py sync_secrets.py).")
        return 0
    if not dry and not config.telegram_configured():
        print("[push] Telegram is not configured — nothing sent.")
        return 0
    p = fetch_intake(key)
    if not p:
        print("[push] the bot has no packet for that key")
        if not dry:
            _send_text("📦 Couldn't build the resume EDI asked for: the job details were not found. "
                       "Say \"resend to OPH\" in EDI.")
        return 0
    item, full = intake_item(key, p)
    return 1 if pack_one(item, rescore(item), profile, dry, requested=True, full=full) in ("sent", "built") else 0


def run_key(key: str, dry: bool = False) -> int:
    """One pack for one item, by its dedup key — what a 📦 tap or `/pack 3` asks the cloud for."""
    from .apply import _profile, rescore, resolve  # noqa: PLC0415
    if not re.fullmatch(r"[0-9a-f]{12}", key or ""):
        print("[push] --key must be a 12-character item key")
        return 0
    profile = _profile()
    if not profile.get("basics"):
        print("[push] no career_profile.json here — set OH_CAREER_PROFILE (py sync_secrets.py).")
        return 0
    if not dry and not config.telegram_configured():
        print("[push] Telegram is not configured — nothing sent.")
        return 0
    item = find_by_key(key) or resolve(key)
    if not item:
        print("[push] that item is not in recent history")
        if not dry:
            _send_text("📦 Couldn't build that pack: the item is no longer in recent history.")
        return 0
    from filters import focus  # noqa: PLC0415
    from . import prep  # noqa: PLC0415
    from .apply import _as_opp  # noqa: PLC0415
    done = (prep_one(item, profile, dry) if focus.kind_of(_as_opp(item)) in prep.KINDS
            else pack_one(item, rescore(item), profile, dry, requested=True))
    return 1 if done in ("sent", "built") else 0

def run(n: int = DEFAULT_N, min_score: int = DEFAULT_MIN_SCORE, dry: bool = False,
        any_day: bool = False) -> int:
    """Build and send up to n packs. Returns how many were sent (built, when dry)."""
    from .apply import _profile, ranked_items  # noqa: PLC0415

    say = print
    if n <= 0:
        say("[push] packs are switched off (OH_PACKS=0)")
        return 0
    profile = _profile()
    if not profile.get("basics"):
        say("[push] no career_profile.json here — nothing to build a resume from. In the cloud, set the "
            "OH_CAREER_PROFILE secret (see .github/workflows/daily.yml).")
        return 0
    if not dry and not config.telegram_configured():
        say("[push] Telegram is not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID) — nothing sent.")
        return 0

    items = latest_run(any_day=any_day)
    if not items:
        say("[push] no new items from today's run — nothing to pack.")
        return 0
    chosen = pick(ranked_items(items=items), min_score)
    say(f"[push] {len(items)} new item(s) today, {len(chosen)} eligible internship/job(s) at {min_score}+")

    done = 0
    for _, item, score, _, _ in chosen[: n * 3]:          # a few spares, for listings that fail the recheck
        if done >= n:
            break
        if pack_one(item, score, profile, dry) in ("sent", "built"):
            done += 1
    if not dry and not done:
        _send_text(f"📦 No application pack today: none of today's {len(items)} new item(s) was an "
                   f"internship or job you are eligible for at {min_score}/10 or more.")
    say(f"[push] {'built' if dry else 'sent'} {done} pack(s)")
    return done


def _arg(args: list[str], flag: str, default: int) -> int:
    try:
        return int(args[args.index(flag) + 1])
    except (ValueError, IndexError):
        return default


# ─── the weekly "right 5–10" ────────────────────────────────────────────────────────────────
# GPT's plan ended on it, and it is his goal in one line: "find the RIGHT 5–10 opportunities every week
# and actually have a realistic chance of winning them." The daily digest is the firehose; on Sundays
# this is the shortlist: the week's best he is not ruled out of and has not acted on yet.
WEEKLY_N, WEEKLY_MIN = 8, 8


def week_items(days: int = 7, today: date | None = None) -> list[dict]:
    """Every item from the last `days` days of runs (newest copy of each)."""
    from datetime import timedelta  # noqa: PLC0415
    try:
        runs = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8")).get("runs") or []
    except (OSError, ValueError, AttributeError):
        return []
    since = ((today or date.today()) - timedelta(days=days)).isoformat()
    out, seen = [], set()
    for r in reversed(runs):
        if str(r.get("date") or "")[:10] < since:
            break
        for it in r.get("items") or []:
            k = it.get("url") or it.get("title")
            if k not in seen:
                seen.add(k)
                out.append(it)
    return out


def weekly_message(rows: list[tuple], acted: set[str], today: date | None = None,
                   n: int = WEEKLY_N) -> tuple[str, list]:
    """(HTML text, inline keyboard) — the week's best he can apply to, with a 📦 Pack button each."""
    from models import dedup_key_from_dict  # noqa: PLC0415
    from filters.pitch import pitch  # noqa: PLC0415
    today = today or date.today()
    e = html.escape
    picks = []
    for _, item, score, verdict, _off in rows:
        key = item.get("key") or dedup_key_from_dict(item)
        if verdict.level == "NO" or score < WEEKLY_MIN or key in acted:
            continue
        picks.append((item, score, verdict, key))
        if len(picks) == n:
            break
    if not picks:
        return "", []
    lines = [f"🎯 <b>Your best {len(picks)} this week</b> — not ruled out, not acted on yet", ""]
    kb, row = [], []
    for i, (item, score, verdict, key) in enumerate(picks, 1):
        dl = str(item.get("deadline") or "")[:10]
        left = ""
        if dl:
            try:
                d = (date.fromisoformat(dl) - today).days
                left = f" · ⏳ {d} day{'s' if d != 1 else ''}"
            except ValueError:
                pass
        try:
            hook = pitch(item, personal=True)
        except Exception:  # noqa: BLE001 — a missing hook never drops a pick
            hook = ""
        if "⏳" in hook.splitlines()[0] if hook else False:
            left = ""                              # the pitch already counts the days
        lines.append(f"{i}. <b>{e((item.get('title') or '')[:80])}</b> · {score}/10 {verdict.icon}{left}")
        if hook:
            lines.append(f"   {e(hook.splitlines()[0][:110])}")
        row.append({"text": f"📦 Pack {i}", "callback_data": f"pack:{key}"})
        if len(row) == 4:
            kb.append(row)
            row = []
    if row:
        kb.append(row)
    lines += ["", "<i>⚠ = check before applying. A pack arrives here in about 2 minutes.</i>"]
    return "\n".join(lines), kb


def weekly(dry: bool = False) -> int:
    """Send the Sunday shortlist. Returns how many it listed. Logs counts only — the list is his."""
    from filters import outcomes  # noqa: PLC0415
    from .apply import ranked_items  # noqa: PLC0415
    items = week_items()
    t = outcomes.fetch_tracker() or {}
    acted = {k for k, v in t.items() if isinstance(v, dict) and v.get("status") in ("applied", "skipped")}
    text, kb = weekly_message(ranked_items(items=items), acted)
    say = print
    if not text:
        say("[weekly] nothing this week clears the bar")
        return 0
    n = sum(len(r) for r in kb)
    if dry:
        say(f"[weekly] {n} pick(s) from {len(items)} item(s) this week (dry run, not sent)")
        if not config.PUBLIC_LOGS:
            print(re.sub(r"<[^>]+>", "", html.unescape(text)))
        return n
    from notifiers.telegram import tell  # noqa: PLC0415
    if tell("weekly", text, kb):          # EDI's chat once switched over; OPH's otherwise, or if EDI refuses
        say(f"[weekly] sent {n} pick(s) from {len(items)} item(s) this week")
    else:
        log("[weekly] send failed", level="WARN")
    return n


def main() -> int:
    import os  # noqa: PLC0415
    args = sys.argv[1:]
    if "--weekly" in args:
        weekly(dry="--dry" in args)
        return 0
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 0
    if "--intake" in args:
        i = args.index("--intake")
        run_intake(args[i + 1] if i + 1 < len(args) else "", dry="--dry" in args)
        return 0
    if "--key" in args:
        i = args.index("--key")
        run_key(args[i + 1] if i + 1 < len(args) else "", dry="--dry" in args)
        return 0
    n = _arg(args, "--n", int(os.environ.get("OH_PACKS", DEFAULT_N) or DEFAULT_N))
    run(n=n, min_score=_arg(args, "--min-score", DEFAULT_MIN_SCORE), dry="--dry" in args,
        any_day="--any-day" in args)
    # Sundays, on the scheduled cloud run only — a pack he dispatches by hand on a Sunday must not
    # send the shortlist a second time. The bot's cron starts that run with scheduled=true (5 Nov).
    if date.today().weekday() == 6 and (os.environ.get("GITHUB_EVENT_NAME") == "schedule"
                                        or os.environ.get("OH_SCHEDULED") == "true"):
        try:
            weekly()
        except Exception as e:  # noqa: BLE001 — the packs already went out; the shortlist is a bonus
            log(f"[weekly] failed: {type(e).__name__}", level="WARN")
    return 0          # never fail the workflow: the hunt and the digest already succeeded


if __name__ == "__main__":
    raise SystemExit(main())
