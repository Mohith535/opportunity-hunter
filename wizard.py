"""
SETUP WIZARD: ten questions, and the hunt is aimed at you instead of at the person who wrote it.

    python wizard.py

It writes profile.local.json (who you are, for the scoring model) and hunt_target.json (what you want now, for the
ranking). Both are gitignored. Enter skips a question. A file that already exists is kept unless you type yes, and
then the old one is saved beside it first.

It asks for no keys: those go in .env (see .env.example).
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

from filters.focus import KINDS

HERE = Path(__file__).resolve().parent


def names(text: str) -> list[str]:
    return [x for x in (p.strip() for p in text.split(",")) if x]


def weights(text: str) -> dict:
    """First named, most wanted: 10, 9.5, 9 ... never below 5."""
    return {x.lower(): max(5, 10 - i / 2) for i, x in enumerate(names(text))}


def kinds(text: str) -> list[str]:
    one = lambda x: x.lower() if x.lower() in KINDS else x.lower().rstrip("s")      # "internships" is fine
    out, bad = [one(x) for x in names(text)], [x for x in names(text) if one(x) not in KINDS]
    if bad:
        raise ValueError(f"I don't know {', '.join(bad)}. Choose from: {', '.join(KINDS)}")
    return out


def rupees(text: str) -> int:
    """15000, 15,000, ₹15k and Rs 15000 are the same answer."""
    m = re.fullmatch(r"(?:₹|rs\.?|inr)?\s*([\d,]+)\s*(k)?", text.strip().lower())
    if not m or not m.group(1).strip(","):
        raise ValueError("Type a number, like 15000")
    return int(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1)


def day(text: str) -> str:
    try:
        d = date.fromisoformat(text.strip())
    except ValueError:
        raise ValueError("Type it as year-month-day, like 2027-06-30") from None
    if d <= date.today():
        raise ValueError("That day has passed")
    return d.isoformat()


def yes(text: str) -> bool:
    return text.strip().lower() in ("y", "yes")


QUESTIONS = [
    ("name", "Your name", str.strip),
    ("identity", "Who are you, in one line? (2nd-year B.Tech CSE student in Pune)", str.strip),
    ("goal", "What do you want in the long run? (a research career in robotics)", str.strip),
    ("interests", "Topics you want, best first, with commas (robotics, python, computer vision)", weights),
    ("companies", "Companies you'd love to work at, with commas", weights),
    ("focus", f"What are you hunting now? Any of: {', '.join(KINDS)}", kinds),
    ("locations", "Cities you could work in, with commas. 'remote' counts", lambda t: [x.lower() for x in names(t)]),
    ("pay", "Lowest pay you'd take, in rupees a month", rupees),
    ("by", "When do you need it by? (2027-06-30)", day),
    ("relocate", "Would you move to another city or country for it? (y/n)", yes),
]


def ask(read=input, say=print) -> dict:
    out = {}
    for i, (key, question, parse) in enumerate(QUESTIONS, 1):
        while True:
            text = read(f"\n{i}/{len(QUESTIONS)}  {question}\n> ").strip()
            if not text:
                break
            try:
                out[key] = parse(text)
                break
            except ValueError as e:
                say(f"   {e}. Or press Enter to skip.")
    return out


def files(a: dict) -> dict[str, dict]:
    """{file name: what goes in it}. Only what was answered; a skipped question leaves no made-up value."""
    profile = {"only_mine": True, "name": a.get("name", ""), "identity": a.get("identity", ""), "long_term_goal": a.get("goal", ""),
               "interests": a.get("interests", {}), "companies": a.get("companies", {}),
               "opportunity_types": {k: 10 for k in a.get("focus", [])}, "geo": {c: 5 for c in a.get("locations", [])}}
    target = {"active": True, "goal": a.get("goal", ""), "focus": a.get("focus", []), "locations": a.get("locations", []),
              "open_to_relocate": a.get("relocate", False), "require_pay": False}
    if a.get("pay"):
        target["min_pay_per_month"] = a["pay"]
    if a.get("by"):
        target["by"] = a["by"]
    return {"profile.local.json": {k: v for k, v in profile.items() if v}, "hunt_target.json": {k: v for k, v in target.items() if v not in ("", [])}}


def save(made: dict[str, dict], folder: Path = HERE, read=input, say=print) -> list[str]:
    done = []
    for name, data in made.items():
        f = folder / name
        if f.exists():
            if not yes(read(f"\n{name} already exists. Replace it? The old one is kept as a backup. (y/n)\n> ")):
                say(f"   Kept your {name}.")
                continue
            shutil.copy2(f, f.with_name(f"{f.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}.json"))
        f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        done.append(name)
    return done


def main() -> int:
    print("Ten questions. Press Enter to skip any of them.")
    try:
        done = save(files(ask()))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Nothing more was written.")
        return 1
    if done:
        print(f"\nSaved {' and '.join(done)}. Next:\n  1. copy .env.example to .env and add a free model key, if you have one"
              "\n  2. python main.py --test\n\nThe first filter and the scoring prompt are written for AI and software students. In another field, "
              "edit INTERESTS in config.py\nand the prompt in filters/llm_scorer.py too.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stdin):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
