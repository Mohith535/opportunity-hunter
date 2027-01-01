"""
Scorer — rule-based 1-10 relevance/urgency score (CLAUDE.md §6.2).

Phase 2 will add `ai_score_item()` (LLM scoring). The stub is here now so the
upgrade is "fill in the function", not "refactor everything". The *decision* of
what to do with a score lives in policy.py, not here.
"""

import re
from datetime import date

import config
from filters import focus, target

_INTEREST_RE = [re.compile(r"\b" + re.escape(k.lower()) + r"\b") for k in config.INTERESTS]
_COMPANY_RE = [re.compile(r"\b" + re.escape(k.lower()) + r"\b") for k in config.KNOWN_COMPANIES]
_REMOTE_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in ("remote", "online")]
_STUDENT_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in ("student", "intern", "internship")]
_MONEY_WORDS = [re.compile(r"\b" + re.escape(k) + r"\b") for k in ("prize", "stipend", "scholarship", "funded", "grant")]
_MONEY_SYMBOLS = ("$", "₹", "€", "£")

# config.INTERESTS mixes three different things: a DOMAIN ("machine learning"), an OPPORTUNITY
# TYPE ("internship", "hackathon") and a BRAND ("google"). That was fine while we only fetched
# ~8 items per source, but once intake widened it became the whole problem: "IT Sales
# Internship" earned the same +3 as "LLM Research Internship", because both contain the word
# "internship". Every non-technical role scored 5 and flooded the intake budget.
#
# So domain fit is scored SEPARATELY here. This does not touch config.INTERESTS, which the
# relevance gate and the LLM profile still use as-is.
_DOMAIN_RE = re.compile(
    r"\b(a\.?i\.?|ml\b|artificial intelligence|machine learning|deep learning|neural|computer vision|"
    # data scien\w* etc.: a bare prefix before the closing \b never matched "Data Scientist" (4 Nov)
    r"nlp|natural language|llm|large language|generative|data scien\w*|data analy\w*|python|java|c\+\+|"
    r"software|developer|engineer(?:ing)?|programming|backend|back-end|frontend|front-end|apis?|"
    r"full[- ]stack|web dev\w*|app dev\w*|android|ios\b|cloud|devops|cyber ?security|blockchain|"
    r"robotics|iot\b|embedded|algorithm|open source|kaggle|competitive programming|"
    r"react|node|django|flask|sql|quantum|ctf|bug bounty|red team)\b",
    re.I)
# NOTE: "engineering" and "technical" are deliberately NOT domain terms. Unstop puts the
# eligibility blob ("courses: btech, engineering") into every description, so matching them
# marked a Digital Marketing internship as in-domain and it scored 10. Domain fit is now
# judged on the TITLE, where the role actually lives.

# Roles that are real jobs but not HIS field. Penalised only when nothing technical appears
# anywhere in the item, so "AI for Sales Hackathon" and "Marketing Analytics with Python"
# are untouched.
# Every alternative spells out its own endings. An earlier version used bare prefixes
# ("video edit", "content writ") inside a group closed by \b, which can never match
# "Video Editor" or "Content Writing" — so a Video Editor internship scored 10.
_OFF_DOMAIN_RE = re.compile(
    r"\b(sales|marketing|business development|bd executive|telesales|telemarketing|"
    r"tele ?call(?:er|ing)?|human resources|hr\b|recruit(?:er|ment|ing)?|talent acquisition|"
    r"content writ(?:er|ing)?|copywrit(?:er|ing)?|social media|graphic design(?:er|ing)?|"
    r"video edit(?:or|ing)?|photograph(?:er|y)?|account(?:s|ing|ant)|finance executive|"
    r"customer (?:support|service|success)|insurance|real estate|hospitality|"
    r"fashion|interior design(?:er)?|"
    # Found 2026-09-27 at 10/10 in `resume.apply --list`: "SEO Internship", "Caller Internship",
    # "Public Relations Internship". None is a CSE role; none was on this list.
    r"seo|search engine optimi[sz]ation|caller|public relations|data entry|"
    # 4 Nov: six of the 45 packs sent 20 Oct – 3 Nov (3 a day) went to these, each at 10/10.
    r"partner(?:ship)?s?(?: management)?|account (?:management|manager|executive)|outreach|"
    r"founder['’]?s office|growth management|brand (?:design(?:er|ing)?|manager|management|strategy))\b",
    re.I)

# Titles where a technical word is the INDUSTRY, not the job. "Software Sales Internship" has
# "software" in it, which was enough to grant immunity from the off-domain penalty and let a
# sales role score 10/10 under a paid-internship target. These phrases always penalise.
_OFF_DOMAIN_STRONG = re.compile(
    r"\b((?:software|tech(?:nical)?|it|saas|product|digital|b2b|enterprise|inside)\s+"
    r"(?:sales|marketing|recruit\w*)"
    r"|sales\s+(?:engineer|development\s+represent\w*|executive|associate|intern\w*)"
    r"|(?:pre)?sales\s+consultant)\b", re.I)

# Big enough to sink a non-technical role that has banked every generic bonus (deadline,
# remote, student, stipend). At 4 a Video Editor internship still outranked a real hackathon.
OFF_DOMAIN_PENALTY = 6

# A JOB whose title names no technical role scores 3 at most (1 Jan 2027). The off-domain list above can only name
# what it has met: "Human Resource", "Lead Generation", "Medical Representative" and "Campus Relations" Internship
# all reached 9-10 on remote + deadline + stipend alone, and took 222 of the 374 Unstop jobs the model read after
# 6 Dec. So for jobs the question is turned round: does the title name work a CSE student would do? _TECH_ROLE_RE is
# for titles that do so without a _DOMAIN_RE word; his own role list (hunt_target.json) counts too.
NO_ROLE_CAP = 3
_TECH_ROLE_RE = re.compile(
    r"\b(tech|technology|technical|scien(?:ce|ces|tist|tists)|research(?:er)?|intelligence|automation|informatics|"
    r"bioinformatics|data|analytics|security|sde|swe|sdet|qa|test(?:er|ing)|ui|ux|hci|web|website|mobile|"
    r"cto['’]?s?|hpc|gpu|firmware|hardware|vlsi|fpga|semiconductor|network engineer|systems?|"
    r"infrastructure|platform|product (?:manage(?:r|ment)|develop(?:er|ment)|analyst|design(?:er)?|intern(?:ship)?)|"
    r"quant(?:itative)?|hiring (?:drive|challenge)|fellow(?:ship)?|artif\w+ int\w+|"      # "Artifical Inteligence Internship" is real
    r"cyber|threat|infosec|penetration)\b", re.I)

# Kinds that count as a genuine opportunity for a CSE/AI student. Ranking BETWEEN them is
# FOCUS's job, not this list's — all this does is stop a kind being punished for its naming.
OPPORTUNITY_KINDS = {"hackathon", "fellowship", "grant", "ambassador",
                     "scholarship", "startup", "contest", "internship", "research"}


def _any(patterns, text: str) -> bool:
    return any(p.search(text) for p in patterns)


def score_item(item, today: date | None = None) -> int:
    """Return an additive score capped at 10. Higher = more important. `today` is for judging a past listing
    as of the day it was found (filters/answer_key.py): its deadline has passed by now."""
    score = 0
    title = item.title.lower()
    desc = item.description.lower()
    text = item.text

    if _any(_INTEREST_RE, title):
        score += 3
    if _any(_INTEREST_RE, desc):
        score += 2

    # Deadline urgency (only sources that actually carry a deadline benefit).
    if item.deadline:
        days_left = (item.deadline - (today or date.today())).days
        if 0 <= days_left <= 7:
            score += 3
        elif days_left <= 30:
            score += 1

    if _any(_REMOTE_RE, text):
        score += 2
    if _any(_STUDENT_RE, text):
        score += 1
    if _any(_COMPANY_RE, text):
        score += 2
    if _any(_MONEY_WORDS, text) or any(sym in text for sym in _MONEY_SYMBOLS):
        score += 1

    # Level the naming asymmetry. "Internship" is itself one of config.INTERESTS, and an
    # internship is nearly always literally called "<Something> Internship" — so it banks +3
    # for the title and +2 for the description before anything relevant has been judged. A
    # hackathon is called "YODHA 2.0" or "NASA Space Apps Challenge" and earns none of it.
    # Measured on live Unstop data that gap alone put a Video Editor internship above the NASA
    # Space Apps Challenge, which is exactly the drift Mohith noticed. The kind comes from the
    # source's own tag, so this credits what the thing IS rather than what it is called.
    if not _any(_INTEREST_RE, title) and focus.kind_of(item) in OPPORTUNITY_KINDS:
        score += 3

    # Domain fit — the difference between an opportunity and an opportunity FOR HIM.
    # Both judgements are made on the TITLE: it is where the role is named, and it is the one
    # field no source pads with boilerplate.
    # A "software sales" title is a sales job whose industry happens to be software, so the
    # strong pattern overrides the domain word rather than being excused by it.
    forced_off = bool(_OFF_DOMAIN_STRONG.search(title))
    title_domain = bool(_DOMAIN_RE.search(title)) and not forced_off
    if title_domain:
        score += 3
    elif not forced_off and _DOMAIN_RE.search(desc):
        score += 1   # domain only in the body: weaker evidence, smaller credit
    if forced_off or (_OFF_DOMAIN_RE.search(title) and not title_domain):
        score -= OFF_DOMAIN_PENALTY

    # "programs" is a hand-picked list (GSoC, STEP, MLH...): chosen already, whatever the title says.
    if item.source != "programs" and focus.kind_of(item) in target.EMPLOYMENT_KINDS and not title_domain and not _TECH_ROLE_RE.search(title) \
            and (target.role_of(item) or ("avoid",))[0] == "avoid":
        score = min(score, NO_ROLE_CAP)

    return max(0, min(score, 10))


# ─── PHASE 2 — LLM scoring ───────────────────────────────────────────
def ai_score_item(item) -> int:
    """Intelligently (re)score a single item via Gemini, in place.

    Returns the new ai_score, or -1 if LLM scoring was unavailable (no key,
    quota, SDK missing) — in which case policy.effective_score() keeps using the
    rule-based score. For batch scoring (the efficient path the pipeline uses)
    call filters.llm_scorer.score_items() directly.
    """
    from filters import llm_scorer
    from user_profile import load_profile

    llm_scorer.score_items([item], load_profile())
    return item.ai_score


if __name__ == "__main__":
    from datetime import timedelta

    from models import Opportunity

    samples = [
        Opportunity("Google Summer of Code 2026", "u", "devpost",
                    "Open source internship, remote, stipend provided for students.",
                    deadline=date.today() + timedelta(days=5)),
        Opportunity("Deep Learning paper on transformers", "u", "arxiv",
                    "A study of attention in machine learning."),
        Opportunity("Random local news", "u", "news", "nothing relevant here"),
    ]
    for s in samples:
        print(f"score={score_item(s):>2}  | {s.title}")
