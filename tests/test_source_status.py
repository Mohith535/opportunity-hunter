"""Tests for how a run reports each source (util.fetch_status / util.report_degraded).

Why these exist: a source that returned nothing used to be logged as "[OK] reddit: 0 items", the same
way as a healthy one, and every run stayed green. Reddit returned 0 items on every full run from at
least 25 Dec 2026 and nothing said so. A dead feed and a quiet day look identical in the item count,
so the log has to name the sources that came back empty or failed.

Run:  python tests/test_source_status.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import util

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

lines = []
util.log = lambda message, level="INFO": lines.append((level, message))  # capture, don't touch logs/

def boom():
    raise RuntimeError("403 Forbidden")

# 1 - a healthy source is OK and keeps its items
items, status = util.fetch_status("arxiv", lambda: ["a", "b"])
check("1. a source with items is ok", status == "ok" and items == ["a", "b"], f"{status} {items}")
check("1b. ...and is logged as OK", lines[-1] == ("INFO", "[OK] arxiv: 2 items"), str(lines[-1]))

# 2 - an empty source is NOT logged as OK
items, status = util.fetch_status("reddit", lambda: [])
check("2. a source that returns nothing is 'empty', not ok", status == "empty" and items == [], status)
check("2b. ...and is logged as a warning, never as [OK]",
      lines[-1][0] == "WARN" and "[OK]" not in lines[-1][1] and "reddit" in lines[-1][1], str(lines[-1]))

# 3 - a source returning None is empty too (it used to raise inside len())
items, status = util.fetch_status("odd", lambda: None)
check("3. a source returning None is 'empty' and gives []", status == "empty" and items == [], status)

# 4 - a failing source never raises out of the runner
items, status = util.fetch_status("mlh", boom)
check("4. a source that raises is 'error', and the run carries on", status == "error" and items == [], status)
check("4b. ...with the error in the log", lines[-1][0] == "ERROR" and "403" in lines[-1][1], str(lines[-1]))

# 5 - safe_fetch keeps its old contract for any other caller
check("5. safe_fetch still returns the items", util.safe_fetch("x", lambda: [1]) == [1])
check("5b. safe_fetch still returns [] on failure", util.safe_fetch("x", boom) == [])

# 6 - nothing degraded: no report, no step summary written
fd, summary = tempfile.mkstemp(suffix=".md"); os.close(fd)
os.environ["GITHUB_STEP_SUMMARY"] = summary
check("6. a clean run reports nothing", util.report_degraded({}, 15) == "")
check("6b. ...and writes nothing to the Actions summary", open(summary, encoding="utf-8").read() == "")

# 7 - a degraded run names every bad source, in the log and on the Actions run page
line = util.report_degraded({"reddit": "empty", "mlh": "error", "clist": "empty"}, 15)
check("7. the log line names the failed and the empty sources",
      line == "[DEGRADED] 3/15 sources: failed: mlh; empty: clist, reddit", line)
page = open(summary, encoding="utf-8").read()
check("7b. the Actions summary lists each one",
      all(f"| {n} | {s} |" in page for n, s in (("mlh", "error"), ("clist", "empty"), ("reddit", "empty")))
      and "3 of 15 sources" in page, page)

# 8 - no Actions environment: still logs, never crashes
del os.environ["GITHUB_STEP_SUMMARY"]
check("8. outside Actions it still reports", util.report_degraded({"reddit": "empty"}, 15).startswith("[DEGRADED] 1/15"))
os.remove(summary)

print("=" * 70)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 70)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
