# Opportunity Hunter — always-on Telegram bot (Cloudflare Workers)

The JS port of `telegram_listener.py`, running 24/7 on Cloudflare Workers via a
Telegram **webhook** — so taps, drafts, `/coach`, and questions work **even when
your PC is off**. 100% free, no credit card.

**What it does:** reads opportunities from the public repo's `feed.json`; on a
**Plan** tap it writes the `taskflow-sync` repo's `inbox.json` (you run
`taskflow sync pull` to bring them in); Applied/Skip/Remind + taste live in
Cloudflare **KV**; Draft/Coach/Ask use Groq, then OpenRouter (`src/llm.js`).

> The daily **digest** is sent by GitHub Actions (Python). This Worker starts that run on time,
> handles the taps and commands, and serves the app.

---

## Deploy (one-time, ~10 min)

**0. Prereqs:** Node installed (you have it). Use `npx wrangler ...` (no global install needed).

**1. Cloudflare account** — sign up free (no card) at https://dash.cloudflare.com.

**2. Log wrangler in:**
```bash
cd cloudflare-bot
npx wrangler login          # opens a browser to authorize
```

**3. Create the KV namespace** (bot state) and paste its id into `wrangler.toml`:
```bash
npx wrangler kv namespace create BOT_KV
# -> copy the printed id into wrangler.toml under [[kv_namespaces]] id = "..."
```

**4. Set the secrets** (each prompts for the value, nothing is stored in files):
```bash
npx wrangler secret put TELEGRAM_BOT_TOKEN     # your @BotFather token
npx wrangler secret put WEBHOOK_SECRET         # any random string you invent
npx wrangler secret put TASKFLOW_SYNC_TOKEN    # GitHub PAT with repo write on taskflow-sync
npx wrangler secret put GROQ_API_KEY
npx wrangler secret put OPENROUTER_API_KEY
```
> **TASKFLOW_SYNC_TOKEN:** create a fine-grained GitHub PAT scoped to the
> `taskflow-sync` repo with **Contents: Read and write**
> (github.com → Settings → Developer settings → Personal access tokens).

**5. Deploy:**
```bash
npx wrangler deploy
# -> prints your Worker URL, e.g. https://ophunter-bot.<your-subdomain>.workers.dev
```

**6. Point Telegram at the Worker** (this switches the bot from your PC to the cloud):
```bash
curl "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/setWebhook?url=<WORKER_URL>&secret_token=<WEBHOOK_SECRET>"
```
✅ You should get `{"ok":true,...}`.

> ⚠️ Setting a webhook **disables polling** — so **stop the local
> `telegram_listener.py`** (the Worker now handles everything). To go back to local:
> `curl "https://api.telegram.org/bot<TOKEN>/deleteWebhook"` then run the listener again.

**7. (For the daily digest in the cloud)** add these as **GitHub Actions secrets**
on the `opportunity-hunter` repo so the 8 AM run sends the digest to Telegram:
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. The digest's buttons are handled by this Worker.

---

## The app (Telegram Mini App)

Tap the **☰ OPH** menu button in your chat with the bot (or **📱 Open OPH** under `/start` or `/target`).
Four tabs:

- **Today**: act now (9+/10, or closing within 3 days), then worth applying to, then the rest. Each row opens
  to why it fits, whether the full posting was read, and buttons: Open, Pack, Applied, Plan, Skip, Find people,
  Calendar, Share. Every tap can be undone.
- **Mine**: your applications by stage (planned, waiting, interview, offer, closed) with what happens next.
  *Send me the link* gives you a private calendar address with every deadline you planned.
- **Search**: every opportunity ever found. The phone downloads `data/search.json` and searches it there.
- **Target**: switches, chips and pickers for what the hunt looks for.

On Sundays the bot names whatever has been waiting too long, and says nothing when nothing has.

No login: Telegram signs every launch with the bot token, and `src/webapp.js` checks that signature and that
you are `OWNER_CHAT_ID`. What the tabs show is worked out in `src/cards.js`. The menu button is set once with
Telegram's `setChatMenuButton`, `web_app.url = https://<worker>/app`.

Run the checks: `for f in test/*.mjs; do node $f; done`

## Private bot, `/target` and `/pack`

Anyone can find a Telegram bot and message it. This one answers with your profile and tracker, and
`/target` changes what your hunts look for — so it must answer **only you**:

```bash
npx wrangler secret put OWNER_CHAT_ID      # your chat id (the /start reply shows it)
npx wrangler secret put BOT_API_TOKEN      # any long random string, e.g. python -c "import secrets;print(secrets.token_hex(32))"
```

The same `BOT_API_TOKEN` goes to the laptop (`.env`: `OH_WORKER_URL=https://ophunter-bot.<you>.workers.dev`
and `OH_WORKER_TOKEN=<token>`) and to the repo's Actions secrets (`OH_WORKER_URL`, `OH_WORKER_TOKEN`).
Then `py sync_secrets.py` once sends your laptop's `hunt_target.json` to the bot.

**`/target`** shows and edits the target from the phone (`/target help` lists the commands:
pay, places, focus, tier-1/tier-2 roles, avoid, by-date, on/off). The 08:00 cloud run reads the bot's
copy first; your laptop pulls it on its next hunt. Whichever copy changed last wins, and the bot refuses
an older laptop copy (HTTP 409) so a phone edit can't be overwritten by a sync that raced it.

**`/pack 3`** (after `/top`) or the **📦 Pack** button on a digest item starts the cloud build for that one
job; the resume PDF, DOCX and job file arrive in about 2 minutes. It needs one more secret:

1. GitHub → Settings → Developer settings → **Fine-grained tokens** → Generate new token.
2. Repository access: **Only select repositories → opportunity-hunter**.
3. Permissions → Repository → **Actions: Read and write**. Nothing else.
4. `npx wrangler secret put GH_DISPATCH_TOKEN` and paste it.

Until it is set, `/pack` replies with these steps instead of failing silently.

## Test it
Message your bot: `/start`, `/top`, `/target`, `/pack 1`, `/coach`, ask *"what's closing this week?"* —
and tap the buttons on a digest. `node test/target.test.mjs` tests the `/target` logic offline;
`npx wrangler tail` streams live logs.

## Update later
Edit `src/index.js`, then `npx wrangler deploy`. Done.
