"""
Opportunity Hunter — central configuration.

Single source of truth for the developer profile, keyword lists, thresholds,
source toggles, and paths. Secrets come from the environment / .env (never
hardcoded), so this file is safe to commit.
"""

import os
import re
from pathlib import Path

# Load .env if python-dotenv is installed; silently skip if it isn't.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _env_bool(name: str, default: bool) -> bool:
    """Read a boolean from the environment so cloud runs can override defaults
    (e.g. GitHub Actions disables desktop + TaskFlow, keeps phone)."""
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


# Logs anyone can read. The repo is public, so GitHub Actions run logs are public too. Anything
# personal — the target's goal and the reason behind it, the places he would move to, his pay floor,
# his resume — must never be printed while this is on. Defaults on inside GitHub Actions.
PUBLIC_LOGS = _env_bool("OH_PUBLIC_LOGS", os.environ.get("GITHUB_ACTIONS", "").lower() == "true")

# ─── DEVELOPER PROFILE ───────────────────────────────────────────────
DEVELOPER_NAME = "Mohith"
CAREER_STAGE = "student"
DEGREE = "CSE"

# Anything matching an INTEREST keyword is a candidate; anything matching an
# EXCLUDE keyword is rejected. Matching is case-insensitive and word-boundary
# aware (see filters/relevance.py) so "sports" no longer kills "esports".
INTERESTS = [
    "artificial intelligence", "machine learning", "deep learning",
    "computer vision", "nlp", "large language models", "llm", "python",
    "open source", "hackathon", "internship", "research",
    "startup", "entrepreneurship", "fellowship", "scholarship",
    "gsoc", "mlh", "ssoc", "outreachy", "google", "microsoft",
    "anthropic", "nvidia", "aws", "competitive programming",
    "kaggle", "devpost", "devfolio",
]

EXCLUDE_KEYWORDS = [
    "civil engineering", "mechanical", "fashion", "celebrity",
    "politics", "gossip", "cooking", "travel", "automobile",
    "real estate",
]

LOCATION_PREFERENCE = ["remote", "online", "india", "worldwide", "global"]

# Used by the scorer for the "from a known company" bonus.
KNOWN_COMPANIES = [
    "google", "microsoft", "anthropic", "nvidia", "aws", "amazon",
    "openai", "meta", "deepmind", "apple", "ibm",
    # read directly since 21 Oct (sources/ats.py big-company radar)
    "adobe", "intel", "electronic arts", "salesforce",
]


# ─── NOTIFICATION SETTINGS ───────────────────────────────────────────
# Topic is read from the environment so the secret stays out of source control.
# The default is a non-functional placeholder — set your own private topic in .env.
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "opportunity-hunter-set-your-own-topic")
NTFY_URL = f"https://ntfy.sh/{NTFY_TOPIC}"
# Cloud runs set OH_DESKTOP=false (headless) and keep OH_PHONE=true.
DESKTOP_NOTIFICATIONS = _env_bool("OH_DESKTOP", True)
PHONE_NOTIFICATIONS = _env_bool("OH_PHONE", True)

# Telegram (Phase C — two-way, FREE). When both are set, the digest is ALSO sent
# to Telegram with inline buttons ("Plan in TaskFlow" / "Open"). The tap is handled
# by telegram_listener.py running locally (TaskFlow is local-only). Create a bot via
# @BotFather to get the token; get your chat id by messaging the bot then visiting
# https://api.telegram.org/bot<TOKEN>/getUpdates (or it's printed by the listener).
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


def telegram_configured() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


# Application Tracker (Phase C+): how many days "⏰ Remind" pushes an item out.
TRACKER_REMIND_DAYS = int(os.environ.get("OH_REMIND_DAYS", "3"))


# ─── TASKFLOW SETTINGS ───────────────────────────────────────────────
# Phase 2 decision: "propose, never auto" — opportunities are surfaced (phone +
# Nova's Scout), and YOU confirm them into TaskFlow. So auto-dump now defaults
# OFF. Set OH_TASKFLOW=true to bring back the old auto-create behaviour.
TASKFLOW_AUTO_DUMP = _env_bool("OH_TASKFLOW", False)
TASKFLOW_MIN_SCORE = 7      # only dump items scoring this or higher
TASKFLOW_TITLE_LIMIT = 80   # README: no hard limit, 80 is a safe cap

# Where TaskFlow / Nova keep their data — the Hunter READS the profile from here
# (~/.taskflow/user_profile.json) to score against the real Mohith. Overridable
# (Nova uses the same TASKFLOW_DATA_PATH env) so tests can point at a temp dir.
TASKFLOW_DATA_DIR = Path(os.environ.get("TASKFLOW_DATA_PATH", Path.home() / ".taskflow"))


# ─── SCHEDULER ───────────────────────────────────────────────────────
DAILY_RUN_TIME = "08:00"    # 24hr local time
TIMEZONE = "Asia/Kolkata"


# ─── SCORING THRESHOLDS ──────────────────────────────────────────────
CRITICAL_SCORE = 9   # 9-10  -> !c  CRITICAL
HIGH_SCORE = 7       # 7-8   -> !h  HIGH
MEDIUM_SCORE = 5     # 5-6   -> review
NOTIFY_MIN_SCORE = 5 # below this: log only, no notification


# ─── SOURCE TOGGLES ──────────────────────────────────────────────────
# Keys must match the source module names registered in sources/__init__.py.
SOURCES = {
    "research": True,    # ArXiv  (built — vertical slice)
    "github": True,      # added later
    "news": True,        # added later
    "hackathons": True,  # added later
}


# ─── NETWORK ─────────────────────────────────────────────────────────
REQUEST_TIMEOUT = 10  # seconds, applied to every outbound request
USER_AGENT = "OpportunityHunter/1.0 (personal bot)"


# ─── SOURCE CREDENTIALS ──────────────────────────────────────────────
# clist.by competitive-programming contests API (free key, required).
# Register at https://clist.by, then find your key at https://clist.by/api/v4/doc/
CLIST_USERNAME = os.environ.get("CLIST_USERNAME", "")
CLIST_API_KEY = os.environ.get("CLIST_API_KEY", "")

# Kaggle competitions — free token from https://www.kaggle.com/settings/api ("Generate New Token").
KAGGLE_API_TOKEN = os.environ.get("KAGGLE_API_TOKEN", "")

# GitHub API token — optional locally, auto-provided in GitHub Actions.
# Lifts the Search API rate limit (avoids 403s from shared runner IPs).
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

# ─── TASKFLOW CLOUD SYNC (optional) ──────────────────────────────────
# Lets OPHunter add tasks to TaskFlow from the CLOUD (no local PC needed): it
# appends to the private taskflow-sync repo's inbox.json, and TaskFlow's
# `taskflow sync pull` ingests them. Locally, the integration still uses the
# TaskFlow CLI directly; this is the fallback when no local TaskFlow is present.
# Token needs `repo` scope on the sync repo (a PAT; add as a GH Actions secret in
# the cloud). Empty -> the inbox path is simply disabled.
TASKFLOW_SYNC_REPO = os.environ.get("TASKFLOW_SYNC_REPO", "")    # e.g. "Mohith535/taskflow-sync"
TASKFLOW_SYNC_TOKEN = os.environ.get("TASKFLOW_SYNC_TOKEN", "")


# ─── PHASE 2 — LLM INTELLIGENCE (provider-agnostic chain) ────────────
# The scorer speaks the OpenAI-compatible chat format, so we keep a CHAIN of free
# providers and fall through them on quota/error. Gemini is deliberately NOT here:
# it's reserved for Nova's Kaggle x Google capstone (must keep that quota free).
#
# Free, no-card keys:
#   Groq       -> https://console.groq.com      (primary — ~1,000 req/day, fastest)
#   Cerebras   -> https://cloud.cerebras.ai     (backup  — ~1M tokens/day)
#   OpenRouter -> https://openrouter.ai/keys    (backup  — many free models, 1 key)
#
# Master toggle. When True AND at least one provider key is set, the LLM scorer
# runs; otherwise the system falls back to rule-based scoring (never crashes).
USE_LLM_SCORING = _env_bool("OH_LLM", True)

# Source Signal Ledger: nudge scores by how useful each source has actually proven to be
# (filters/ledger.py). Bounded to +/-1 and never silences a source. OH_LEDGER=false to disable.
LEDGER_ENABLED = _env_bool("OH_LEDGER", True)

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
CEREBRAS_API_KEY = os.environ.get("CEREBRAS_API_KEY", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# NVIDIA's build.nvidia.com free API (OpenAI-compatible, no card, ~40 RPM/model, 100+ models incl.
# GLM-5.1, DeepSeek-V4, Nemotron). Get a key at https://build.nvidia.com → activates automatically.
# NOTE: NVIDIA's free catalog ROTATES - a model verified working can return 410 Gone weeks
# later (nemotron-3-nano-30b-a3b did exactly that in 9 days). If NVIDIA starts failing, list
# GET https://integrate.api.nvidia.com/v1/models and pick a live chat model, or set
# OH_NVIDIA_MODEL in .env. Benchmarked 2026-09-10 on a real 12-email batch:
# nemotron-3-nano-omni-30b-a3b-reasoning = 14.6s OK; deepseek-v4-*/gemma-4-31b = timeout.
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "")

# Tried in order; a provider is used only when its key is present. Each entry is
# OpenAI-compatible (POST {base_url}/chat/completions), so ONE code path serves all.
# Defaults are what the CLOUD runs: it has no .env. On 21 Oct Groq had retired llama-3.3-70b-versatile
# (404 on every cloud call for days, while the laptop's .env override worked) and OpenRouter's
# gemma-4-31b-it:free answered 429. Both defaults below were called live that day and answered.
LLM_PROVIDERS = [
    {"name": "groq", "base_url": "https://api.groq.com/openai/v1",
     "api_key": GROQ_API_KEY,
     "model": os.environ.get("OH_GROQ_MODEL", "openai/gpt-oss-120b")},
    # NVIDIA sits right after Groq so it catches Groq's rate-limits with a strong, reliable free model.
    # "extra" goes into the request body. Both fallbacks are reasoning models: measured 31 Dec 2026 on a real
    # batch, each spent all 3,000 tokens thinking and returned nothing (finish "length", 0/8 parsed) — so the
    # chain had one working provider. With thinking off: 8/8 parsed in 13 s on each.
    {"name": "nvidia", "base_url": "https://integrate.api.nvidia.com/v1",
     "api_key": NVIDIA_API_KEY,
     "model": os.environ.get("OH_NVIDIA_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"),
     "extra": {"chat_template_kwargs": {"enable_thinking": False}}},
    {"name": "cerebras", "base_url": "https://api.cerebras.ai/v1",
     "api_key": CEREBRAS_API_KEY,
     "model": os.environ.get("OH_CEREBRAS_MODEL", "gpt-oss-120b")},
    {"name": "openrouter", "base_url": "https://openrouter.ai/api/v1",
     "api_key": OPENROUTER_API_KEY,
     "model": os.environ.get("OH_OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free"),
     "extra": {"reasoning": {"enabled": False}}},   # OpenRouter's own switch; "effort: low" still used all 3,000
]


def active_llm_providers() -> list:
    """The provider chain, in order, limited to those with a key configured."""
    return [p for p in LLM_PROVIDERS if p["api_key"]]


LLM_TIMEOUT = 60       # seconds per LLM call (longer than the 10s web default)
LLM_BATCH_SIZE = 8     # opportunities scored per call (quota-frugal)
LLM_MAX_ITEMS = 40     # hard cap on items scored per run (protects daily quota)
# A 429 whose retry-after is this many seconds or fewer is waited out once (Groq's per-minute token limit,
# 8,000 on the free tier); a longer one (its 100 requests a day, read from its headers 31 Dec) is not.
LLM_RETRY_MAX_WAIT = 65


# ─── INTAKE FUNNEL ───────────────────────────────────────────────────
# We used to fetch shallow because fetching wide looked expensive. It is not: the
# LLM is capped at LLM_MAX_ITEMS and already picks the best of what it is handed
# (llm_scorer sorts by rule score first). So the cost of a wider net is HTTP, not
# quota — and a top-40 chosen out of 300 candidates beats a top-40 chosen out of 40.
#
# INTAKE_BUDGET is where the funnel narrows: after the cheap local rule scoring, only
# this many items pay the expensive costs (dead-link verification, LLM scoring,
# history). Everything below the line is simply NOT marked seen, so it comes back
# tomorrow — a competition ranked 80th today can rank 3rd next week as its deadline
# closes. Nothing is lost; it is deferred.
# 40 = LLM_MAX_ITEMS since 1 Jan 2027 (was 60): the 20 the model never read were shown on keywords alone and marked
# seen, so it never got to read them. Now everything shown has been read, and the rest returns tomorrow.
INTAKE_BUDGET = int(os.environ.get("OH_INTAKE_BUDGET", str(LLM_MAX_ITEMS)))

# Drop listings whose stated rules exclude him (graduation year, "not students", experience...)
# before the intake budget. Needs data/career_profile.json; OH_HIDE_INELIGIBLE=false to see them.
HIDE_INELIGIBLE = _env_bool("OH_HIDE_INELIGIBLE", True)


# ─── FOCUS — "what am I hunting this week?" ──────────────────────────
# Empty = hunt everything (the original behaviour). Otherwise a list of kinds from
# filters.focus.KINDS: hackathon, research, internship, fellowship, grant, startup,
# scholarship, contest, ambassador, learning.
#   FOCUS_MODE "first" — DEFAULT. Two zones: what you asked to hunt, then everything
#                        else BELOW it, ranked on its own merit. Nothing hidden,
#                        nothing silently mixed in.
#   FOCUS_MODE "boost" — one blended list: focus kinds gain, others lose.
#   FOCUS_MODE "only"  — off-topic kinds are dropped, EXCEPT anything already
#                        scoring >= focus.KEEP_ANYWAY, which is shown regardless.
# Override per run with `--focus internship [--focus-mode boost|only]`.
FOCUS = [f for f in re.split(r"[,\s]+", os.environ.get("OH_FOCUS", "")) if f]
FOCUS_MODE = os.environ.get("OH_FOCUS_MODE", "first")

# Share of INTAKE_BUDGET reserved for the focus kinds. "Find me more interns" has to actually
# return more interns — without a reservation the diversity rotation would hand back an even
# spread across every kind. Unused focus budget spills over to everything else.
FOCUS_SHARE = float(os.environ.get("OH_FOCUS_SHARE", "0.70"))

# Dimension weights (sum = 1.0). The model returns per-dimension scores; the final
# 0-10 is recomputed HERE so the weighting stays under our control, not the model's.
SCORE_WEIGHTS = {
    "career": 0.35, "interest": 0.25, "prestige": 0.15,
    "deadline": 0.10, "skill": 0.10, "time": 0.05,
}

# Legacy / reserved — read but unused here, so old .env files never break.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")  # reserved for Nova; not used here


# ─── PATHS ───────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
SEEN_FILE = DATA_DIR / "seen_items.json"
HISTORY_FILE = DATA_DIR / "history.json"
FEED_FILE = DATA_DIR / "feed.json"   # compact, key-bearing feed for the cloud bot
HEALTH_FILE = DATA_DIR / "health.json"   # one row per morning hunt (health.py)
SEARCH_FILE = DATA_DIR / "search.json"   # every opportunity ever seen, for the app's Search tab
RUNS_LOG = LOGS_DIR / "runs.log"
DUMPS_LOG = LOGS_DIR / "dumps.log"

# Auto-create local storage so no source has to worry about it.
DATA_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)
