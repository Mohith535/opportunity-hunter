"""
Persistence layer — deduplication (seen_items.json) + history (history.json).

The only module that touches those files. Sources/filters/main never read or
write JSON directly. Dedup identity comes from Opportunity.dedup_key(), which
already canonicalizes URLs and prefers source-native IDs.
"""

import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import config


def _load(path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # Corrupt/partial file -> start clean rather than crash the run.
            return {}
    return {}


def _save(path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# ─── SEEN / DEDUP ────────────────────────────────────────────────────
def load_seen() -> dict:
    data = _load(config.SEEN_FILE)
    return data if "items" in data else {"items": {}}


def is_seen(seen: dict, item) -> bool:
    return item.dedup_key() in seen["items"]


def should_resurface(item) -> bool:
    """Exception to dedup (CLAUDE.md §11): re-show a maxed-out item if its
    deadline is within 3 days, even if already seen."""
    if policy_score(item) >= 10 and item.deadline:
        days_left = (item.deadline - date.today()).days
        return 0 <= days_left <= 3
    return False


def policy_score(item) -> int:
    # Local import avoids a circular import at module load.
    from filters import policy

    return policy.effective_score(item)


def mark_seen(seen: dict, item) -> None:
    key = item.dedup_key()
    today = date.today().isoformat()
    entry = seen["items"].get(key)
    if entry:
        entry["times_seen"] = entry.get("times_seen", 1) + 1
        entry["last_seen"] = today
    else:
        seen["items"][key] = {
            "title": item.title,
            "first_seen": today,
            "last_seen": today,
            "times_seen": 1,
        }


def save_seen(seen: dict) -> None:
    _save(config.SEEN_FILE, seen)


# ─── HISTORY ─────────────────────────────────────────────────────────
def append_history(items: list) -> None:
    """Append this run's relevant items to the rolling history log."""
    data = _load(config.HISTORY_FILE)
    runs = data.get("runs", [])
    runs.append({
        "date": date.today().isoformat(),
        "items": [it.to_dict() for it in items],
    })
    _save(config.HISTORY_FILE, {"runs": runs})


def refresh_deadlines(items: list) -> int:
    """An organiser extends a deadline and the listing keeps its id, so it is never "new" again: on 1 Jan 2027
    seven saved listings read as closed and were open. What a source says today replaces the saved date.
    Returns how many listings moved."""
    from models import dedup_key_from_dict
    live = {it.dedup_key(): it.deadline.isoformat() for it in items if it.deadline}
    data, moved = _load(config.HISTORY_FILE), set()
    for run in data.get("runs", []):
        for d in run.get("items", []):
            key = d.get("key") or dedup_key_from_dict(d)
            if key in live and d.get("deadline") != live[key]:
                d["deadline"] = live[key]
                moved.add(key)
    if moved:
        _save(config.HISTORY_FILE, data)
    return len(moved)


def _card(d: dict) -> dict:
    """What a card in the app shows beyond the title: kind, place, abroad or not, the hook, and whether the
    full posting was read ("2027-01-01", "failed", or "" for never tried)."""
    from filters.focus import kind_of
    from resume.eligibility import is_abroad
    f = d.get("facts") or {}
    cities = [str(c).strip().title() for c in f.get("cities") or []]
    place = (str(f.get("location") or "")[:60] or ("Remote" if f.get("remote") else "")
             or ", ".join(cities[:2]) + (f" +{len(cities) - 2}" if len(cities) > 2 else ""))
    return {"kind": kind_of(SimpleNamespace(**{k: d.get(k) for k in ("title", "description", "source", "tags")})),
            "place": place, "abroad": is_abroad(f.get("location") or ""), "pitch": d.get("pitch") or "",
            "checked": f.get("checked") or ""}


NOT_SEARCHED = {"arxiv", "reddit", "hackernews", "github"}    # papers, posts and repos: nothing to apply to


def write_search(runs: list) -> None:
    """Every opportunity ever seen, once, newest first, for the app's Search tab (1 Jan 2027). The phone
    downloads it from GitHub and searches it there, so the bot never loads the 13 MB history."""
    from models import dedup_key_from_dict
    rows = {}
    for run in runs:
        for d in run.get("items", []):
            if d.get("source") not in NOT_SEARCHED:
                rows[d.get("key") or dedup_key_from_dict(d)] = (run.get("date", ""), d)
    out = [[k, (d.get("title") or "")[:140], _card(d)["kind"], d.get("source", ""), found, d.get("deadline") or "",
            d.get("url", ""), (d.get("facts") or {}).get("company", "")]
           for k, (found, d) in sorted(rows.items(), key=lambda kv: kv[1][0], reverse=True)]
    # ponytail: one file, 0.4 MB zipped on 1 Jan 2027; split it by year when it passes 1 MB. One row a line,
    # so a day's commit adds only that day's rows.
    lines = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in out)
    config.SEARCH_FILE.write_text('{"fields":["key","title","kind","source","found","deadline","url","company"],"items":[\n'
                                  + lines + "\n]}\n", encoding="utf-8")


def write_feed(limit: int = 100, hunted: bool = False) -> None:
    """Write a compact, key-bearing feed of the top opportunities for the cloud bot
    (Cloudflare Worker) to consume — so it never has to parse the whole history or
    re-derive dedup keys. Union of recent runs, deduped by key, sorted by score.
    hunted=True only for the full hunt: it stamps hunted_at, which every other write carries over."""
    from filters.policy import blend
    from models import dedup_key_from_dict

    data = _load(config.HISTORY_FILE)
    runs = data.get("runs", [])
    # The last 12 DAYS of runs, not the last 12 runs: since 4 Nov the hourly watcher appends a small run
    # each time it alerts (4 on 5 Nov), and 12 runs had started to mean 3 days of the feed, not 12.
    days = set(sorted({r.get("date", "") for r in runs})[-12:])
    by_key: dict = {}
    for run in (r for r in runs if r.get("date", "") in days):    # recent runs cover what's in live digests
        for d in run.get("items", []):
            key = d.get("key") or dedup_key_from_dict(d)
            by_key[key] = {**d, "found": run.get("date", "")}      # latest wins

    def _read(d: dict) -> bool:
        ai = d.get("ai_score", -1)
        return ai is not None and ai >= 0

    def _score(d: dict) -> int:
        return blend(d["ai_score"] if _read(d) else -1, d.get("score", 0))

    # 31 Dec 2026, measured on the cloud feed: 2 of its 100 items had closed (23 and 27 Dec), and 57 had never
    # been read by the model — a rule score of 8 (the rule scorer gives nearly any "Intern" title 8+) sat above
    # items the model had read and scored 5–7. So an item the model read ranks first, then the unread ones.
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()   # IST, no DST
    live = [d for d in by_key.values() if not (d.get("deadline") and str(d["deadline"]) < today)]
    top = sorted(live, key=lambda d: (_read(d), _score(d)), reverse=True)[:limit]
    feed = []
    for d in top:
        feed.append({
            "key": d.get("key") or dedup_key_from_dict(d),
            "title": d.get("title", ""),
            "company": (d.get("facts") or {}).get("company", ""),   # the bot keeps it on a tap, for EDI
            "url": d.get("url", ""),
            "source": d.get("source", ""),
            "score": _score(d),
            "deadline": d.get("deadline"),
            "tags": d.get("tags", []),
            "ai_summary": d.get("ai_summary", ""),
            "action_plan": d.get("action_plan", []),
            "found": d["found"],
            **_card(d),
        })
    # Full UTC times (4 Nov). updated_at = this write, by any run; hunted_at = the last full hunt (5 Nov):
    # the hourly fresh watcher rewrites the feed too, and EDI's "hunted N hours ago" read 17:20 IST for a
    # hunt that ran at 08:02. EDI reads hunted_at first (its a6d0b72).
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if hunted:
        write_search(runs)
    hunted_at = now if hunted else _load(config.FEED_FILE).get("hunted_at")
    _save(config.FEED_FILE, {"updated_at": now, **({"hunted_at": hunted_at} if hunted_at else {}), "items": feed})


# ─── THE CLOUD'S COPY (22 Oct 2026) ──────────────────────────────────────────────────────────
# The daily hunt runs in GitHub Actions and commits these files; the laptop keeps its own copy, which
# Nova's Scout and `resume.apply --list` read. They had drifted apart: on 22 Oct the laptop lacked 25
# of the cloud's 142 runs (among them 21 Oct's Microsoft India interns, 9/10) and held 22 of its own —
# laptop hunts sharing 10–93% of their items with that day's cloud run, so real runs, not stale copies.
# Merging is a union, so nothing either side found is lost.
#
# WHICH repo's copy (28 Dec 2026, #5). This was hard-coded to Mohith535/opportunity-hunter, so a fork's
# laptop sync merged HIS history and seen items into its own, and everything he had already seen was
# deduplicated away for them. The repo is now read, in order, from OH_CLOUD_REPO, from GITHUB_REPOSITORY
# (set inside Actions), and from this clone's `origin` remote, because a fork's origin is the fork.
# If none of them names a GitHub repo, there is nothing to merge from, so the merge is skipped.
ETAG_FILE = config.DATA_DIR / ".cloud_etag"
_REPO = re.compile(r"[\w.-]+/[\w.-]+")


def _origin_url() -> str:
    try:
        return subprocess.run(["git", "-C", str(config.BASE_DIR), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def repo_from_remote(url: str) -> str | None:
    """'https://github.com/a/b.git' or 'git@github.com:a/b.git' -> 'a/b'; anything else -> None."""
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", (url or "").strip())
    return m.group(1) if m else None


def cloud_repo() -> str | None:
    for value in (os.environ.get("OH_CLOUD_REPO", ""), os.environ.get("GITHUB_REPOSITORY", "")):
        if _REPO.fullmatch(value.strip()):
            return value.strip()
    return repo_from_remote(_origin_url())


def cloud_raw() -> str | None:
    repo = cloud_repo()
    return f"https://raw.githubusercontent.com/{repo}/main/data/" if repo else None


def _run_sig(run: dict) -> tuple:
    from models import dedup_key_from_dict  # noqa: PLC0415
    return run.get("date") or "", tuple(sorted(d.get("key") or dedup_key_from_dict(d) for d in run.get("items", [])))


def merge_history(mine: dict, theirs: dict) -> dict:
    """Every run from both copies, once each, in date order (the cloud's run first on a shared date)."""
    runs, sigs = [], set()
    for r in (theirs.get("runs") or []) + (mine.get("runs") or []):
        s = _run_sig(r)
        if s not in sigs:
            sigs.add(s)
            runs.append(r)
    runs.sort(key=lambda r: r.get("date") or "")
    return {"runs": runs}


def merge_seen(mine: dict, theirs: dict) -> dict:
    out = {k: dict(v) for k, v in (theirs.get("items") or {}).items()}
    for k, v in (mine.get("items") or {}).items():
        o = out.setdefault(k, dict(v))
        if o is v or o == v:
            continue
        firsts = [x for x in (o.get("first_seen"), v.get("first_seen")) if x]
        lasts = [x for x in (o.get("last_seen"), v.get("last_seen")) if x]
        if firsts:
            o["first_seen"] = min(firsts)
        if lasts:
            o["last_seen"] = max(lasts)
        o["times_seen"] = max(o.get("times_seen", 1), v.get("times_seen", 1))
    return {"items": out}


def merge_in(theirs_history: dict, theirs_seen: dict | None = None) -> tuple[int, int]:
    """Merge another copy into the local files and refresh the feed. Returns (runs before, after)."""
    mine = _load(config.HISTORY_FILE)
    merged = merge_history(mine, theirs_history)
    before = len(mine.get("runs") or [])
    _save(config.HISTORY_FILE, merged)
    if theirs_seen is not None:
        save_seen(merge_seen(load_seen(), theirs_seen))
    write_feed()
    return before, len(merged["runs"])


def pull_cloud() -> str:
    """Merge the cloud's history + seen into the laptop's copies. Downloads only when the cloud's
    history changed (ETag). One line for the log; never raises."""
    import requests  # noqa: PLC0415
    raw = cloud_raw()
    if not raw:
        return "[data] no GitHub repo to merge from (set OH_CLOUD_REPO=owner/repo); skipped the merge"
    head = {"User-Agent": config.USER_AGENT}
    try:
        etag = ETAG_FILE.read_text(encoding="utf-8").strip() if ETAG_FILE.exists() else ""
        r = requests.get(raw + "history.json", timeout=60,
                         headers={**head, **({"If-None-Match": etag} if etag else {})})
        if r.status_code == 304:
            return "[data] the cloud's history has not changed"
        r.raise_for_status()
        theirs = r.json()
        s = requests.get(raw + "seen_items.json", timeout=60, headers=head)
        seen = s.json() if s.status_code == 200 else None
        before, after = merge_in(theirs, seen)
        if r.headers.get("ETag"):
            ETAG_FILE.write_text(r.headers["ETag"], encoding="utf-8")
        return f"[data] merged the cloud's copy: {before} -> {after} runs"
    except (requests.RequestException, ValueError, OSError) as e:
        return f"[data] could not merge the cloud's copy: {type(e).__name__}"


if __name__ == "__main__":
    # py -m store --pull         merge the cloud's copy (also run every 30 min by resume.sync)
    # py -m store --merge DIR    merge a backup (history.json, seen_items.json in DIR), e.g. after
    #                            `git checkout -- data/` + `git pull` — so local-only runs survive a pull
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["--pull"]:
        print(pull_cloud())
    elif sys.argv[1:2] == ["--merge"] and len(sys.argv) == 3:
        from pathlib import Path  # noqa: PLC0415
        d = Path(sys.argv[2])
        b, a = merge_in(_load(d / "history.json"), _load(d / "seen_items.json") or None)
        print(f"[data] merged {d}: {b} -> {a} runs")
    else:
        print("usage: py -m store --pull | --merge DIR")
