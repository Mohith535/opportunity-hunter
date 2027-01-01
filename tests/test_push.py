"""Tests for Phase 5A — packs to Telegram from the daily cloud run (resume/push.py), and the
public-log redaction that has to be true before his target is allowed into the cloud.

Two failure classes matter most. Sending the wrong thing (a ⛔ job, a hackathon, yesterday's items
again) wastes the one notification a day he actually reads. Printing the wrong thing is worse: the
repo is public, so the Action log is public, and a target's goal is personal by design.

Run:  python tests/test_push.py
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import resume.push as P
from resume.eligibility import CHECK, NO, YES, Verdict


# Never reach the live bot from a test: .env carries OH_WORKER_URL on his laptop.
from filters import outcomes as _outcomes
_outcomes.reset_cache({"likes": {}, "avoids": {}, "signals": 0})

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

# ── 1. only today's run, so nothing is sent twice ────────────────────────────────────────────
fd, hp = tempfile.mkstemp(suffix=".json"); os.close(fd)
_old_hist = config.HISTORY_FILE
config.HISTORY_FILE = Path(hp)
today = date.today()
Path(hp).write_text(json.dumps({"runs": [{"date": (today - timedelta(days=1)).isoformat(), "items": [{"title": "old"}]}]}),
                    encoding="utf-8")
check("1a. yesterday's run is not today's", P.latest_run() == [])
check("1b. --any-day takes it anyway (testing)", [i["title"] for i in P.latest_run(any_day=True)] == ["old"])
Path(hp).write_text(json.dumps({"runs": [{"date": today.isoformat(), "items": [{"title": "new"}]}]}), encoding="utf-8")
check("1c. today's run is used", [i["title"] for i in P.latest_run()] == ["new"])
Path(hp).write_text("not json", encoding="utf-8")
check("1d. a broken history is an empty day, not a crash", P.latest_run() == [])
config.HISTORY_FILE = _old_hist
os.unlink(hp)

# ── 2. which rows get a pack ─────────────────────────────────────────────────────────────────
def row(n, title, tags, score, level, off=False):
    return (n, {"title": title, "url": f"https://x/{n}", "source": "unstop", "tags": tags,
                "description": "internship"}, score, Verdict(level, []), off)

rows = [row(1, "Backend Developer Internship", ["internship"], 9, YES),
        row(2, "Senior .Net Developer", ["job"], 10, NO),
        row(3, "AI Hackathon", ["hackathon"], 10, YES),
        row(4, "Data Analyst Internship", ["internship"], 6, YES),
        row(5, "ML Engineer Intern", ["internship"], 8, CHECK),
        row(6, "Marketing Internship", ["internship"], 9, YES, off=True)]
got = [r[1]["title"] for r in P.pick(rows, 7)]
check("2a. a ⛔ job never gets a pack", "Senior .Net Developer" not in got, got)
check("2b. a hackathon does not need a resume", "AI Hackathon" not in got, got)
check("2c. below the bar is left out", "Data Analyst Internship" not in got, got)
check("2d. ⚠ CHECK still gets a pack (the card says what to check)", "ML Engineer Intern" in got, got)
check("2e. off-focus is left out", "Marketing Internship" not in got, got)
check("2f. order is kept", got == ["Backend Developer Internship", "ML Engineer Intern"], got)

# ── 3. the card ──────────────────────────────────────────────────────────────────────────────
item = {"title": "R&D <Intern> — AI & Agents", "url": "https://unstop.com/x", "source": "unstop",
        "tags": ["internship"], "deadline": (today + timedelta(days=5)).isoformat(), "key": "abc123def456"}
pack = {"company": "Acme & Co", "full": {"location": "Mumbai", "pay_note": "Rs 30,000/month",
                                         "apply_url": "https://acme.example/apply"}}
v = Verdict(CHECK, [(CHECK, "courses listed: mba1 — B.Tech not named"), (YES, "passout 2029 accepted")])
fit = [("python", "BUILT", "x"), ("docker", "LEARNED", "y"), ("php", "GAP", "")]
c = P.card(item, 8, v, pack, fit, "✓ a tier-1 role for you (ai agents)")
check("3a. HTML is escaped (R&D <Intern> cannot break the caption)",
      "R&amp;D &lt;Intern&gt;" in c and "Acme &amp; Co" in c, c[:120])
check("3b. the warning is on the card", "B.Tech not named" in c, c)
check("3c. fit counts and gaps", "2 of 3 skills backed (1 built, 1 studied)" in c and "gap: php" in c, c)
check("3d. days left are counted", "(5 days)" in c, c)
check("3e. why it ranks here", "tier-1 role" in c, c)
huge = dict(item, title="T" * 500)
big = P.card(huge, 8, Verdict(YES, []), dict(pack, company="C" * 900), fit, "N" * 900)
check("3f. never over Telegram's 1024-character caption limit", P._visible_len(big) <= 1024, P._visible_len(big))

# 3g–3l. Two judgements, one word (21 Oct). StackAdapt's card read "tier-1 · RULES NOT STATED · 10/10 ·
# Tailoring failed: this is your base resume · 4 of 43 lines changed" — four signals, no decision, and
# two of them contradicting each other.
from resume.apply import fit_of, recommendation
go_rows = [(0, "Python and REST APIs", "Its web dashboard runs on a JSON REST API…", "TaskFlow"),
           (0, "Experience with LLMs", "Ten specialist agents (Google ADK)…", "Nova"),
           (0, "Go and Kafka", "", ""), (1, "Nice: Rust", "", "")]
check("3g. fit counts the must-haves his work answers", fit_of(go_rows) == (2, 3, ["Go and Kafka"]), fit_of(go_rows))
check("3h. eligible + half the must-haves → APPLY", recommendation(Verdict(YES, []), go_rows)[0] == "APPLY")
sa_rows = [(0, "Go", "", ""), (0, "Kafka, SQS or Kinesis", "", ""), (0, "Distributed systems", "(skills: SQL)", "")]
w, why = recommendation(Verdict(YES, []), sa_rows)
check("3i. eligible but a weak fit → STRETCH, naming the gaps", w == "STRETCH" and "1 of its 3" in why and "Go" in why, (w, why))
w, why = recommendation(Verdict(CHECK, [(CHECK, "remote only from inside Canada — needs them to hire from abroad")]), go_rows)
check("3j. eligibility unknown → VERIFY with the reason, whatever the fit", w == "VERIFY" and "Canada" in why, (w, why))
check("3k. a stated rule → SKIP", recommendation(Verdict(NO, [(NO, "needs citizenship")]), go_rows) == ("SKIP", "needs citizenship"))
sa = P.card(item, 8, Verdict(CHECK, [(CHECK, "remote only from inside Canada — needs them to hire from abroad")]),
            dict(pack, report={"tailoring": "failed", "changed": (4, 43), "match_rows": sa_rows}), fit)
check("3l. the card leads with the decision, and 4-of-43 is PARTIAL, not 'your base resume'",
      "→ <b>VERIFY</b>" in sa and "PARTIAL" in sa and "base resume" not in sa, sa)
gc = P.card(item, 8, Verdict(YES, []), dict(pack, report={"tailoring": "evidence", "match_rows": go_rows}), fit)
check("3l2. the card says WHICH of its asks his projects answer (4 Nov: the plan's 'why you match')",
      "Why you:" in gc and "← TaskFlow" in gc and "← Nova" in gc and gc.index("Why you") < gc.index("Fit:"), gc)
check("3l3. ...and says nothing when no ask is answered", "Why you" not in sa, sa)
duties = [(2, "Take features or small products from idea to production", "", "")] * 13 + \
         [(2, "Build REST APIs", "Its web dashboard runs on a JSON REST API…", "TaskFlow")] * 4
check("3m. duties are not requirements: a duty-only posting is not a STRETCH (the dry run said 4 of 17)",
      recommendation(Verdict(YES, []), duties)[0] == "APPLY")
noise = [(0, "Familiarity with REST API development", "token-protected GET/PUT REST API…", "OPHunter"),
         (0, "Fresher-level candidates, including students and recent graduates, are welcome.", "", ""),
         (0, "Ability to contribute responsibly in a fast-paced environment.", "", ""),
         (0, "Proficiency in Go and Kafka", "", "")]
check("3n. only checkable requirements count: 'freshers welcome' is not a gap, 'Go and Kafka' is",
      fit_of(noise) == (1, 2, ["Proficiency in Go and Kafka"]), fit_of(noise))
from resume.apply import interview_prep
twice = [(0, "Strong understanding of data structures and algorithms", "34 LeetCode problems solved in C", "LeetCode solutions"),
         (0, "Excellent problem-solving skills and attention to detail.", "", "")]
check("3o. a skill shown elsewhere on the page is not a gap (the matcher only caps repetition)",
      fit_of(twice)[2] == [] or "problem-solving" not in " ".join(fit_of(twice)[2]), fit_of(twice))
prep = "\n".join(interview_prep(noise + [(0, "Improve performance", "Each download under its own deadline: **218 s → 69 s**.", "OPHunter")]))
check("3p. interview prep: the story, the measured number — never a status code like 401",
      "218 s → 69 s" in prep and "number ready:** 401" not in prep and "Your story:** OPHunter" in prep, prep)
check("3q. ...and gaps are real requirements only, with the honest line instead of a bluff",
      "Go and Kafka" in prep and "Fresher-level" not in prep and "Never claim it" in prep)

# ── the Sunday shortlist: "the RIGHT 5–10 opportunities every week" ─────────────────────────────
wk = [(1, {"title": "ML <Intern>", "key": "k1", "tags": ["internship"]}, 10, Verdict(YES, []), False),
      (2, {"title": "Ruled out", "key": "k2", "tags": ["internship"]}, 10, Verdict(NO, [(NO, "x")]), False),
      (3, {"title": "Already applied", "key": "k3", "tags": ["internship"]}, 10, Verdict(YES, []), False),
      (4, {"title": "Weak", "key": "k4", "tags": ["internship"]}, 6, Verdict(YES, []), False),
      (5, {"title": "Check this", "key": "k5", "tags": ["internship"]}, 8, Verdict(CHECK, [(CHECK, "c")]), False)]
text, kb = P.weekly_message(wk, {"k3"}, n=8)
check("3r. shortlist: eligible-or-check, 8+, not acted on — ruled out / applied / weak are left out",
      "ML &lt;Intern&gt;" in text and "Check this" in text and not any(t in text for t in ("Ruled out", "Already applied", "Weak")), text)
check("3s. one 📦 Pack button per pick, wired to the bot's existing pack:<key> handler, within 64 bytes",
      [b["callback_data"] for r in kb for b in r] == ["pack:k1", "pack:k5"]
      and all(len(b["callback_data"].encode()) <= 64 for r in kb for b in r))
check("3t. nothing clears the bar → nothing is sent", P.weekly_message(wk[1:4], {"k3"}) == ("", []))

# ── the cover letter, from the same rows as the resume (21 Oct) ──────────────────────────────────
from resume.cover import letter_from_rows
crow = [(0, "Familiarity with REST API development is useful.", "Its API is a FastAPI service: POST /remember.", "nova-cortex"),
        (2, "Write clean, efficient code", "I put each download under its own deadline: 218 s → 69 s.", "OPHunter"),
        (2, "Ship features", "Runs always-on (AWS Lambda + Bedrock).", "nova-cortex"),
        (0, "Go and Kafka", "", "")]
cl = letter_from_rows({"basics": {"name": "K MOHITH KANNAN", "email": "a@b.c", "phone": "+91 1"},
                       "education": [{"institution": "SRM", "endDate": "2029"}]}, crow, "Acme", "SWE Intern")
check("3u. the letter quotes the posting and answers with his verified sentences, joined as they start",
      "nova-cortex's API is a FastAPI service" in cl and "in OPHunter, I put each download" in cl
      and "nova-cortex runs always-on" in cl, cl)
check("3v. 'why this company' is his to write — a marked line, never an invented reason",
      "YOUR REASON" in cl and "admire" not in cl.lower() and "passion" not in cl.lower())
check("3w. no gap is written into the letter, and 'is useful' is not quoted back",
      "Kafka" not in cl and "is useful" not in cl)
check("3x. short enough to be read: under 250 words, his name and phone at the end",
      len(cl.split()) < 250 and cl.rstrip().splitlines()[-2] == "K Mohith Kannan" and "+91 1" in cl)
check("3y. no evidence → no letter", letter_from_rows({}, [(0, "Go", "", "")], "Acme", "SWE") == "")

# ── 4. buttons reuse the Worker's existing actions ───────────────────────────────────────────
kb = P.buttons(item, pack)
cbs = [b["callback_data"] for r in kb for b in r if "callback_data" in b]
check("4a. Applied / Skip / Remind, keyed like the digest",
      cbs == ["applied:abc123def456", "skip:abc123def456", "remind:abc123def456"], cbs)
check("4b. callback_data within Telegram's 64 bytes", all(len(x.encode()) <= 64 for x in cbs))
check("4c. the apply link comes from the full listing", kb[0][0]["url"] == "https://acme.example/apply")
kb2 = P.buttons(dict(item, url="javascript:alert(1)", key=""), {"full": {}})
check("4d. a non-http link gets no button; a missing key is derived",
      all("url" not in b for r in kb2 for b in r) and all(":" in b["callback_data"] and len(b["callback_data"]) > 8
                                                        for b in kb2[-1]))

pk_ = P.buttons(item, {"company": "Karya", "full": {}})
check("4e. a company he can ask for a referral gets a 👥 button: an SRM search he opens himself",
      any("linkedin.com/search/results/people" in b.get("url", "") and "Karya+SRM" in b["url"] for r in pk_ for b in r)
      and not any("linkedin" in b.get("url", "") for r in kb2 for b in r), pk_)

# ── 5. it never sends when it should not ─────────────────────────────────────────────────────
import requests
calls = []
_old_post = requests.post
requests.post = lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("network"))
_old_tok, _old_chat = config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID
import resume.apply as A
_old_profile = A._profile
try:
    check("5a. OH_PACKS=0 switches it off", P.run(n=0) == 0 and not calls)
    A._profile = lambda: {}
    check("5b. no career profile, no pack", P.run(n=3) == 0 and not calls)
    A._profile = lambda: {"basics": {"name": "x"}}
    config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID = "", ""
    check("5c. Telegram not configured → nothing sent", P.run(n=3) == 0 and not calls)
finally:
    A._profile = _old_profile
    config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID = _old_tok, _old_chat
    requests.post = _old_post

# ── 6. an error log never carries the bot token ──────────────────────────────────────────────
logged = []
_old_log = P.log
P.log = lambda msg, level="INFO": logged.append(msg)
config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID = "123456:SECRET-TOKEN-VALUE", "42"
def boom(url, **k):
    raise requests.ConnectionError(f"Max retries exceeded with url: {url}")
requests.post = boom
fd, fp = tempfile.mkstemp(suffix=".pdf"); os.close(fd)
try:
    mid = P._send_document(Path(fp), "r.pdf", "cap")
    check("6a. a failed send returns None", mid is None)
    check("6b. the log names the error but not the token",
          logged and all("SECRET-TOKEN" not in m for m in logged), logged)
finally:
    requests.post = _old_post
    P.log = _old_log
    config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID = _old_tok, _old_chat
    os.unlink(fp)

# ── 7. public logs: the target stays private ─────────────────────────────────────────────────
from filters import target
import daily_brief
from models import Opportunity
fd, tp = tempfile.mkstemp(suffix=".json"); os.close(fd)
Path(tp).write_text(json.dumps({"active": True, "goal": "PRIVATE-REASON-XYZ internship in Pune",
                                "locations": ["pune"], "min_pay_per_month": 27000, "focus": ["internship"]}),
                    encoding="utf-8")
_old_tf, _old_pl = target.TARGET_FILE, config.PUBLIC_LOGS
target.TARGET_FILE = Path(tp); target.reset_cache()
it = Opportunity("Backend Intern", "https://x/b", "unstop", "internship", tags=["internship"],
                 raw={"cities": ["Pune"], "pay_max": 35000})
try:
    config.PUBLIC_LOGS = False
    check("7a. locally the goal is shown", "PRIVATE-REASON-XYZ" in target.describe())
    check("7b. locally the brief explains the target nudge", "in Pune" in daily_brief._render_item(it, False).plain)
    config.PUBLIC_LOGS = True
    d = target.describe()
    check("7c. in public logs the goal is not", "PRIVATE-REASON" not in d and "Pune" not in d.title() and "27" not in d, d)
    txt = daily_brief._render_item(it, False).plain
    check("7d. in public logs the brief drops the per-item target note",
          "in Pune" not in txt and "35,000" not in txt, txt)
finally:
    target.TARGET_FILE, config.PUBLIC_LOGS = _old_tf, _old_pl
    target.reset_cache()
    os.unlink(tp)

# ── 8. the secret the cloud decodes is the file you have ─────────────────────────────────────
import sync_secrets as S
raw = json.dumps({"basics": {"name": "Ωmega é"}, "projects": [{"x": "y" * 400}] * 60}).encode("utf-8")
packed = S.encode(raw, True)
check("8a. gzip+base64 round-trips byte for byte", S.decode(packed, True) == raw)
check("8b. packing shrinks a profile-shaped file", len(packed) < len(raw) / 2, f"{len(packed)} vs {len(raw)}")
pretty = json.dumps({"goal": "x", "roles": {"tier1": ["a", "b"]}}, indent=2).encode()
one = S.encode(pretty, False)
check("8c. the target goes as ONE line (GitHub masks multi-line secrets line by line)",
      "\n" not in one and json.loads(one) == json.loads(pretty), one)

# ── 9. the target: laptop and phone, whichever changed last wins ─────────────────────────────
import time as _time
class _Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body, self.ok = status, body, 200 <= status < 300
    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body

fd, tf = tempfile.mkstemp(suffix=".json"); os.close(fd)
local = {"active": True, "goal": "laptop", "locations": ["mumbai"]}
Path(tf).write_text(json.dumps(local), encoding="utf-8")
now = _time.time()
os.utime(tf, (now - 3600, now - 3600))                       # the laptop file is an hour old
os.environ["OH_WORKER_URL"], os.environ["OH_WORKER_TOKEN"] = "https://bot.example.dev", "t0k"
put_calls = []
_old_get, _old_put = requests.get, requests.put
try:
    from datetime import datetime as _dt, timezone as _tz
    phone_ts = _dt.fromtimestamp(now - 60, _tz.utc).isoformat()
    requests.get = lambda url, **k: _Resp(200, {"target": {"active": True, "goal": "phone", "locations": ["pune"]},
                                                "updated_at": phone_ts, "source": "phone"})
    requests.put = lambda url, **k: put_calls.append(k.get("json")) or _Resp(200, {"ok": True})
    msg = target.sync_with_bot(Path(tf))
    got = json.loads(Path(tf).read_text(encoding="utf-8"))
    check("9a. a newer phone edit is pulled into the laptop file",
          got["goal"] == "phone" and "phone" in msg and not put_calls, (msg, got))
    check("9b. the pulled file carries the phone's time, so the next sync is a no-op",
          abs(os.path.getmtime(tf) - (now - 60)) < 2 and target.sync_with_bot(Path(tf)) == "in sync with the bot")

    Path(tf).write_text(json.dumps(local), encoding="utf-8")      # edited on the laptop just now
    msg = target.sync_with_bot(Path(tf))
    check("9c. a newer laptop edit is sent to the bot",
          msg == "sent to the bot" and put_calls and put_calls[-1]["target"]["goal"] == "laptop", (msg, put_calls[-1:]))

    # A stale read (KV lags a phone edit by up to a minute) makes the laptop think it is newer; the bot
    # answers 409 with its newer copy, and the laptop must TAKE it, not report a failure.
    Path(tf).write_text(json.dumps(local), encoding="utf-8")
    newer = _dt.fromtimestamp(_time.time() + 30, _tz.utc).isoformat()
    requests.get = lambda url, **k: _Resp(404)
    requests.put = lambda url, **k: _Resp(409, {"target": {"active": True, "goal": "phone-newest"},
                                                "updated_at": newer, "source": "phone"})
    msg = target.sync_with_bot(Path(tf))
    check("9c2. a 409 means the phone's newer copy wins, and the laptop takes it",
          json.loads(Path(tf).read_text(encoding="utf-8"))["goal"] == "phone-newest" and "phone" in msg, msg)
    requests.put = lambda url, **k: put_calls.append(k.get("json")) or _Resp(200, {"ok": True})

    requests.get = lambda url, **k: _Resp(401)
    before = Path(tf).read_text(encoding="utf-8")
    msg = target.sync_with_bot(Path(tf))
    check("9d. a refused token changes nothing and says so",
          "HTTP 401" in msg and Path(tf).read_text(encoding="utf-8") == before, msg)

    requests.get = lambda url, **k: (_ for _ in ()).throw(requests.ConnectionError("down"))
    check("9e. an unreachable bot never raises", "unavailable" in target.sync_with_bot(Path(tf)))

    del os.environ["OH_WORKER_URL"]
    check("9f. no bot configured → silent no-op", target.sync_with_bot(Path(tf)) == "")
finally:
    requests.get, requests.put = _old_get, _old_put
    os.environ.pop("OH_WORKER_URL", None); os.environ.pop("OH_WORKER_TOKEN", None)
    os.unlink(tf)

# ── 10. one pack on request (📦 / /pack N) ───────────────────────────────────────────────────
check("10a. --key refuses anything that is not a 12-hex item key",
      P.run_key("../../etc", dry=True) == 0 and P.run_key("", dry=True) == 0)
fd, hp = tempfile.mkstemp(suffix=".json"); os.close(fd)
config.HISTORY_FILE = Path(hp)
from models import dedup_key_from_dict
old_item = {"title": "Backend Intern", "url": "https://x/old", "source": "unstop"}      # an old run: no "key"
Path(hp).write_text(json.dumps({"runs": [{"date": "2026-09-01", "items": [old_item]},
                                         {"date": "2026-09-27", "items": [{"title": "New", "url": "u", "key": "aaaaaaaaaaaa"}]}]}),
                    encoding="utf-8")
try:
    check("10b. a key is found across ALL of history, even in runs saved before keys were stored",
          (P.find_by_key(dedup_key_from_dict(old_item)) or {}).get("url") == "https://x/old")
    check("10c. an unknown key is None", P.find_by_key("bbbbbbbbbbbb") is None)
finally:
    config.HISTORY_FILE = _old_hist
    os.unlink(hp)

# ── 10b. a job EDI handed over (IntakePacket v1) ─────────────────────────────────────────────
pk = {"v": 1, "source": "edi", "title": "Software Engineer Intern", "company": "Electronic Arts",
      "team": "EA Mobile - Slingshot Games (India)", "location": "Hyderabad, Telangana, India",
      "work_model": "Hybrid", "worker_type": "Intern - Temporary Employee", "paid": True, "deadline": None,
      "url": "https://jobs.ea.com/x/216034", "jd": "posting " * 60,
      "requirements": {"must": ["Solid programming skills"], "bonus": [], "responsibilities": []},
      "keywords": ["Java"], "research": {"answer": "They make mobile games.", "sources": []},
      "his_words": "PRIVATE WORDS", "edi_ref": "apply-to-ea"}
it, fl = P.intake_item("abcdef123456", pk)
check("10d. packet → item: key, title, url, kind, EDI's exact requirements carried through",
      it["key"] == "abcdef123456" and it["title"] == "Software Engineer Intern — Electronic Arts"
      and it["tags"][0] == "internship" and it["requirements"]["must"] == ["Solid programming skills"])
check("10e. packet → full: company, place, paid, hybrid is NOT remote",
      fl["company"] == "Electronic Arts" and fl["location"].startswith("Hyderabad") and fl["pay_note"] == "paid"
      and fl["remote"] is False and "Hybrid" in fl["employment_type"])
check("10f. his private words never travel into the pack", "PRIVATE WORDS" not in json.dumps([it, fl]))
check("10g. --intake refuses anything that is not a 12-hex key, without a network call",
      P.fetch_intake("../etc/passwd") is None and P.fetch_intake("") is None)

# ── 11. the 📦 button on the digest ──────────────────────────────────────────────────────────
import main as M
intern = Opportunity("Backend Developer Internship", "https://x/i", "unstop", "internship", tags=["internship"])
hack = Opportunity("AI Hackathon", "https://x/h", "devpost", "hackathon", tags=["hackathon"])
intern.score = hack.score = 9
_, kb = M._telegram_digest([intern, hack], [])
cbs = [b.get("callback_data", "") for row in kb for b in row]
check("11a. an internship gets a 📦 Pack button", f"pack:{intern.dedup_key()}" in cbs, cbs)
texts = {b.get("callback_data"): b["text"] for row in kb for b in row}
check("11b. a hackathon gets a 🗺 Prep button: a prep sheet, not a resume", texts.get(f"pack:{hack.dedup_key()}") == "🗺 Prep", texts)
intern.raw, hack.raw = {"checked": "2027-01-01"}, {"checked": "failed"}
txt, _ = M._telegram_digest([intern, hack], [])
intern.raw = hack.raw = {}
check("11c. the digest says when the full posting was read, when it couldn't be, and nothing otherwise",
      txt.count("Full posting read today") == 1 and txt.count("Couldn't open the full posting") == 1
      and "posting" not in M._telegram_digest([intern, hack], [])[0], txt)

print("=" * 72)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 72)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
