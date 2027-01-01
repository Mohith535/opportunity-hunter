"""
The hunt's own health: one row per morning in data/health.json, and one Telegram message when something
has stopped working (1 Jan 2027).

Every run from 3 Dec 2026 to 1 Jan 2027 was green. In that month the NVIDIA, Adobe and Intel boards refused us on
29 of 30 mornings, and on 27 the AI never read 8 of the 40 best listings. Both were only in the logs.

Only the cloud's full morning hunt records here. The file is public, like the run logs it comes from: counts,
source and company names, provider names and HTTP codes. Nothing about the target, the profile or his taps.
"""

from __future__ import annotations

import json

import config

KEEP = 90          # days
IN_A_ROW = 3       # one empty morning is normal; MLH had one, and ReadTimeouts come and go


def _failing(r: dict) -> dict:
    """What failed in one run, {id: how to say it}. The AI counts once it misses a tenth of what it was given."""
    out = {f"board:{k}": f"{k} ({v})" for k, v in r["boards"]["failed"].items()}
    out.update({f"source:{k}": k for k, n in r["sources"].items() if not n})
    ai = r["ai"]
    if ai["scored"] < 0.9 * ai["wanted"]:
        why = ", ".join(f"{k} {v}" for k, v in ai["failed"].items())
        out["ai"] = f"{ai['scored']} of {ai['wanted']} new listings" + (f" ({why})" if why else "")
    return out


def troubles(runs: list) -> dict:
    """Failing now and for IN_A_ROW mornings. An AI that read under half is reported the same morning."""
    now, last = _failing(runs[-1]), [_failing(r) for r in runs[-IN_A_ROW:]]
    ai = runs[-1]["ai"]
    return {k: v for k, v in now.items()
            if (len(last) == IN_A_ROW and all(k in r for r in last)) or (k == "ai" and ai["scored"] < 0.5 * ai["wanted"])}


def warning(runs: list, told: dict) -> tuple[str, dict]:
    """(message or "", what he has been told). Each trouble is told once, and forgotten after IN_A_ROW clean
    mornings: Microsoft's board fails at random, and would have sent the same message three times in December."""
    bad, recent = troubles(runs), [_failing(r) for r in runs[-IN_A_ROW:]]
    new = {k: v for k, v in bad.items() if k not in told}
    told = {k: v for k, v in told.items() if any(k in r for r in recent)} | {k: runs[-1]["date"] for k in new}
    if not new:
        return "", told
    pick = lambda kind: ", ".join(v for k, v in new.items() if k.startswith(kind))   # noqa: E731
    lines = ["🩺 <b>Part of the hunt has stopped working</b>"]
    if pick("board:"):
        lines.append(f"• These companies' job pages failed {IN_A_ROW} mornings in a row, so their jobs are missing: {pick('board:')}.")
    if pick("source:"):
        lines.append(f"• Nothing came from {pick('source:')} {IN_A_ROW} mornings in a row. It may be quiet, or the site has changed.")
    if "ai" in new:
        lines.append(f"• The AI read only {new['ai']}. The rest were ranked by keywords alone.")
    lines.append("Everything else ran. I say this once for each problem.")
    return "\n".join(lines), told


def record(row: dict, send) -> None:
    """Save this morning's row and send the warning if there is a new one. A message that could not be sent
    is not counted as told, so the next morning tries again."""
    try:
        data = json.loads(config.HEALTH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    runs = ([r for r in data.get("runs", []) if r["date"] != row["date"]] + [row])[-KEEP:]
    before = data.get("told", {})
    text, told = warning(runs, before)
    if text and not send(text):
        told = {k: v for k, v in told.items() if k in before}
    lines = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in runs)
    config.HEALTH_FILE.write_text(f'{{"told":{json.dumps(told, ensure_ascii=False)},"runs":[\n{lines}\n]}}\n', encoding="utf-8")
