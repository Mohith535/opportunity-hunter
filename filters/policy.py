"""
Policy layer — turns a score into decisions (level / notify / dump).

Deliberately separate from the scorer so that swapping the rule-based score for
the Phase 2 LLM score is a one-line change here (in `effective_score`), with no
impact on sources, the brief, notifiers, or TaskFlow.
"""

from dataclasses import dataclass

import config


@dataclass
class Decision:
    level: str              # CRITICAL | HIGH | MEDIUM | LOW
    notify: bool            # send desktop/phone notification?
    dump_to_taskflow: bool  # auto-create a TaskFlow task?


def blend(ai: int, rule: int) -> int:
    """Two parts model, one part rules. The model alone threw away his target (cities, pay floor, role lists), which
    only the rule score knows. Marked against his 50 answers on 1 Jan 2027, over five model runs: model alone agreed
    with him 64-83% of the time, this 77-87%, better in all five. With the rule scorer as it was BEFORE his answers
    (the fair check): 66-87%, better in four of the five.
    Rounded down, so a middling job is not lifted to HIGH by keywords. A 0-2 stays: that is the model saying
    "not eligible" or the fee check saying "pay to work", which no keyword may undo."""
    if ai < 0:
        return rule
    return ai if ai <= 2 else (2 * ai + rule) // 3


def effective_score(item) -> int:
    """The score decisions are based on: the model's and the rules' together, or the rules' when no model read it."""
    base = blend(item.ai_score, item.score)
    if not getattr(config, "LEDGER_ENABLED", False):
        return base
    # Phase 3: nudge by how useful this source has actually proven to be. Bounded to +/-1 so a
    # noisy source is de-prioritised, never censored - a 10/10 from reddit still reaches you.
    from filters import ledger
    return max(0, min(10, round(base + ledger.adjustment(getattr(item, "source", "")))))


def classify(score: int) -> str:
    if score >= config.CRITICAL_SCORE:
        return "CRITICAL"
    if score >= config.HIGH_SCORE:
        return "HIGH"
    if score >= config.MEDIUM_SCORE:
        return "MEDIUM"
    return "LOW"


def decide(item) -> Decision:
    score = effective_score(item)
    return Decision(
        level=classify(score),
        notify=score >= config.NOTIFY_MIN_SCORE,
        dump_to_taskflow=config.TASKFLOW_AUTO_DUMP and score >= config.TASKFLOW_MIN_SCORE,
    )


if __name__ == "__main__":
    from models import Opportunity

    for s in (10, 8, 6, 3):
        item = Opportunity("x", "u", "t")
        item.score = s
        d = decide(item)
        print(f"score={s:>2} -> level={d.level:<8} notify={d.notify!s:<5} dump={d.dump_to_taskflow}")
