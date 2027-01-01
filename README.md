# Opportunity Hunter

[![tests](https://github.com/Mohith535/opportunity-hunter/actions/workflows/tests.yml/badge.svg)](https://github.com/Mohith535/opportunity-hunter/actions/workflows/tests.yml)

> **Stop scrolling for opportunities. Make opportunities find you.**

[What it read this morning](https://mohith535.github.io/opportunity-hunter/): how many listings, how many survived, and which sites failed.

Every day, the best hackathons, internships, fellowships, research, and coding contests get posted across a dozen platforms — and the good ones get missed simply because nobody can check them all. **Opportunity Hunter flips that around:** it scans everything for you, filters the noise, scores what's left by relevance and urgency **with an LLM that judges against *your* profile**, and delivers only the signal — then lets you **act on it with one tap** from a chat bot that runs 24/7 in the cloud.

```
   14 SOURCES               FILTER · LLM SCORE · TUNE            DELIVER + ACT
 ┌───────────────┐        ┌───────────────────────────┐      ┌──────────────────────┐
 │ ArXiv         │        │  relevance filter          │  ┌─▶│ 📱 Phone digest        │
 │ GitHub        │        │        ↓                   │  │  │   ntfy · Telegram      │
 │ Hacker News   │        │  LLM score (regret-aware,  │  │  └──────────────────────┘
 │ Devpost       │ ─────▶ │  model-agnostic) + rules   │──┤  ┌──────────────────────┐
 │ Devfolio      │  ~700  │        ↓                   │  ├─▶│ 🤖 Telegram bot         │
 │ HackerEarth   │  items │  dedup · offload-aware tune │  │  │  tap · /ask · /coach   │
 │ clist · MLH   │  /run  │        ↓                   │  │  └──────────────────────┘
 │ Unstop        │        │  policy: notify / propose  │  │  ┌──────────────────────┐
 │ Programs ⭐   │        └───────────────────────────┘  └─▶│ ✅ TaskFlow (one tap)  │
 │ Internships ✓ │                                          └──────────────────────┘
 │ Company boards│
 │ Hack2Skill    │
 │ Remote roles  │
 └───────────────┘
```

---

## The problem → the solution

Every ambitious student and developer faces the same problem: the best opportunities are scattered across a dozen platforms, and the good ones are missed simply because **nobody can check them all, every day, and judge which ones matter to them.** Manually scrolling Devpost, Devfolio, GitHub, Reddit, Hacker News, ArXiv, MLH, Unstop, and contest trackers is a losing game.

Opportunity Hunter inverts the model. It **scans them for you, filters the noise, ranks what's left by how much *you specifically* would regret missing it, and pushes only the signal** — then turns each opportunity into an action you can take with a single tap. The design tagline: *"Stop scrolling for opportunities. Make opportunities find you."*

## How it works

A modular Python pipeline built around a single normalized `Opportunity` data model. Source collectors (each isolated, so one failure never takes down the run) feed a keyword relevance filter, then an **LLM scorer that ranks each item against a personal profile**, then deduplication, then a policy layer that decides what to notify and what to propose. It runs **fully autonomously in the cloud via GitHub Actions on a daily schedule** — laptop-independent, with dedup state committed back to the repo so it resumes exactly where it left off.

Engineering deliberately handled real-world fragility: dead RSS feeds were swapped for JSON APIs, changed site markup was re-scraped resiliently, and aggregator listings are **independently verified** (dead links dropped) before they ever reach you. When Reddit shut its feeds in November 2026, the source was retired rather than scraped against Reddit's terms.

```mermaid
flowchart LR
    subgraph S["🌐 14 Sources"]
        direction TB
        A1[ArXiv] & A2[GitHub] & A3[Hacker News]
        A4[Devpost] & A5[Devfolio]
        A7[clist.by] & A8[MLH] & A9[Unstop]
        A10["Flagship Programs ⭐"] & A11["Internships (verified) ✓"]
        A12[HackerEarth] & A13[Hack2Skill] & A14["Company boards"] & A15["Remote roles"]
    end
    S --> F["🔎 Relevance filter<br/>keyword match vs. profile"]
    F --> SC["🧠 LLM score 0–10<br/>regret-aware · model-agnostic<br/>(rule scorer as fallback)"]
    SC --> TU["🎚️ Offload-aware tune<br/>de-prioritise what you keep dropping"]
    TU --> D["🧹 Dedup<br/>native ID / canonical URL"]
    D --> P{"⚖️ Policy"}
    P -->|"propose"| TF["✅ TaskFlow task<br/>(you confirm with one tap)"]
    P -->|"notify"| N["📱 ntfy + 🤖 Telegram digest"]
    D --> B["🖥️ Rich daily brief"]
```

## The intelligence layer (Phase 2 — shipped)

**Model-agnostic LLM scoring.** Instead of asking *"is this an AI hackathon?"*, the scorer asks *"would this person regret missing this?"* — grading each opportunity on six weighted dimensions (career impact · interest · prestige · deadline urgency · skill growth · time cost) and returning a 0–10 score, a one-line *why it matters*, and a short action plan. It talks the **OpenAI-compatible chat format**, so it works with **any provider** — the shipped default chains **Groq → Cerebras → OpenRouter** (all free tiers) and falls through on quota/error. **With no API key at all, it cleanly falls back to the deterministic rule-based scorer** — nothing ever crashes, and the model-agnostic design means you're never locked to one vendor.

**Taste-learning.** The system watches which opportunities you act on versus skip and distils that into a *learned preferences* signal that feeds back into the scoring prompt — so the more you use it, the more it ranks like you. Fully explainable (`/taste` shows exactly what it concluded).

**Offload-aware scoring & consent.** Opportunity Hunter reads the task manager's behavioural signals *only with permission* (a live `permissions` gate), and de-prioritises categories you **repeatedly** drop or offload (a 2+ pattern, never a single dismissal) — with a visible *"↓ deprioritized — you've set down similar (#hackathon ×3)"* note.

## Two-way control — the Telegram bot

Discovery is only half the job; **acting** is the other half. Each opportunity in the digest carries inline buttons and the bot is fully conversational:

| Action | What it does |
| --- | --- |
| ➕ **Plan** | one tap turns the opportunity into a well-formed TaskFlow task (clean title, link, notes, deadline, tags) |
| ✅ **Applied** / ⏭ **Skip** / ⏰ **Remind** | tracks your status; skips stop the nagging; reminders resurface later |
| ✍️ **Draft** | generates a tailored, first-person *"why me"* application paragraph from your profile |
| 💬 **just ask it** | *"any AI internships closing this week?"* → a grounded answer over your live feed |
| 🧭 **/coach** | a career gap-analysis: what the elite programs you're seeing require that you don't have yet, and a concrete plan to close the gap — and it answers follow-up questions |
| 📊 **/report** | a weekly "regret report": what you applied to, skipped, and what's closing soon that you haven't acted on |

The bot is **deployed as an always-on [Cloudflare Worker](cloudflare-bot/)** (free, serverless, webhook-based) — so taps, drafts, and questions work **even when your computer is off**. It reads a compact `feed.json` from this repo and writes chosen tasks back through a file-based sync, keeping the whole loop laptop-independent. (`telegram_listener.py` is the older laptop version. Telegram delivers updates by webhook *or* by polling, never both, so it cannot receive anything while the Worker's webhook is set — the Worker is the live bot.)

## Aim it — a standing target, and a focus for this week

Interest is seasonal, and a goal outlasts a single run. Two layers, neither needs retyping:

- **`hunt_target.json`** — a goal that stays true for weeks: the kinds to hunt, the cities you could
  actually take (`"remote"` counts), a pay floor, and the date you need it by. Every run applies it by
  itself. `python wizard.py` writes it from ten questions, or copy `hunt_target.example.json`; your copy is **gitignored**. `py main.py --target`
  shows what is active. It *ranks*, it never *hides* — a once-a-year opportunity that misses the target
  still appears, lower down.
- **`--focus`** — `py main.py --now --focus internship` hunts one kind this week. The brief then runs in
  two zones: your focus on top, and **"also worth your time"** below it, ranked on its own merit.

Wide intake, narrow spend: sources page deep (hundreds of items a run), cheap rule scoring ranks them, and
only the top slice — shared across kinds so no single category can flood it — pays for LLM scoring.
Company career boards come straight from their applicant-tracking systems' public APIs (Greenhouse,
Ashby, Lever) — no scraping, no browser.

## Apply — a pack per job, prepared, never submitted

`py -m resume.apply --list`, then `py -m resume.apply <n>`, writes two files:

- **`job.md`** — the full posting from the employer's own API, the real apply link, why it ranked where it
  did, the job's skills you do **not** have yet (listed as *gaps you could close*, never put on the
  resume), and a verify-before-applying checklist.
- **`resume.md`** — that job's resume, built from your own words. Every sentence a model writes is
  checked against your profile by a **deterministic claim verifier**; a skill or number your evidence
  cannot back is removed and reported. A prompt that says "don't invent" is a request, not a guarantee.

The layout follows the research, not taste: recruiters spend about 7.4 seconds on the first pass and 80%
of it on six data points (TheLadders eye-tracking, 2018), so the headline and graduation year sit at the
top; readers scan headings, bold and line openings (Nielsen Norman Group), so the most relevant project
leads and each carries one emphasised phrase; and plain words read as *more* intelligent (Oppenheimer,
2006), so model text is linted for the phrases recruiters flag as AI-written.

> **Check your own PDFs.** A resume printed with *Microsoft Print to PDF* can come out with **no text in
> it at all** — every letter drawn as a shape. It looks perfect and an ATS reads a blank page. Use your
> browser's or Word's own *Save as PDF*, then confirm the text is really there:
> `py -3.12 -c "import fitz; print(sum(len(p.get_text()) for p in fitz.open('resume.pdf')))"` must print
> a number above zero.

## How an item is scored

The **rule-based scorer** (the always-available fallback, and the fast pre-filter) is additive, capped at 10:

| Signal | Points |
| --- | --- |
| Interest keyword in **title** | +3 |
| Interest keyword in **description** | +2 |
| Deadline within **7 days** | +3 |
| Deadline within **30 days** | +1 |
| Remote / online | +2 |
| Mentions student / intern | +1 |
| From a known company (Google, Microsoft, Anthropic, NVIDIA…) | +2 |
| Prize / stipend mentioned | +1 |
| Domain term in the **title** (AI, ML, Python, developer, security…) | +3 |
| Off-domain **role** in the title (sales, marketing, HR, video editing…) with no domain term | −6 |
| A recognised opportunity kind whose title has no interest keyword | +3 |

The last three exist because of a measured regression: "internship" is itself an interest keyword, so every
internship banked +5 for its own name while a hackathon called "YODHA 2.0" banked nothing — and a Video Editor
internship outranked the NASA Space Apps Challenge. Judging on the **title** (where the role is named) fixed it.

When an LLM key is present, the **multi-dimensional LLM score takes over** (the policy layer prefers it automatically); otherwise these rules run. Either way the scale is shared, so the tiers below always apply:

> **9–10** 🔥 act today · **7–8** ⚡ act this week · **5–6** 📌 review · **1–4** 📚 learning feed
>
> Deadlines drive urgency: real deadlines are parsed from the sources that carry them, and the **Deadline Radar** resurfaces flagship programs as their application windows open. Nothing is auto-added to your board — high-value items are **proposed**, and you confirm with one tap.

## Status & roadmap

**Phase 1 — Collect & Rank ✅ (shipped):** 15 sources live and proven in the cloud, relevance filtering, urgency scoring, deduplication, dual desktop/phone notifications, and injection-safe task-manager integration — all end to end.

**Phase 2 — Intelligence & Control ✅ (shipped):** model-agnostic LLM scoring (with rule-based fallback), taste-learning, offload-aware tuning + a permission gate, and a full **two-way Telegram bot** — inline-button actions, the conversational `/ask`, the `/coach` gap-analysis, ✍️ tap-to-draft, and `/report` — running always-on as a **Cloudflare Worker**.

**Phase 3 — Assistant 🔜 (next):** deeper integration into a unified assistant and a visual Telegram Mini App dashboard.

```mermaid
flowchart LR
    P1["✅ Phase 1 — Collect & Rank<br/>15 sources · filter · score · dedup<br/>notify · TaskFlow · cloud automation"]
    P2["✅ Phase 2 — Intelligence & Control<br/>model-agnostic LLM scoring · taste-learning<br/>two-way Telegram bot · /ask · /coach · ✍️ draft<br/>always-on Cloudflare Worker"]
    P3["🔜 Phase 3 — Assistant<br/>unified assistant · visual Mini App"]
    P1 --> P2 --> P3
    style P1 fill:#1f7a3d,stroke:#0d3,color:#fff
    style P2 fill:#1f7a3d,stroke:#0d3,color:#fff
    style P3 fill:#5a4b00,stroke:#cc0,color:#fff
```

## Sources

| # | Source | What it surfaces | Access | Notes |
| --- | --- | --- | --- | --- |
| 1 | **ArXiv** | Latest AI / ML / NLP papers | Atom API | Rock-solid, no auth |
| 2 | **GitHub** | Trending AI/ML repos (recent + high-star) | REST Search API | Token lifts rate limit |
| 3 | **Hacker News** | Top tech stories | Firebase API | Concurrent fetch |
| 4 | **Devpost** | Global hackathons | JSON API | Real deadlines + prizes |
| 5 | **Devfolio** | Every hackathon with registration open (India-heavy) | JSON API | Shows the day registration closes, not the day the event starts |
| 6 | **clist.by** | Competitive-programming contests | API v4 | Free key required |
| 7 | **MLH** | Major League Hacking events: online, or in person in India | JSON inside the season page | The event's own site is checked; closed registrations are dropped |
| 8 | **Unstop** | Hackathons · internships · scholarships (India) | JSON API | India-focused |
| 9 | **Flagship Programs** ⭐ | Curated elite programs (GSoC, Outreachy, MLH Fellowship, Amazon ML School, Google/Microsoft/NVIDIA…) | Curated watchlist + Deadline Radar | Never goes stale; LLM ranks them |
| 10 | **Internships** ✓ | AI/ML/SWE internships aggregator | SimplifyJobs feed + independent liveness verifier | Dead links dropped before they reach you |
| 11 | **HackerEarth** | Live and upcoming hackathons and hiring challenges | Public JSON API | No key; hiring challenges are filed as jobs, not hackathons |
| 12 | **Hack2Skill** | Events with registration still open (many Google-backed builds in India) | Public JSON API | No key; a paid ticket is flagged on the card |
| 13 | **Company career boards** | Intern, new-grad and research roles from the `ats_companies.json` watchlist | Public ATS JSON APIs (Greenhouse, Ashby, Lever, …) | No key or auth; student-relevant roles only |
| 14 | **Remote roles** | Intern and entry-level remote roles open to India or worldwide | Himalayas API | No key; credited "via Himalayas", apply link unchanged |
| 15 | **Kaggle** | Official competitions and dated courses | Kaggle API | Free token required; shows the last day to join, not the day it ends |

One more source is registered but not in the daily set: `unstop_jobs` (Unstop internships and jobs only) runs in the hourly fresh-postings watcher, so the daily run reads the 15 sources above.

Each source is one `fetch()` function registered in [`sources/`](sources/) and wrapped so a single failure never crashes the run — **adding a new source is one file plus one registry line.**

## Quick Start

```bash
# 1. Clone
git clone https://github.com/Mohith535/opportunity-hunter.git
cd opportunity-hunter

# 2. Configure (copy the template, then fill in your own values)
cp .env.example .env

# 2b. Aim it at you: ten questions about your interests, cities, pay and date
python wizard.py

# 3. Install
pip install -r requirements.txt

# 4. Dry run (no notifications, no task writes)
python main.py --test

# 5. Real run (sends the digest; proposes high-value items you confirm with a tap)
python main.py --now
```

**CLI flags:** `--now` run once · `--test` dry run · `--sources arxiv,devfolio` run a subset · `--recap` re-show the last brief · *(no flag)* start the daily 08:00 scheduler.

**Configuration (all optional, names only — never commit real values):**
- `NTFY_TOPIC` — your private ntfy.sh topic for phone push.
- `GROQ_API_KEY` / `CEREBRAS_API_KEY` / `OPENROUTER_API_KEY` — any one enables LLM scoring (free tiers). With none set, the rule-based scorer runs.
- `CLIST_USERNAME` / `CLIST_API_KEY` — free key for the contests source.
- `KAGGLE_API_TOKEN`: free token for the Kaggle source ([kaggle.com/settings/api](https://www.kaggle.com/settings/api)).
- `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` — for the interactive Telegram digest + bot.

**Running your own copy (a fork):** this repo commits its own hunt data in `data/`. Delete `data/history.json`, `data/seen_items.json`, `data/feed.json` and `data/fresh_checked.json` before your first run (they're recreated empty), or the items already seen here will be hidden from you. The laptop sync merges the cloud copy from your repo, not this one: it reads `OH_CLOUD_REPO` (`owner/repo`) if you set it, and otherwise your clone's `origin` remote.

**Run it in the cloud:** the included [GitHub Actions workflow](.github/workflows/daily.yml) runs the hunt daily at 08:00 IST, sends the digest, and commits dedup state back so it never repeats itself — fully laptop-independent. Add the keys above as **repository secrets**.

**Application packs on your phone:** after the hunt, the same run sends the day's best new internships and jobs to Telegram as ready packs — the resume PDF with a card (eligibility, skill fit, place, pay, deadline) and ✅ Applied / ⏭ Skip / ⏰ Remind buttons, then the DOCX and `job.md`. It needs your two private files, which never enter the repo: `py sync_secrets.py` sends `hunt_target.json` and `data/career_profile.json` as secrets (`OH_TARGET_JSON`, `OH_CAREER_PROFILE`) through the `gh` CLI. Re-run it after editing either. Because this repo is public, its Action logs are public too, so the cloud run never prints your target or anything from your resume. Test it without a hunt from **Actions → Run workflow → packs_only**.

**Prep sheets for hackathons and programs:** these need a plan, not a resume, so their button is 🗺 Prep. You get one file with the dates worked back from the day registration closes, the team size, the prizes (pre-placement interviews first), whether you can enter, and which of your projects is closest to the theme. It comes from the organiser's own record on Unstop or Devfolio. No model writes any of it, and anything the organiser leaves out is marked as not stated.

**Deploy the always-on bot:** see [`cloudflare-bot/README.md`](cloudflare-bot/) — a free Cloudflare Worker that handles taps, `/ask`, `/coach`, and drafts 24/7 with no PC.

## Notifications

Phone alerts use **[ntfy.sh](https://ntfy.sh)** (free, no account) and/or the **Telegram bot** (free, interactive):

1. **ntfy:** install the app, subscribe to your private `NTFY_TOPIC` — done.
2. **Telegram:** create a bot with `@BotFather`, set `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`, and (optionally) deploy the Cloudflare Worker for always-on control.

## Privacy & consent

Local-first by design. Behavioural signals from the task manager are read **only through a live permission gate** and used solely to tune *your* ranking; raw personal data stays on your machine, and secrets are read from the environment / `.env` (git-ignored) — **never committed.**

## Contributing

Adding a new source takes one file plus one registry line. [CONTRIBUTING.md](CONTRIBUTING.md) walks through it, along with local setup and the tests. Security problems go through the private route in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)

---

*Built file-by-file, tested at each step, and proven running autonomously in the cloud.*
