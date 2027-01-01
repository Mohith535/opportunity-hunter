"""The setup wizard (wizard.py): what somebody else answers must be what the hunt uses, and nothing of theirs is overwritten.

Run:  python tests/test_wizard.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ.pop("OH_PROFILE_JSON", None)

import config
import user_profile as U
import wizard as W
from filters import target

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

def typed(*lines):
    it = iter(lines)
    return lambda prompt="": next(it)

said = []
a = W.ask(typed("Asha", "3rd-year mechanical student", "", "Robotics, control systems", "ISRO", "internships, rockets", "internships, research", "Pune, remote",
                "lots", "₹15k", "2020-01-01", "2099-06-30", "y"), said.append)
check("1. a wrong answer is asked again, with the reason", len(said) == 3 and "rockets" in said[0] and "number" in said[1] and "passed" in said[2], said)
check("1b. what was typed is what is kept", (a["focus"], a["locations"], a["pay"], a["by"], a["relocate"]) == (["internship", "research"], ["pune", "remote"], 15000, "2099-06-30", True), a)
check("1c. best first", a["interests"] == {"robotics": 10, "control systems": 9.5}, a["interests"])
check("1d. ₹15,000, Rs 15000 and 15k are one number", {W.rupees(x) for x in ("₹15,000", "Rs 15000", "rs. 15000", "15k", "15000")} == {15000})

tmp = Path(tempfile.mkdtemp())
check("2. both files are written", W.save(W.files(a), tmp, typed(), said.append) == ["profile.local.json", "hunt_target.json"])
t = target.load(tmp / "hunt_target.json")
check("2b. the hunt reads the target", t["min_pay_per_month"] == 15000 and t["focus"] == ["internship", "research"] and t["open_to_relocate"] is True, t)

config.BASE_DIR, config.TASKFLOW_DATA_DIR = tmp, tmp
p = U.load_profile()
block = p.to_prompt_block()
check("3. the scorer sees their interests and none of the built-in person's", p.name == "Asha" and "robotics (10.0)" in block and not any(w in block for w in ("Mohith", "ai agents", "google", "japan", "TaskFlow")), block)
(tmp / "profile.local.json").write_text(json.dumps({"interests": {"robotics": 9}}), encoding="utf-8")
check("3b. a hand-written file still adds to the built-in profile, as before", "ai agents" in U.load_profile().interests and U.load_profile().interests["robotics"] == 9)

before = (tmp / "hunt_target.json").read_bytes()
W.save({"hunt_target.json": {"active": True}}, tmp, typed(""), said.append)
check("4. Enter keeps the file that is there", (tmp / "hunt_target.json").read_bytes() == before)
W.save({"hunt_target.json": {"active": True}}, tmp, typed("yes"), said.append)
old = list(tmp.glob("hunt_target.backup-*.json"))
check("4b. yes replaces it and keeps the old one", len(old) == 1 and old[0].read_bytes() == before)

blank = W.files(W.ask(typed(*[""] * len(W.QUESTIONS)), said.append))
check("5. every question skipped: nothing is made up", blank["profile.local.json"] == {"only_mine": True} and blank["hunt_target.json"] == {"active": True, "open_to_relocate": False, "require_pay": False}, blank)
check("5b. ...and a run still has a profile", U._from_json_blob(dict(U.DEFAULT_PROFILE), json.dumps(blank["profile.local.json"]), "x")["interests"] == {})

private = ["profile.local.json", "hunt_target.json", "hunt_target.backup-20270101-000000.json", "data/career_profile.backup-2026-10-21.json"]
r = subprocess.run(["git", "check-ignore", *private], cwd=ROOT, capture_output=True, text=True)
check("6. every private file and its backups are ignored by git", r.stdout.split() == private, r.stdout + r.stderr)

ok = sum(c for _, c, _ in R)
for name, c, d in R:
    print(("  PASS  " if c else "  FAIL  ") + name + ("" if c else f"   -> {d}"))
print(f"\n{ok}/{len(R)} passed")
sys.exit(0 if ok == len(R) else 1)
