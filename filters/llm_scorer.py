"""
LLM scorer (Phase 2) — the intelligence upgrade.

Replaces "does the text contain a keyword?" with "would Mohith REGRET missing
this?". For each opportunity the model returns a 6-dimension score, a one-line
reason, and a tiny action plan. We recompute the final 0-10 score from the
dimensions here (so the weighting stays under our control, not the model's).

PROVIDER-AGNOSTIC: talks the OpenAI-compatible chat format over plain HTTP, so it
works with any provider in config.LLM_PROVIDERS. It walks the chain (Groq ->
Cerebras -> OpenRouter -> ...) and falls through to the next on any quota/error.
No vendor SDK — just `requests` (already a dependency). Gemini is intentionally
absent: that quota is reserved for Nova's Kaggle x Google capstone.

Design rules (consistent with the rest of the project):
  * QUOTA-FRUGAL — items are scored in batches (one call per LLM_BATCH_SIZE),
    capped at LLM_MAX_ITEMS per run.
  * NEVER CRASHES — no key, quota exhausted, bad JSON, network error: we log it,
    fall to the next provider, and if all fail leave ai_score = -1 so
    policy.effective_score() falls back to the rule score. The run always finishes.
  * MUTATES IN PLACE — sets ai_score / ai_summary / action_plan / dimensions on
    each Opportunity. Returns the count it successfully scored.
"""

from __future__ import annotations

import json
import re
import time

import requests

import config
from util import log

# The 0-10 scale is shared with the rule scorer, so policy thresholds
# (CRITICAL=9, HIGH=7, MEDIUM=5) keep working unchanged.

_INSTRUCTION = """You are the opportunity-evaluation brain for {name}.

Your single job: for each opportunity, decide how much {name} would REGRET missing it.
Regret is NOT "is this relevant?" — it is career_leverage x urgency x irreversibility.
A prestigious, hard-to-reverse opportunity closing soon outranks a generic one he can
do anytime. Things he can always redo later (webinars, evergreen tutorials) score low
even if on-topic.

Here is who {name} actually is — score against THIS person, not a generic student:
{profile}

STEP 0 — ELIGIBILITY GATE (do this FIRST, before scoring). Check the text against who he
actually is (student status, degree, country, experience level). Mark:
  "yes"     — nothing in the text excludes him
  "no"      — the text clearly excludes him (requires a PhD / 5+ years professional experience /
              citizenship or residence in a country that is not his / women-only or another
              demographic he doesn't match / high-schoolers only / a degree field that isn't his)
  "unclear" — eligibility criteria exist but the text doesn't settle them (verify before applying)
An opportunity he CANNOT apply to has near-zero regret no matter how prestigious — if "no",
score career/deadline 0-2 and set regret false.

Score each opportunity on six dimensions, each 0-10:
  career   — does it move him toward his long-term goal / purpose?
  interest — match to his real interests (AI agents, LLMs, GenAI, building), not just any CS
  prestige — resume/credential signal (his high-value companies, top labs, international)
  deadline — urgency & irreversibility of missing it (no deadline / evergreen = low)
  skill    — portfolio / real-skill growth (he values this far above cash or swag)
  time     — effort-vs-payoff (a month-long low-value commitment should score LOW here)

Be a harsh, honest judge. MOST items are 4-6. Reserve 9-10 for genuinely elite,
high-leverage, hard-to-reverse opportunities he'd truly regret missing.

Return ONLY a JSON object of the form {{"results": [ ... ]}} with one element per
input opportunity, no prose. Each element:
{{"i": <input index int>,
  "eligible": "yes" | "no" | "unclear",
  "elig_note": "<<=60 chars, the criterion that decides it, empty if eligible>",
  "dim": {{"career":int,"interest":int,"prestige":int,"deadline":int,"skill":int,"time":int}},
  "reason": "<<=90 chars, why it matters for {name} SPECIFICALLY>",
  "plan": ["<step with rough time, tiny first step first>", "...", "..."],
  "regret": <true if he'd genuinely regret missing it, else false>}}

Opportunities to score (JSON):
{items}
"""


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


_ROLE_START = re.compile(r"about (?:the|this) (?:role|job|position|internship|opportunity)|the role\b|what you(?:['’]ll| will) (?:do|be doing)|"
                         r"(?:key |your )?responsibilities|job description|in this role|as an? [\w /&-]{0,40}intern\b", re.I)


def role_text(posting: str, n: int = 800) -> str:
    """The part of a full posting that says what the job is. Postings open with the company's story, so the first
    800 characters of Karya's said nothing about the role."""
    text = re.sub(r"[*#_]+|\s+", " ", posting or "").strip()
    m = _ROLE_START.search(text)
    return re.sub(r" {2,}", " ", text[m.start():] if m and len(text) - m.start() > 200 else text)[:n]


def _item_payload(idx: int, it) -> dict:
    """The minimal, safe view of an opportunity we send to the model."""
    return {
        "i": idx,
        "title": it.title[:200],
        "source": it.source,
        "deadline": it.deadline.isoformat() if it.deadline else None,
        "tags": it.tags,
        # 800 not 500: eligibility criteria ("must be enrolled…", "US persons only") tend to
        # sit past the pitch paragraph — the gate needs to see them.
        # A company board's listing is only "Karya | Bengaluru, India | via Greenhouse": his best-fit role in India
        # scored 5/10 on 1 Jan 2027. main._check_full_postings has read the posting; its role part goes along.
        "description": " | ".join(x for x in ((it.description or "")[:800], it.raw.get("role_text", "")) if x),
    }


def _parse_results(text: str) -> list[dict]:
    """Tolerant JSON extraction: handles raw JSON, ```json fences, and either a
    {"results": [...]} object or a bare [...] array."""
    if not text:
        return []
    raw = text.strip()
    # Strip a ```json ... ``` (or ``` ... ```) fence if the model added one.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Last resort: grab the first {...} or [...] block in the text.
        m = re.search(r"(\{.*\}|\[.*\])", raw, re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            return []
    if isinstance(data, dict):
        data = data.get("results") or data.get("items") or []
    return data if isinstance(data, list) else []


def _final_from_dims(dim: dict) -> int:
    """Weighted 0-10 final score, computed HERE from the model's dimensions."""
    total = 0.0
    for key, weight in config.SCORE_WEIGHTS.items():
        try:
            total += float(dim.get(key, 0)) * weight
        except (TypeError, ValueError):
            pass
    return max(0, min(10, round(total)))


def _apply(it, result: dict) -> bool:
    """Write one model result onto an Opportunity. Returns True if it stuck."""
    dim = result.get("dim") or {}
    if not isinstance(dim, dict):
        return False
    it.ai_score = _final_from_dims(dim)
    it.dimensions = {k: dim.get(k) for k in config.SCORE_WEIGHTS}
    reason = (result.get("reason") or "").strip()
    if reason:
        it.ai_summary = reason[:140]
    plan = result.get("plan")
    if isinstance(plan, list):
        it.action_plan = [str(s).strip() for s in plan if str(s).strip()][:5]
    if result.get("regret"):
        it.dimensions["regret"] = True

    # ELIGIBILITY GATE — enforce here, never trust the model to cap its own score.
    # "no" → cap at 2 (policy LOW: log-only, no notification, no TaskFlow dump).
    # "unclear" → keep the score but flag it in the summary so he verifies before applying.
    # Stored in dimensions (a persisted dict) so it survives asdict() into history.json.
    elig = str(result.get("eligible") or "").strip().lower()
    note = (result.get("elig_note") or "").strip()[:60]
    if elig in ("yes", "no", "unclear"):
        it.dimensions["eligible"] = elig
        if note:
            it.dimensions["elig_note"] = note
        if elig == "no":
            it.ai_score = min(it.ai_score, 2)
            it.ai_summary = ("⛔ Not eligible" + (f" — {note}" if note else "")
                             + (f" · {it.ai_summary}" if it.ai_summary else ""))[:140]
        elif elig == "unclear":
            it.ai_summary = (it.ai_summary + " · ⚠ verify eligibility"
                             + (f": {note}" if note else ""))[:140]
    return True


# Short waits before the next provider gets the batch. Worth waiting for: on his 50 answers (1 Jan 2027) Groq's model
# agreed with him 80-84% of the time, the NVIDIA fallback 61-72%, and one wait still lost 1 batch in 7.
RATE_WAITS = 3


def _call(provider: dict, prompt: str, json_mode: bool = True,
          max_tokens: int = 3000, temperature: float = 0.2, info: dict | None = None) -> str:
    """One OpenAI-compatible chat completion. Returns the message content string, and fills
    `info["finish"]` with the provider's finish_reason when `info` is given.
    Raises on HTTP/network error (the caller handles fall-through)."""
    url = f"{provider['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {provider['api_key']}",
        "Content-Type": "application/json",
    }
    body = {
        "model": provider["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if "gpt-oss" in str(provider.get("model", "")):
        body["reasoning_effort"] = "low"        # Groq's documented knob for its gpt-oss models
    body.update(provider.get("extra") or {})     # per-provider knobs, e.g. "don't think" (config.LLM_PROVIDERS)

    def post():
        return requests.post(url, headers=headers, json=body, timeout=config.LLM_TIMEOUT)

    resp = post()
    for tries_left in range(RATE_WAITS, -1, -1):
        if resp.status_code != 429:
            break
        # Wait out a short limit (Groq's tokens-per-minute); a long one (its requests-per-day) sits the provider
        # out for the run. Before 31 Dec a 429 was resent at once, which was refused again: every daily run since
        # at least 5 Dec lost its first batch of 8 — the 8 best items by rule score.
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            break
        kind = _limit_kind(getattr(resp, "text", "")) or "rate limit"
        if wait > config.LLM_RETRY_MAX_WAIT:
            _DEAD.add(provider["name"])
            log(f"[llm] {provider['name']} 429 ({kind}), retry in {wait:g}s — skipped for the rest of this run")
            break
        if not tries_left:
            break
        log(f"[llm] {provider['name']} 429 ({kind}) — waiting {wait:g}s, then again")
        time.sleep(wait)
        resp = post()
    if resp.status_code in (400, 422) and "response_format" in body:
        body.pop("response_format")              # some providers/models reject response_format
        resp = post()
    resp.raise_for_status()
    data = resp.json()
    choice = data["choices"][0]
    if info is not None:
        info["finish"] = choice.get("finish_reason") or ""
    return choice["message"].get("content") or ""


# A reasoning model (Groq's openai/gpt-oss-120b) spends tokens THINKING before it writes, and those
# count against max_tokens. Measured 4 Oct 2026 on the resume's tailoring prompt: at max_tokens=160,
# 158 went to reasoning and the answer was EMPTY (finish_reason "length"); with room it finished in
# 239 tokens. So every free-text call gets thinking room on top of the answer it asks for.
REASONING_HEADROOM = 1200


# A provider that answered 401/402/403/404 has a key or model problem, not a blip. The 21 Oct cloud
# log tried groq (404: its default model was retired), cerebras (402) and openrouter (429) again on
# EVERY call; a dead one is now skipped for the rest of the run.
_DEAD: set[str] = set()
# What the last score_items() did, for health.py: {"wanted", "scored", "failed": {provider: code}}.
LAST: dict = {"wanted": 0, "scored": 0, "failed": {}}


def _limit_kind(text: str) -> str:
    """Which limit a 429 names ("tokens per minute", "requests per day"), from Groq's error message. Only
    that phrase is logged: the message also carries the organisation id, and the cloud log is public."""
    m = re.search(r"on (tokens|requests) per (minute|day)", text or "")
    return f"{m.group(1)} per {m.group(2)}" if m else ""


def _live_providers() -> list:
    return [p for p in config.active_llm_providers() if p["name"] not in _DEAD]


def _note_failure(provider: dict, e: Exception) -> None:
    code = getattr(getattr(e, "response", None), "status_code", None)
    LAST["failed"][provider["name"]] = str(code or type(e).__name__)
    if code in (401, 402, 403, 404) and provider["name"] not in _DEAD:
        _DEAD.add(provider["name"])
        log(f"[llm] {provider['name']} answered {code} — skipped for the rest of this run (key or model problem)")


def complete(prompt: str, max_tokens: int = 600, temperature: float = 0.5) -> str:
    """Run a FREE-TEXT prompt through the provider chain (no JSON mode). Returns the
    text response, or '' if every provider fails. Shared by the draft generator and
    any other free-text feature — same Groq->Cerebras->OpenRouter fall-through.

    An empty answer, or one cut off by the token limit, is a FAILURE, not an answer: the next
    provider is tried. Before 4 Oct an empty reply from Groq was returned as success, so every
    resume pack silently got no tailoring at all — and a cut-off sentence must never reach a resume."""
    if not config.USE_LLM_SCORING:
        return ""
    for provider in _live_providers():
        info: dict = {}
        try:
            out = _call(provider, prompt, json_mode=False, max_tokens=max_tokens + REASONING_HEADROOM,
                        temperature=temperature, info=info).strip()
        except Exception as e:
            log(f"[llm] complete via {provider['name']} failed: {type(e).__name__}: {str(e)[:120]}")
            _note_failure(provider, e)
            continue
        if out and info.get("finish", "stop") in ("stop", "", "eos", "end_turn"):
            return out
        log(f"[llm] complete via {provider['name']} gave "
            f"{'an empty answer' if not out else 'a cut-off answer'} (finish={info.get('finish')}), trying next")
    return ""


def _score_chunk(chunk, profile) -> tuple[list[dict], str]:
    """Score one batch by walking the provider chain. Returns (results, provider_name).
    Empty results means every provider failed for this batch."""
    payload = [_item_payload(i, it) for i, it in enumerate(chunk)]
    prompt = _INSTRUCTION.format(
        name=profile.name,
        profile=profile.to_prompt_block(),
        items=json.dumps(payload, ensure_ascii=False),
    )
    for provider in _live_providers():
        try:
            content = _call(provider, prompt)
            results = _parse_results(content)
            if results:
                return results, provider["name"]
            log(f"[llm] {provider['name']} returned no parseable results, trying next.")
            LAST["failed"][provider["name"]] = "no answer"
        except Exception as e:
            log(f"[llm] {provider['name']} failed: {e}")
            _note_failure(provider, e)
            continue
    return [], ""


def score_items(items, profile) -> int:
    """LLM-score `items` in place. Returns how many were successfully scored."""
    LAST.update(wanted=0, scored=0, failed={})
    if not items or not config.USE_LLM_SCORING:
        return 0
    providers = config.active_llm_providers()
    if not providers:
        log("[llm] no LLM provider key set (GROQ/CEREBRAS/OPENROUTER) — using rule scores.")
        return 0

    # Quota guard: only the most promising items (by cheap rule score) get an LLM
    # call; the rest keep their rule score. Protects the daily free quota.
    targets = sorted(items, key=lambda it: it.score, reverse=True)[:config.LLM_MAX_ITEMS]

    LAST["wanted"] = len(targets)
    scored, used = 0, set()
    for chunk in _chunks(targets, config.LLM_BATCH_SIZE):
        results, provider_name = _score_chunk(chunk, profile)
        if not results:
            continue  # this batch keeps rule scores; the run goes on
        used.add(provider_name)
        by_index = {r.get("i"): r for r in results if isinstance(r, dict)}
        for idx, it in enumerate(chunk):
            r = by_index.get(idx)
            if r and _apply(it, r):
                scored += 1

    LAST["scored"] = scored
    log(f"[llm] scored {scored}/{len(targets)} items via {', '.join(sorted(used)) or 'none'}.")
    return scored


if __name__ == "__main__":
    from datetime import date, timedelta

    from filters.scorer import score_item
    from models import Opportunity
    from user_profile import load_profile

    print("active providers:", [p["name"] for p in config.active_llm_providers()] or "NONE")
    samples = [
        Opportunity("Google Summer of Code 2026", "https://g.co/gsoc", "devpost",
                    "Open-source internship, remote, stipend for students.",
                    deadline=date.today() + timedelta(days=4)),
        Opportunity("Local cooking webinar", "https://x.com/cook", "reddit",
                    "Learn to cook pasta online, anytime."),
    ]
    for s in samples:
        s.score = score_item(s)
    n = score_items(samples, load_profile())
    print(f"\nLLM scored {n} item(s):\n")
    for s in samples:
        print(f"  ai_score={s.ai_score}  {s.title}")
        print(f"    why: {s.ai_summary}")
        print(f"    plan: {s.action_plan}\n")
