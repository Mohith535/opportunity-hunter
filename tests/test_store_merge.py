"""Tests for merging the cloud's history into the laptop's (22 Oct 2026).

Run:  python tests/test_store_merge.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import store

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

# Never touch the real data/: every path points into a temp folder.
tmp = Path(tempfile.mkdtemp())
config.HISTORY_FILE, config.SEEN_FILE, config.FEED_FILE = tmp / "history.json", tmp / "seen.json", tmp / "feed.json"
config.SEARCH_FILE = tmp / "search.json"
store.ETAG_FILE = tmp / ".cloud_etag"

def item(k, score=5):
    return {"key": k, "title": f"T{k}", "url": f"https://x/{k}", "source": "s", "score": score, "tags": []}

cloud = {"runs": [{"date": "2026-10-19", "items": [item("a")]},
                  {"date": "2026-10-21", "items": [dict(item("m", 9), facts={"company": "Zenotalent"})]}]}
laptop = {"runs": [{"date": "2026-10-19", "items": [item("a")]}, {"date": "2026-10-20", "items": [item("l")]}]}
m = store.merge_history(laptop, cloud)
check("1. both copies' runs, a shared run once, in date order",
      [r["date"] for r in m["runs"]] == ["2026-10-19", "2026-10-20", "2026-10-21"], m)
check("2. merging again changes nothing (the 30-minute sync is idempotent)", store.merge_history(m, cloud) == m)
same_day = store.merge_history({"runs": [{"date": "2026-10-21", "items": [item("l2")]}]}, cloud)
check("3. two different runs on the same day are both kept, the cloud's first",
      [r["items"][0]["key"] for r in same_day["runs"]] == ["a", "m", "l2"])

s = store.merge_seen({"items": {"k": {"title": "K", "first_seen": "2026-10-01", "last_seen": "2026-10-10", "times_seen": 4},
                                "only_mine": {"title": "X", "first_seen": "2026-10-02", "times_seen": 1}}},
                     {"items": {"k": {"title": "K", "first_seen": "2026-09-30", "last_seen": "2026-10-05", "times_seen": 2}}})
check("4. seen: earliest first_seen, latest last_seen, most times_seen, nothing dropped",
      s["items"]["k"] == {"title": "K", "first_seen": "2026-09-30", "last_seen": "2026-10-10", "times_seen": 4}
      and "only_mine" in s["items"], s)

config.HISTORY_FILE.write_text(json.dumps(laptop), encoding="utf-8")
before, after = store.merge_in(cloud, {"items": {}})
feed = json.loads(config.FEED_FILE.read_text(encoding="utf-8"))
check("5. merge_in writes the union and refreshes the feed — the cloud's 9/10 is on top",
      (before, after) == (2, 3) and feed["items"][0]["key"] == "m", (before, after, feed["items"][:1]))
import re
check("5b. the feed's updated_at is a full UTC time, so EDI's 'hunted N hours ago' is not a guess",
      re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", feed["updated_at"]), feed["updated_at"])
check("5c. the feed carries the company, so a tap stores it for EDI; unknown is ''",
      feed["items"][0]["company"] == "Zenotalent" and feed["items"][1]["company"] == "", feed["items"][:2])

_kept = {f: f.read_text(encoding="utf-8") for f in (config.HISTORY_FILE, config.FEED_FILE)}   # 6–7 build on these
# 5 Nov: the hunt committed at 02:32Z, but the hourly fresh watcher rewrote the feed at 11:50Z, and EDI's
# "hunted N hours ago" read the watcher's time. hunted_at is the hunt's; every other write carries it.
config.FEED_FILE.write_text(json.dumps({"updated_at": "2026-11-05T02:32:31Z", "hunted_at": "2026-11-05T02:32:31Z",
                                        "items": []}), encoding="utf-8")
store.write_feed()                                   # the fresh watcher (or a laptop merge): not a hunt
f1 = json.loads(config.FEED_FILE.read_text(encoding="utf-8"))
store.write_feed(hunted=True)                        # the next morning's hunt
f2 = json.loads(config.FEED_FILE.read_text(encoding="utf-8"))
check("5d. hunted_at moves only with a hunt: a fresh write keeps 02:32Z while updated_at moves on",
      f1["hunted_at"] == "2026-11-05T02:32:31Z" and f1["updated_at"] != "2026-11-05T02:32:31Z"
      and f2["hunted_at"] == f2["updated_at"], (f1.get("hunted_at"), f2.get("hunted_at")))

# 13 small watcher runs today must not push yesterday's whole hunt out of the feed (runs[-12:] did).
config.HISTORY_FILE.write_text(json.dumps({"runs": [{"date": "2026-11-04", "items": [item("hunt")]}]
                                          + [{"date": "2026-11-05", "items": [item(f"f{n}")]} for n in range(13)]}),
                               encoding="utf-8")
store.write_feed()
keys = {d["key"] for d in json.loads(config.FEED_FILE.read_text(encoding="utf-8"))["items"]}
check("5e. the feed covers the last 12 days of runs, not the last 12 runs", "hunt" in keys and len(keys) == 14, keys)

# 31 Dec 2026: the bot's feed still carried DSA CHALLENGE (closed 23 Dec) and SELECT Makeathon (27 Dec), and
# 57 of its 100 items were never read by the model: a rule 8 kept for an item the model never judged sat
# above items it had read and scored 5–7, so unread US internships filled the bot and the Mini App.
from datetime import datetime, timedelta, timezone
today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
def dated(k, days, **kw):
    return dict(item(k, kw.pop("score", 5)), deadline=(today + timedelta(days=days)).isoformat(), **kw)
config.HISTORY_FILE.write_text(json.dumps({"runs": [{"date": today.isoformat(), "items": [
    dated("closed", -1), dated("closes_today", 0), item("undated"),
    dict(item("unread", 8), ai_score=-1), dict(item("read", 6), ai_score=6), dict(item("legacy", 7), ai_score=None)]}]}),
    encoding="utf-8")
store.write_feed()
got = [d["key"] for d in json.loads(config.FEED_FILE.read_text(encoding="utf-8"))["items"]]
check("5f. a deadline before today (IST) leaves the feed; one closing today and one with no date stay",
      "closed" not in got and {"closes_today", "undated"} <= set(got), got)
check("5g. an item the model read ranks above one it never read, whatever the rule score said",
      got.index("read") < got.index("unread") and got.index("read") < got.index("legacy"), got)
check("5h. among unread items the rule score still orders them", got.index("unread") < got.index("legacy"), got)

# 1 Jan 2027: the app's Today screen was built to show the hook line, but the feed never carried it. The feed
# now says what a card needs: kind, place, whether that is abroad, the hook, and whether the posting was read.
def job(k, title, **facts):
    return dict(item(k, 7), title=title, tags=["internship"], source="unstop", facts=facts)
config.HISTORY_FILE.write_text(json.dumps({"runs": [
    {"date": (today - timedelta(days=3)).isoformat(), "items": [
        dict(item("gsoc"), title="Google Summer of Code 2026", tags=[], source="programs", deadline="2026-04-08"),
        dict(item("paper"), title="Scaling laws", source="arxiv"), dict(item("hn"), title="Show HN: x", source="hackernews"),
        job("again", "AI Intern")]},
    {"date": today.isoformat(), "items": [
        dict(job("mum", "ML Intern", cities=["Mumbai", "Pune", "Delhi"], checked=today.isoformat()), pitch="💰 ₹30,000/month"),
        job("rem", "Backend Intern", remote=True), job("us", "SWE Intern", location="Austin; New York City"),
        job("both", "Data Intern", location="Bengaluru, India; Seattle, WA"), job("again", "AI Intern"), item("bare")]}]}),
    encoding="utf-8")
store.write_feed(hunted=True)
by = {d["key"]: d for d in json.loads(config.FEED_FILE.read_text(encoding="utf-8"))["items"]}
check("5i. each card says its kind, where it is, and carries the hook line",
      by["mum"]["kind"] == "internship" and by["mum"]["place"] == "Mumbai, Pune +1" and by["mum"]["pitch"] == "💰 ₹30,000/month", by["mum"])
check("5j. abroad only when no place on the list is in India",
      [by[k]["abroad"] for k in ("mum", "rem", "us", "both", "bare")] == [False, False, True, False, False]
      and by["rem"]["place"] == "Remote" and by["bare"]["place"] == "", {k: by[k]["abroad"] for k in by})
check("5k. ...whether the full posting was read, and the day it was found",
      by["mum"]["checked"] == today.isoformat() and by["rem"]["checked"] == "" and by["mum"]["found"] == today.isoformat(), by["mum"])
ix = json.loads(config.SEARCH_FILE.read_text(encoding="utf-8"))
rows = {r[0]: dict(zip(ix["fields"], r)) for r in ix["items"]}
check("5l. the search list holds every opportunity ever seen, once, newest first, closed ones too",
      "gsoc" in rows and len(ix["items"]) == len(rows) and rows["again"]["found"] == today.isoformat()
      and [r[ix["fields"].index("found")] for r in ix["items"]] == sorted((r[ix["fields"].index("found")] for r in ix["items"]), reverse=True), rows)
check("5m. ...but no papers or news", "paper" not in rows and "hn" not in rows, list(rows))
size = config.SEARCH_FILE.stat().st_mtime_ns
config.SEARCH_FILE.write_text("{}", encoding="utf-8")
store.write_feed()
check("5n. only the full hunt rewrites it: the hourly watcher must not add a commit-sized file 17 times a day",
      config.SEARCH_FILE.read_text(encoding="utf-8") == "{}")
for f, text in _kept.items():
    f.write_text(text, encoding="utf-8")

class _Resp:
    def __init__(self, code, body=None, etag=""):
        self.status_code, self._b, self.headers = code, body, ({"ETag": etag} if etag else {})
    def json(self): return self._b
    def raise_for_status(self):
        if self.status_code >= 400:
            raise store_requests.HTTPError(str(self.status_code))
import requests as store_requests
calls, urls = [], []
def fake_get(url, timeout=None, headers=None):
    urls.append(url)
    calls.append((url.rsplit("/", 1)[-1], (headers or {}).get("If-None-Match")))
    if (headers or {}).get("If-None-Match") == '"v1"':
        return _Resp(304)
    return _Resp(200, cloud if url.endswith("history.json") else {"items": {}}, '"v1"' if url.endswith("history.json") else "")
_g = store_requests.get
store_requests.get = fake_get
os.environ.pop("GITHUB_REPOSITORY", None)
os.environ["OH_CLOUD_REPO"] = "someone/their-fork"
try:
    first = store.pull_cloud()
    second = store.pull_cloud()
finally:
    store_requests.get = _g
check("6. the first pull merges and keeps the ETag; the next asks If-None-Match and downloads nothing",
      "merged" in first and "not changed" in second and calls[-1] == ("history.json", '"v1"')
      and len(calls) == 3, (first, second, calls))
store_requests.get = lambda *a, **k: (_ for _ in ()).throw(store_requests.ConnectionError("offline"))
try:
    offline = store.pull_cloud()
finally:
    store_requests.get = _g
check("7. offline: one log line, no crash, the local file untouched",
      "could not merge" in offline and len(json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))["runs"]) == 3)

# 8-11 (#5): a fork merges ITS OWN cloud copy, never Mohith535's. The URL used to be hard-coded.
check("8. the merge reads the repo it is told to, not Mohith535's",
      urls and all("/someone/their-fork/main/data/" in u for u in urls)
      and not any("Mohith535" in u for u in urls), urls)
check("9. a fork's origin remote names the fork (https and ssh)",
      store.repo_from_remote("https://github.com/someone/their-fork.git") == "someone/their-fork"
      and store.repo_from_remote("git@github.com:someone/their-fork.git") == "someone/their-fork"
      and store.repo_from_remote("https://gitlab.com/a/b.git") is None)
del os.environ["OH_CLOUD_REPO"]
_o = store._origin_url
store._origin_url = lambda: "git@github.com:someone/their-fork.git"
check("10. with no setting, the clone's own origin decides", store.cloud_repo() == "someone/their-fork",
      store.cloud_repo())
store._origin_url = lambda: ""
n = len(urls)
skipped = store.pull_cloud()
store._origin_url = _o
check("11. no GitHub repo at all: the merge is skipped and nothing is downloaded",
      "skipped" in skipped and len(urls) == n, skipped)

print("=" * 72)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 72)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
