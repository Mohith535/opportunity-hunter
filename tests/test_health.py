"""The hunt's own health: what it records, and when it warns (health.py).

Why these exist: in the 30 morning hunts from 3 Dec 2026 to 1 Jan 2027 the NVIDIA, Adobe and Intel boards refused
us 29 times, Kraken's moved (404) 29 times, and the AI never read 8 of the 40 best listings on 27 days. Every run was
green and nothing said so. A check on "is the source empty" would have missed all of it: "company boards" as a
whole always returned something. So these replay that month.

Run:  python tests/test_health.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import health

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

def row(day, mlh=5, boards=None, ai=(40, 40), failed=None):
    return {"date": f"2026-12-{day:02d}", "scanned": 900, "sources": {"devpost": 9, "mlh": mlh},
            "boards": {"total": 87, "failed": boards or {}}, "ai": {"wanted": ai[0], "scored": ai[1], "failed": failed or {}}}

bad = {"NVIDIA": "429", "Adobe": "429", "Kraken": "404"}
told, sent = {}, []
def morning(rows):
    global told
    text, told = health.warning(rows, told)
    sent.append(text)
    return text

# December, as it happened
days = [row(d, boards=bad, ai=(40, 32), failed={"groq": "429", "cerebras": "402"}) for d in range(3, 9)]
check("1. one or two bad mornings say nothing", not morning(days[:1]) and not morning(days[:2]))
text = morning(days[:3])
check("2. on the third, the boards are named with their reasons", all(s in text for s in ("NVIDIA (429)", "Adobe (429)", "Kraken (404)")), text)
check("2b. ...and so is the AI that kept skipping a batch", "32 of 40" in text and "groq 429" in text and "cerebras 402" in text, text)
check("3. told once: silent while it goes on", not morning(days[:4]) and not morning(days))

# One good morning is not a recovery (Microsoft's board fails at random); three are
def then(*rows):
    out = ""
    for r in rows:
        days.append(r); out += morning(days)
    return out
nv = {"NVIDIA": "429"}
check("4. one good morning, then bad again: still the same trouble, not a new message",
      not then(row(9), *[row(d, boards=nv) for d in (10, 11, 12)]))
text = then(*[row(d) for d in (13, 14, 15)], *[row(d, boards=nv) for d in (16, 17, 18)])
check("4b. three clean mornings, then broken for three: told again, about that one only",
      text.count("🩺") == 1 and "NVIDIA" in text and "Adobe" not in text and "AI" not in text, text)

# A source that goes quiet, or fails (None)
check("5. a source with nothing for three mornings is named", "mlh" in health.warning([row(1, mlh=0), row(2, mlh=None), row(3, mlh=0)], {})[0])
check("5b. ...a source that is new to the hunt is not", not health.warning([{**row(1), "sources": {"devpost": 9}}, row(2, mlh=0), row(3, mlh=0)], {})[0])

# The AI
check("6. less than half read: told the same morning", "12 of 40" in health.warning([row(1, ai=(40, 12), failed={"groq": "429"})], {})[0])
check("6b. one listing skipped now and then is normal", not health.warning([row(d, ai=(40, 38)) for d in (1, 2, 3)], {})[0])
check("6c. a morning with nothing new to read says nothing", not health.warning([row(d, ai=(0, 0)) for d in (1, 2, 3)], {})[0])

# What is kept
config.HEALTH_FILE = Path(tempfile.mkdtemp()) / "health.json"
said = []
def record(r, ok=True):
    health.record(r, send=lambda t: (said.append(t), ok)[1])
    return json.loads(config.HEALTH_FILE.read_text(encoding="utf-8"))
for d in range(1, 4):
    data = record(row(d, mlh=0), ok=False)
check("7. a warning that could not be sent is tried again", len(said) == 1 and not data["told"] and record(row(4, mlh=0))["told"] and len(said) == 2, str(said))
data = record({**row(4, mlh=0), "scanned": 1})
check("7b. a second run on one day replaces that day", [r["date"][-2:] for r in data["runs"]] == ["01", "02", "03", "04"] and data["runs"][-1]["scanned"] == 1)
check("7c. one line a day, so a commit adds one line", len(config.HEALTH_FILE.read_text(encoding="utf-8").splitlines()) <= len(data["runs"]) + 4)
for n in range(health.KEEP + 5):
    data = record({**row(1), "date": f"2027-{1 + n // 28:02d}-{1 + n % 28:02d}"})
check("7d. it keeps a bounded number of days", len(data["runs"]) == health.KEEP)

# The whole path, as the cloud runs it: main.run() → one row. (1 Jan 2027: main.py never imported os, so the
# first version crashed after the digest had gone out, and every test above passed.)
import main
from datetime import date, timedelta
from models import Opportunity

tmp = Path(tempfile.mkdtemp())
for n in ("HISTORY_FILE", "SEEN_FILE", "FEED_FILE", "SEARCH_FILE", "HEALTH_FILE", "RUNS_LOG"):
    setattr(config, n, tmp / n.lower())
config.USE_LLM_SCORING = False
item = Opportunity(title="AI Hackathon", url="https://x.example", source="devpost", description="hackathon | online",
                   deadline=date.today() + timedelta(days=5), tags=["hackathon"])
def dead(): raise RuntimeError("down")
main.get_sources = lambda names=None: {"devpost": lambda: [item], "mlh": lambda: [], "clist": dead}
main.verifier.filter_dead = lambda items: items
main._notify = main.daily_brief.render = lambda *a, **k: None
from filters import target
target.sync_with_bot = lambda *a, **k: ""
from filters import fresh, outcomes
outcomes.learned = lambda *a, **k: {"signals": 0, "likes": [], "avoids": []}      # never the live bot from a test
outcomes.publish = lambda *a, **k: (_ for _ in ()).throw(AssertionError("a test reached the live bot"))
fresh.load_checked, fresh.save_checked = dict, lambda *a, **k: None
os.environ.pop("GITHUB_ACTIONS", None)
main.run()
check("8. a hunt on the laptop records nothing", not config.HEALTH_FILE.exists())
os.environ["GITHUB_ACTIONS"] = "true"
config.SEEN_FILE.unlink(missing_ok=True)
main.run(test=True); main.run(fresh=True, source_names=["devpost"])
check("8b. nor does a dry run or the hourly watcher", not config.HEALTH_FILE.exists())
main.run()
got = json.loads(config.HEALTH_FILE.read_text(encoding="utf-8"))["runs"]
check("9. the cloud's morning hunt records what each source gave, and which one failed",
      len(got) == 1 and got[0]["sources"] == {"devpost": 1, "mlh": 0, "clist": None} and got[0]["kept"] == 1 and got[0]["scanned"] == 1, str(got))

ok = sum(c for _, c, _ in R)
for name, c, d in R:
    print(("  PASS  " if c else "  FAIL  ") + name + ("" if c else f"   -> {d}"))
print(f"\n{ok}/{len(R)} passed")
sys.exit(0 if ok == len(R) else 1)
