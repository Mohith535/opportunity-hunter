/**
 * Opportunity Hunter — always-on Telegram bot on Cloudflare Workers (FREE, no PC).
 *
 * This is the JS port of telegram_listener.py. It runs 24/7 at the edge via a
 * Telegram WEBHOOK, so taps and questions work even when your PC is off:
 *   - reads opportunities from the public repo's feed.json (key-bearing)
 *   - Plan tap  -> writes the taskflow-sync repo's inbox.json (you `taskflow sync pull`)
 *   - Applied/Skip/Remind -> tracker state in Workers KV; taste re-learned
 *   - Draft / Coach / Ask -> Groq, then OpenRouter (src/llm.js)
 *
 * The daily DIGEST is still sent by GitHub Actions (Python), but this Worker's cron
 * STARTS it, and the hourly fresh watcher (src/schedule.js): GitHub's own schedule ran
 * 5–7 h late. Every update is acknowledged immediately and the
 * real work runs in ctx.waitUntil(), so Telegram never times out.
 *
 * Bindings (wrangler.toml + secrets):
 *   KV:      BOT_KV
 *   vars:    TASKFLOW_SYNC_REPO, OPHUNTER_FEED_URL, REMIND_DAYS
 *   secrets: TELEGRAM_BOT_TOKEN, WEBHOOK_SECRET, TASKFLOW_SYNC_TOKEN,
 *            GROQ_API_KEY, OPENROUTER_API_KEY,
 *            OWNER_CHAT_ID    only this chat is answered — the bot is public on Telegram, and it
 *                             answers with his profile, tracker and (now) edits his target
 *            BOT_API_TOKEN    bearer token for GET/PUT /target (the laptop and the daily run), and for
 *                             POST /relay: the hunt's Workday/Microsoft searches (src/relay.js)
 *            GH_DISPATCH_TOKEN  fine-grained PAT, opportunity-hunter only, Actions: read & write —
 *                             lets /pack start the cloud build, and the cron start the hunt and the
 *                             fresh watcher. If GitHub refuses it, he gets one message a day.
 */

import { applyCommand, formatTarget, validTarget, HELP as TARGET_HELP } from "./target.js";
import { appUser, calendarToken } from "./webapp.js";
import { llmComplete } from "./llm.js";
import { applyActs, buildLabel, ics, istDate, pipeline, stuckText, todayScreen, withStatus } from "./cards.js";
import { relay } from "./relay.js";
import { badSet, forApp, getRate, putRate } from "./rate.js";
import { WorkerEntrypoint } from "cloudflare:workers";
import { validatePacket, intakeKey, statusesFor, applicationsList, itemFromPacket, INTAKE_TTL,
         TELL_KINDS, ediKinds, toEdi } from "./intake.js";
import APP_HTML from "./app.html";
import { jobsAt, WORKFLOWS, alertDue, clockAlert, huntMissing } from "./schedule.js";
import { duePlan, markFollowed, recordOutcome, followupButtons, followupText, reminderText, outcomeReply,
         reminderButtons, afterReminder, reminderEntry, outsideEntry, OUTCOMES, MAX_PER_DAY } from "./followup.js";

let ORIGIN = "";   // this Worker's own https origin, learned from each request — for the Open-app buttons

export default class extends WorkerEntrypoint {
  // wrangler.toml [triggers] "30,50 1-17 * * *": the hunt at 08:00 IST, follow-ups at 09:00 IST, the fresh
  // watcher hourly at :20 IST (src/schedule.js decides which, from the minute it was scheduled for).
  async scheduled(controller) {
    return runJobs(this.env, jobsAt(new Date(controller?.scheduledTime || Date.now())));
  }

  async fetch(request) {
    const env = this.env, ctx = this.ctx;
    const url = new URL(request.url);
    ORIGIN = url.origin;
    if (url.pathname === "/cron") return cronApi(request, env);
    if (url.pathname === "/remind") return remindApi(request, env);
    if (url.pathname === "/tell" || url.pathname === "/reply-seen") return tellApi(request, env, url.pathname);
    if (url.pathname === "/target") return targetApi(request, env);
    if (url.pathname.startsWith("/intake/")) return intakeApi(request, env, url.pathname.slice(8));
    if (url.pathname === "/packs") return packsApi(request, env);
    if (url.pathname === "/relay") return relayApi(request, env);
    if (["/tracker", "/learned", "/rate"].includes(url.pathname)) return learnApi(request, env, url.pathname);
    if (url.pathname === "/app")
      return new Response(APP_HTML, { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
    if (url.pathname.startsWith("/app/api/")) return appApi(request, env, url.pathname.slice(9), ctx);
    if (url.pathname.startsWith("/cal/")) return calendarApi(request, env, url.pathname.slice(5));
    if (request.method !== "POST") {
      return new Response("Opportunity Hunter bot is running. ✅");
    }
    // Verify the request really came from Telegram (secret_token set on the webhook).
    if (env.WEBHOOK_SECRET &&
        request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    const update = await request.json().catch(() => null);
    if (update) ctx.waitUntil(handleUpdate(env, update));
    return new Response("ok");  // ack immediately
  }
}

/**
 * EDI's door into OPH (service binding `OPH`, entrypoint "Intake"; contract in EDI's worker/src/oph.ts).
 * pack(): validate, keep the packet 30 days, start the cloud build, tell him. Never throws — EDI keeps
 * the packet and offers "resend to OPH" when this says no.
 */
export class Intake extends WorkerEntrypoint {
  async pack(p) {
    try {
      const bad = validatePacket(p);
      if (bad) return { ok: false, why: bad };
      if (!this.env.GH_DISPATCH_TOKEN) return { ok: false, why: "OPH has no GH_DISPATCH_TOKEN to start the build" };
      const key = await intakeKey(p);
      await this.env.BOT_KV.put(`intake:${key}`, JSON.stringify(p), { expirationTtl: INTAKE_TTL });
      const r = await startPack(this.env, key, "intake_key");
      if (r.status !== 204) return { ok: false, why: `GitHub refused the build (${r.status})` };
      if (this.env.OWNER_CHAT_ID)
        await sendMessage(this.env, this.env.OWNER_CHAT_ID,
          `📦 Building your resume for <b>${esc(p.company)} — ${esc(p.title)}</b> (from EDI). It arrives here in about 5 minutes.`);
      return { ok: true, key, eta_min: 5 };
    } catch (e) {
      return { ok: false, why: String(e && e.message || e).slice(0, 120) };
    }
  }

  async statuses(keys) {
    try { return statusesFor(await kvGet(this.env, "tracker", {}), keys); }
    catch (e) { return {}; }
  }

  // null, never [], when the tracker can't be read: EDI reads [] as "you applied to nothing".
  async applications() {
    try { return applicationsList(await kvGet(this.env, "tracker", {})); }
    catch (e) { return null; }
  }

  // A button he tapped in EDI's chat (EDI strips its "oph:" prefix). The tracker changes exactly as for a
  // tap here. {ok, reply} — EDI shows reply and removes the buttons only when ok.
  async tap(data) {
    try {
      const r = await applyTap(this.env, String(data || ""), true);
      return r.ok ? { ok: true, reply: r.reply } : { ok: false, why: r.why };
    } catch (e) {
      return { ok: false, why: String(e && e.message || e).slice(0, 120) };
    }
  }

  async applied(title) {
    try {
      const r = await logOutside(this.env, title, "edi");
      return Array.isArray(r) ? { ok: true, key: r[0] } : { ok: false, why: r.error };
    } catch (e) {
      return { ok: false, why: String(e && e.message || e).slice(0, 120) };
    }
  }
}

// ─── routing ─────────────────────────────────────────────────────────
async function handleUpdate(env, update) {
  try {
    // Private bot. Anyone can find a Telegram bot and message it; without this, a stranger could read
    // his tracker (/report), have questions answered from his profile, and — with /target — rewrite
    // what his hunts look for. Unset OWNER_CHAT_ID keeps the old open behaviour for the old commands.
    const chat = (update.message && update.message.chat) || (update.callback_query && update.callback_query.message
      && update.callback_query.message.chat);
    if (env.OWNER_CHAT_ID && chat && String(chat.id).trim() !== String(env.OWNER_CHAT_ID).trim()) {
      if (update.callback_query) return await answerCallback(env, update.callback_query.id, "");
      if ((update.message.text || "").startsWith("/start"))
        return await sendMessage(env, chat.id, "This is a private bot.");
      return;
    }
    if (update.callback_query) return await handleCallback(env, update.callback_query);
    if (update.message) return await handleMessage(env, update.message);
  } catch (e) {
    console.log("handleUpdate error:", e && e.message);
  }
}

async function handleCallback(env, cb) {
  const data = cb.data || "";
  const i = data.indexOf(":");
  const action = i === -1 ? data : data.slice(0, i);
  const key = i === -1 ? "" : data.slice(i + 1);
  const chatId = cb.message && cb.message.chat && cb.message.chat.id;
  if (action === "plan") return handlePlan(env, key, cb, chatId);
  if (action === "draft") return handleDraft(env, key, cb, chatId);
  if (action === "pack") return handlePack(env, key, chatId, cb);
  if (["applied", "skip", "remind", "done", "out"].includes(action)) {
    const r = await applyTap(env, data, false);
    if (!r.ok) return answerCallback(env, cb.id, r.why);
    if (action !== "out") return answerCallback(env, cb.id, r.reply);
    await answerCallback(env, cb.id, "Logged ✅");
    return sendMessage(env, chatId, r.reply);
  }
  return answerCallback(env, cb.id, "");
}

async function handleMessage(env, msg) {
  const chatId = msg.chat.id;
  const text = (msg.text || "").trim();
  if (!text) return;
  if (text.startsWith("/start"))
    return sendMessage(env, chatId,
      `👋 <b>Opportunity Hunter</b> is connected (cloud, always-on).\n` +
      `Tap <b>Open OPH</b> for your target and today's packs — or use the ☰ menu.\n` +
      `Your chat id is <code>${chatId}</code>.\n` +
      `Commands: /top · /pack 2 · /target · /report · /taste · /coach · /applied <what> — or just ask me anything.`, appButton());
  if (text.startsWith("/top")) return handleTop(env, chatId);
  if (text.startsWith("/target")) return handleTarget(env, chatId, text.slice(7));
  if (text.startsWith("/pack")) return handlePackCommand(env, chatId, text.slice(5).trim());
  if (text.startsWith("/report")) return handleReport(env, chatId);
  if (text.startsWith("/applied")) return handleAppliedOutside(env, chatId, text.slice(8));
  if (text.startsWith("/taste")) return handleTaste(env, chatId);
  if (text.startsWith("/coach")) return handleCoach(env, chatId, text.slice(6).trim());
  if (text.startsWith("/"))
    return sendMessage(env, chatId, "Try /top · /pack 2 · /target · /report · /taste · /coach · /applied <what> — or ask me a question.");
  // freeform question -> grounded answer
  const feed = await getFeed(env);
  const ans = await llmComplete(env, askPrompt(await profileBlock(env), feed, text), 450);
  return sendMessage(env, chatId, ans ? mdToHtml(ans) : "Couldn't answer right now — try again shortly.");
}

// ─── handlers ────────────────────────────────────────────────────────
async function handlePlan(env, key, cb, chatId) {
  const item = await findItem(env, key);
  if (!item) return answerCallback(env, cb.id, "Couldn't find that item.");
  try {
    await addToInbox(env, item, item.score || 0);
    await setStatus(env, key, "planned", item);
    await answerCallback(env, cb.id, "Queued for TaskFlow ✅");
    await sendMessage(env, chatId,
      `✅ Queued for TaskFlow — run <code>taskflow sync pull</code> (or tap ↓ in the dashboard):\n` +
      `<b>${esc(item.title)}</b>`);
  } catch (e) {
    await answerCallback(env, cb.id, "Couldn't queue it — try again shortly.");
  }
}

// A pack is usually built for a job outside the digest's feed, so findItem missed it and the tap was
// saved with no title — 9 of his taps by 21 Oct, his most recent applications. The hunt learns from
// tap TITLES (filters/outcomes.py), so it learned nothing from them. The pack record has the title.
async function packItem(env, key) {
  const p = (await kvGet(env, "packs", [])).find((x) => x.key === key);
  return p ? { key, title: p.title, url: "", tags: [], score: 0 } : null;
}

// One tap, wherever he made it: here (handleCallback) or in EDI's chat (Intake.tap, fromEdi). → {ok, reply} or
// {ok: false, why}. A 📦 from EDI starts the build; the pack itself still arrives in OPH's chat (its files
// are sent with this bot's token).
async function applyTap(env, data, fromEdi) {
  const i = data.indexOf(":");
  const action = i === -1 ? data : data.slice(0, i), key = i === -1 ? "" : data.slice(i + 1);
  if (action === "out") {                                    // out:<interview|rejected|noreply>:<key>
    const j = key.indexOf(":"), kind = key.slice(0, j), k = key.slice(j + 1);
    const t = await kvGet(env, "tracker", {});
    if (!t[k] || !OUTCOMES[kind]) return { ok: false, why: "Couldn't find that application." };
    const today = new Date().toISOString().slice(0, 10);
    const e = t[k];
    t[k] = recordOutcome(e, kind, today);
    await kvPut(env, "tracker", t);
    return { ok: true, reply: outcomeReply(e, kind, today) };
  }
  if (["applied", "skip", "remind", "done"].includes(action)) {
    const item = (await findItem(env, key)) || (await packItem(env, key));
    const status = action === "applied" ? "applied" : action === "skip" ? "skipped" : action === "done" ? "done" : "remind";
    await setStatus(env, key, status, item);
    return { ok: true, reply: action === "applied" ? "Marked as applied ✅ — nice one!"
      : action === "done" ? "Done ✅ — crossed off."
      : action === "skip" ? "Skipped — I won't nag you about this."
        : `I'll remind you in ${env.REMIND_DAYS || 3} days ⏰` };
  }
  if (action === "pack" && fromEdi) {
    if (!/^[0-9a-f]{12}$/.test(key) || !env.GH_DISPATCH_TOKEN) return { ok: false, why: "That item can't be packed." };
    const r = await startPack(env, key);
    return r.status === 204 ? { ok: true, reply: "📦 Building the pack — the resume and job file arrive in OPH's chat in about 2 minutes." }
      : { ok: false, why: `GitHub refused the build (${r.status}).` };
  }
  return { ok: false, why: "OPH can't take that tap." };
}

// His one chat (4 Nov): a kind named in EDI_KINDS goes to EDI's Tell.tell(); if EDI refuses or throws, or the
// kind isn't switched over, it comes here, so nothing is lost. fallback=false is for a one-liner EDI gets
// on top of a message OPH's chat already has (digest, pack_ready).
async function say(env, kind, text, buttons, fallback = true) {
  if (env.EDI && ediKinds(env.EDI_KINDS).has(kind)) {
    try {
      const r = await env.EDI.tell({ kind, text, buttons: toEdi(buttons) });
      if (r && r.ok) return { ok: true, via: "edi" };
      console.log("EDI refused", kind, r && r.why);
    } catch (e) {
      console.log("EDI tell threw", kind, e && e.message);
    }
  }
  if (!fallback) return { ok: false, via: "none" };
  const r = await sendMessage(env, env.OWNER_CHAT_ID, text, buttons);
  return { ok: r.ok, via: "oph" };
}

async function handleDraft(env, key, cb, chatId) {
  const item = await findItem(env, key);
  if (!item) return answerCallback(env, cb.id, "Couldn't find that item.");
  await answerCallback(env, cb.id, "✍️ Drafting your application — one sec…");
  const text = await llmComplete(env, draftPrompt(await profileBlock(env), item), 400);
  return sendMessage(env, chatId, text
    ? `✍️ <b>Draft — ${esc(item.title.slice(0, 60))}</b>\n<blockquote>${mdToHtml(text)}</blockquote>\n<i>Tweak it and send. Good luck. 🚀</i>`
    : "Couldn't generate a draft right now — try again shortly.");
}

async function handleTop(env, chatId) {
  const feed = await getFeed(env);
  const top = feed.slice(0, 7);
  if (!top.length) return sendMessage(env, chatId, "No opportunities yet — let the hunter run.");
  // Numbered, and the numbers remembered, so "/pack 3" means exactly the third line shown here.
  await kvPut(env, "last_top", top.map((it) => it.key));
  const rows = top.map((it, i) => `${i + 1}. ${String(it.score).padStart(2)}/10  ${it.title.slice(0, 38)}`).join("\n");
  return sendMessage(env, chatId, `🏆 <b>Top opportunities</b>\n<pre>${esc(rows)}</pre>\n📦 <code>/pack 2</code> builds a resume + job file for #2.`);
}

async function handleTaste(env, chatId) {
  const d = await kvGet(env, "taste", {});
  const sig = d.signals || 0;
  if (sig < 3)
    return sendMessage(env, chatId,
      `🧪 Still learning your taste — ${sig} signal(s) so far. Tap ✅/➕/⏭ on a few more.`);
  return sendMessage(env, chatId,
    `🧠 <b>What I've learned about your taste</b> (${sig} signals)\n` +
    `👍 You go for: <b>${(d.likes || []).join(", ") || "—"}</b>\n` +
    `👎 You skip: <b>${(d.avoids || []).join(", ") || "—"}</b>`);
}

async function handleCoach(env, chatId, question) {
  const feed = await getFeed(env);
  const elite = feed.filter((it) => (it.score || 0) >= 7).slice(0, 15);
  if (elite.length < 3)
    return sendMessage(env, chatId,
      "🧭 Not enough high-value opportunities in your feed yet to coach on. Let the hunter run a few days, then ask again.");
  const context = elite.map((it) => `- ${it.title.slice(0, 74)} (${it.source})`).join("\n");
  const profile = await profileBlock(env);
  // If you typed a question after /coach, answer THAT specifically; otherwise give
  // the default gap-analysis. (Fixes the "same response every time" bug.)
  const prompt = question
    ? coachAskPrompt(profile, context, question)
    : coachPrompt(profile, context);
  const text = await llmComplete(env, prompt, 650);
  if (!text) return sendMessage(env, chatId, "Couldn't coach right now — try again shortly.");
  const heading = question ? "Coach" : "Your Career Coaching";
  return sendMessage(env, chatId,
    `🧭 <b>${heading}</b>\n<blockquote expandable>${mdToHtml(text)}</blockquote>`);
}

async function handleReport(env, chatId) {
  const t = await kvGet(env, "tracker", {});
  const feed = await getFeed(env);
  const recent = (e) => { const d = Date.parse(e.updated_at); return d && (Date.now() - d) / 864e5 <= 7; };
  const applied = Object.values(t).filter((e) => e.status === "applied" && recent(e));
  const skipped = Object.values(t).filter((e) => e.status === "skipped" && recent(e));
  const reminders = Object.values(t).filter((e) => e.status === "remind");
  const acted = new Set(Object.keys(t).filter((k) => ["applied", "skipped"].includes(t[k].status)));
  const regret = feed
    .filter((it) => !acted.has(it.key) && (it.score || 0) >= 7 && it.deadline)
    .map((it) => ({ it, days: Math.round((Date.parse(it.deadline) - Date.now()) / 864e5) }))
    .filter((x) => x.days >= 0 && x.days <= 21)
    .sort((a, b) => a.days - b.days)
    .slice(0, 5);
  const lines = ["📊 <b>Weekly Opportunity Report</b>", "",
    `✅ Applied this week: <b>${applied.length}</b>`];
  applied.slice(0, 5).forEach((e) => lines.push(`   • ${esc((e.title || "").slice(0, 50))}`));
  lines.push(`⏭ Skipped this week: <b>${skipped.length}</b>`);
  lines.push(`⏰ Reminders pending: <b>${reminders.length}</b>`);
  const outs = Object.values(t).map((e) => e.outcome).filter(Boolean);
  if (outs.length) {
    const n = (k) => outs.filter((o) => o === k).length;
    lines.push(`📮 Heard back: 🏆 ${n("offer")} offer · 🎉 ${n("interview")} interview · ❌ ${n("rejected")} rejected · 🔇 ${n("no_reply")} no reply`);
  }
  lines.push("─────────────────");
  if (regret.length) {
    lines.push("⚠️ <b>Closing soon — you haven't acted on these:</b>");
    regret.forEach(({ it, days }) => {
      const when = days === 0 ? "today" : days === 1 ? "tomorrow" : `${days} days`;
      lines.push(`   • [${it.score}/10] ${esc(it.title.slice(0, 46))} — <b>${when}</b>`);
    });
  } else {
    lines.push("🎉 Nothing high-value slipping through the cracks. Nice.");
  }
  return sendMessage(env, chatId, lines.join("\n"));
}

// ─── /target: the standing hunt target, editable from the phone ─────────
async function handleTarget(env, chatId, argText) {
  if (!env.OWNER_CHAT_ID) return sendMessage(env, chatId, "Set OWNER_CHAT_ID on the Worker first — /target edits your hunt.");
  const entry = await kvGet(env, "target", null);
  const r = applyCommand(entry && entry.target, argText);
  if (r.help) return sendMessage(env, chatId, TARGET_HELP);
  if (r.show) return sendMessage(env, chatId, formatTarget(entry), appButton());
  if (r.error) return sendMessage(env, chatId, "⚠️ " + r.error);
  await kvPut(env, "target", { target: r.target, updated_at: new Date().toISOString(), source: "phone" });
  return sendMessage(env, chatId, `✅ ${esc(r.said)}\n<i>Used from the next 08:00 run; your laptop picks it up on its next hunt.</i>`);
}

async function targetApi(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method === "GET") {
    const entry = await kvGet(env, "target", null);
    return entry ? Response.json(entry) : new Response("no target", { status: 404 });
  }
  if (request.method === "PUT") {
    const body = await request.json().catch(() => null);
    const bad = !body ? "body must be JSON" : validTarget(body.target);
    if (bad) return new Response(bad, { status: 400 });
    const when = Date.parse(body.updated_at) ? new Date(body.updated_at).toISOString() : new Date().toISOString();
    // Never let an older laptop copy replace a newer one (a /target edit from the phone). KV reads can
    // lag a write by up to ~60 s across locations, which is exactly when a laptop sync might race it.
    const held = await kvGet(env, "target", null);
    if (held && Date.parse(held.updated_at) > Date.parse(when) + 2000)
      return Response.json(held, { status: 409 });
    await kvPut(env, "target", { target: body.target, updated_at: when, source: "laptop" });
    return Response.json({ ok: true, updated_at: when });
  }
  return new Response("method not allowed", { status: 405 });
}

// Phase 6: the hunt reads his taps (GET /tracker) and hands back what it learned (PUT /learned),
// which the app shows with one-tap "+ Avoid" / "+ Tier 1". Same bearer token as /target.
async function learnApi(request, env, path) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (path === "/tracker" && request.method === "GET") {
    const t = await kvGet(env, "tracker", {});
    const packs = await kvGet(env, "packs", []);
    const out = {};
    for (const [k, e] of Object.entries(t))
      out[k] = { title: e.title || (packs.find((p) => p.key === k) || {}).title || "", status: e.status || "",
                 updated_at: e.updated_at || "", tags: e.tags || [], outcome: e.outcome || "" };
    return Response.json(out);
  }
  if (path === "/rate" && request.method === "GET") return Response.json(await getRate(env.BOT_KV));
  if (path === "/rate" && request.method === "PUT") {
    const items = ((await request.json().catch(() => null)) || {}).items, bad = badSet(items);
    if (bad) return new Response(bad, { status: 400 });
    await kvPut(env, "rate_set", items);
    return Response.json({ ok: true, items: items.length });
  }
  if (path === "/learned" && request.method === "PUT") {
    const body = await request.json().catch(() => null);
    if (!body || typeof body.likes !== "object" || typeof body.avoids !== "object" || JSON.stringify(body).length > 20000)
      return new Response("bad learned payload", { status: 400 });
    await kvPut(env, "learned", { likes: body.likes, avoids: body.avoids, signals: Number(body.signals) || 0,
      updated_at: new Date().toISOString() });
    return Response.json({ ok: true });
  }
  return new Response("method not allowed", { status: 405 });
}

// POST {url, body?} — the hunt's Workday/Microsoft searches, made from Cloudflare's network when those sites
// answer GitHub's runners 429 (src/relay.js has the allowlist and the why).
async function relayApi(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
  return relay(await request.json().catch(() => null));
}

async function sameSecret(a, b) {             // constant-time compare, so the token can't be guessed by timing
  const enc = new TextEncoder();
  const [x, y] = await Promise.all([a, b].map((s) => crypto.subtle.digest("SHA-256", enc.encode(s))));
  return crypto.subtle.timingSafeEqual(x, y);
}

// ─── /pack: build one application pack in the cloud ─────────────────────
async function handlePackCommand(env, chatId, arg) {
  const keys = await kvGet(env, "last_top", []);
  const n = parseInt(arg, 10);
  if (!n || n < 1 || n > keys.length)
    return sendMessage(env, chatId, "Send /top first, then <code>/pack 2</code> for its #2 — or tap 📦 on a digest item.");
  return handlePack(env, keys[n - 1], chatId, null);
}

async function handlePack(env, key, chatId, cb) {
  const reply = (msg) => (cb ? answerCallback(env, cb.id, msg) : sendMessage(env, chatId, msg));
  if (!/^[0-9a-f]{12}$/.test(key || "")) return reply("That item has no valid key.");
  if (!env.OWNER_CHAT_ID) return reply("Set OWNER_CHAT_ID on the Worker first.");
  if (!env.GH_DISPATCH_TOKEN) {
    if (cb) await answerCallback(env, cb.id, "");
    return sendMessage(env, chatId, "📦 /pack needs one GitHub token on the Worker (GH_DISPATCH_TOKEN) — " +
      "see cloudflare-bot/README.md → “/pack”.");
  }
  const item = await findItem(env, key);
  const r = await startPack(env, key);
  if (r.status !== 204) {
    console.log("dispatch failed:", r.status);
    return reply(`Couldn't start the build (GitHub said ${r.status}).`);
  }
  const prep = buildLabel(item?.kind) === "🗺 Prep", what = item ? " for <b>" + esc(item.title.slice(0, 70)) + "</b>" : "";
  if (cb) await answerCallback(env, cb.id, prep ? "🗺 Building the prep sheet…" : "📦 Building your pack…");
  return sendMessage(env, chatId, prep ? `🗺 Building the prep sheet${what}: dates, team, prizes and where to start. About 2 minutes.`
    : `📦 Building the pack${what} — resume PDF, DOCX and job file arrive here in about 2 minutes.`);
}

async function startPack(env, key, input = "pack_key") {
  return dispatch(env, "daily.yml", { packs_only: "true", [input]: key });
}

function dispatch(env, workflow, inputs) {
  return fetch(`https://api.github.com/repos/${env.OPHUNTER_REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`, Accept: "application/vnd.github+json",
      "User-Agent": "ophunter-bot", "X-GitHub-Api-Version": "2022-11-28" },
    body: JSON.stringify({ ref: "main", inputs }),
  });
}

// Nothing is said when the feed can't be read: that is GitHub being slow, not a missing hunt.
async function checkHunt(env) {
  const now = new Date(), today = now.toISOString().slice(0, 10), feed = await readFeed(env, true);
  if (!feed || !env.OWNER_CHAT_ID || !huntMissing(feed.hunted_at, now)) return false;
  const sent = await kvGet(env, "clock_alerts", {});
  if (!alertDue(sent, "missing", today)) return true;
  const r = await sendMessage(env, env.OWNER_CHAT_ID, `🩺 This morning's hunt didn't finish. The last one that did: ` +
    `${(feed.hunted_at || "unknown").slice(0, 10)}. The run's log says why.`,
    [[{ text: "Open the runs", url: `https://github.com/${env.OPHUNTER_REPO}/actions/workflows/daily.yml` }]]);
  if (r.ok) await kvPut(env, "clock_alerts", { ...sent, missing: today });
  return true;
}

// The cron's jobs (and POST /cron {jobs}): start a workflow, or run the follow-ups here.
async function runJobs(env, jobs) {
  const out = {};
  for (const job of jobs) {
    if (job === "followups") { out[job] = { ...(await runDaily(env)), hunt_missing: await checkHunt(env) }; continue; }
    const w = WORKFLOWS[job];
    if (!w) { out[job] = { ok: false, why: "unknown job" }; continue; }
    const status = env.GH_DISPATCH_TOKEN ? (await dispatch(env, w.file, w.inputs)).status : 0;
    out[job] = { ok: status === 204, status };
    if (status === 204 || !env.OWNER_CHAT_ID) continue;
    console.log("clock: couldn't start", job, status);
    const today = new Date().toISOString().slice(0, 10), sent = await kvGet(env, "clock_alerts", {});
    if (alertDue(sent, job, today)) {
      await sendMessage(env, env.OWNER_CHAT_ID, status ? clockAlert(job, status)
        : `⚠ Couldn't start ${w.label}: the bot has no GH_DISPATCH_TOKEN.`);
      await kvPut(env, "clock_alerts", { ...sent, [job]: today });
    }
  }
  return out;
}

// Which Telegram files make up each pack the cloud sent — the laptop's `py -m resume.sync` downloads
// them into applications/<slug>/. PUT from the cloud build, GET from the laptop; newest first, 200 kept.
async function packsApi(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  const list = await kvGet(env, "packs", []);
  if (request.method === "GET") return Response.json(list, { headers: { "Cache-Control": "no-store" } });
  if (request.method === "PUT") {
    const b = await request.json().catch(() => null);
    const ok = b && typeof b.slug === "string" && /^[A-Za-z0-9._-]{1,120}$/.test(b.slug) && Array.isArray(b.files)
      && b.files.length <= 6 && b.files.every((f) => f && typeof f.file_id === "string" && typeof f.name === "string"
        && f.name.length <= 160 && f.file_id.length <= 300);
    if (!ok) return new Response("bad pack", { status: 400 });
    const entry = { slug: b.slug, key: String(b.key || "").slice(0, 12), title: String(b.title || "").slice(0, 140),
      files: b.files.map((f) => ({ name: f.name, file_id: f.file_id })), at: new Date().toISOString() };
    await kvPut(env, "packs", [entry, ...list.filter((x) => x.slug !== b.slug)].slice(0, 200));
    return Response.json({ ok: true });
  }
  return new Response("method not allowed", { status: 405 });
}

// The packet, for the cloud build only. Never a workflow input: this repo is public, and run inputs show.
async function intakeApi(request, env, key) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method !== "GET" || !/^[0-9a-f]{12}$/.test(key)) return new Response("not found", { status: 404 });
  const p = await kvGet(env, `intake:${key}`, null);
  return p ? Response.json(p, { headers: { "Cache-Control": "no-store" } }) : new Response("not found", { status: 404 });
}

// ─── the Mini App's API (see src/webapp.js) ─────────────────────────────
function appButton() {
  return ORIGIN ? [[{ text: "📱 Open OPH", web_app: { url: ORIGIN + "/app" } }]] : undefined;
}

// His deadlines for Google Calendar, which can't send a header: the long secret in the address is the key.
async function calendarApi(request, env, name) {
  const want = await calendarToken(env.BOT_API_TOKEN);
  if (!want || request.method !== "GET" || !(await sameSecret(name, `${want}.ics`))) return new Response("not found", { status: 404 });
  return new Response(ics(await kvGet(env, "tracker", {}), istDate()),
    { headers: { "Content-Type": "text/calendar; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex" } });
}

// What the app draws: the target, today's cards, his applications.
async function appState(env) {
  const [entry, feed, tracker, learned, origin] = await Promise.all([kvGet(env, "target", null), getFeed(env),
    kvGet(env, "tracker", {}), kvGet(env, "learned", null), env.BOT_KV.get("origin")]);
  if (ORIGIN && origin !== ORIGIN) await env.BOT_KV.put("origin", ORIGIN);      // the cron has no request to learn it from
  const t = entry || {}, today = istDate();
  return { target: t.target || null, updated_at: t.updated_at || "", source: t.source || "", learned, day: today,
    today: todayScreen(feed, tracker, today), mine: pipeline(tracker, today),
    search_url: env.OPHUNTER_FEED_URL.replace("feed.json", "search.json") };
}

// The app's taps. One read and one write for the whole batch: KV takes one write a second per key.
async function appActs(env, body, ctx) {
  const acts = body && Array.isArray(body.acts) ? body.acts.slice(0, 60) : [];
  if (!acts.length) return { error: "No taps to save." };
  const [tracker, feed] = await Promise.all([kvGet(env, "tracker", {}), getFeed(env)]);
  const today = istDate(), by = new Map(feed.map((it) => [it.key, it]));
  const r = applyActs(tracker, acts, today, (k) => by.get(k) || null);
  if (r.changed) await kvPut(env, "tracker", tracker);
  ctx.waitUntil((async () => {
    await relearnTaste(env, tracker);
    for (const { key, item } of r.plan)            // one after another: each is a commit to the same file
      try { await addToInbox(env, { ...item, key }, item.score || 0); } catch (e) { console.log("taskflow inbox:", e && e.message); }
  })());
  return { ok: true, refused: r.refused, mine: pipeline(tracker, today) };
}

async function appApi(request, env, route, ctx) {
  const json = (o, status = 200) => Response.json(o, { status, headers: { "Cache-Control": "no-store" } });
  if (!(await appUser(request, env))) return json({ error: "This app only opens for its owner, from Telegram." }, 403);
  if (route === "state" && request.method === "GET") {
    return json(await appState(env));
  }
  if (route === "act" && request.method === "POST") {
    try {
      const r = await appActs(env, await request.json().catch(() => null), ctx);
      return json(r, r.error ? 400 : 200);
    } catch (e) {                                  // KV refused the write: the app sends the same taps again
      console.log("act:", e && e.message);
      return json({ error: "Couldn't save just now." }, 503);
    }
  }
  if (route === "calendar" && request.method === "POST") {
    const path = `/cal/${await calendarToken(env.BOT_API_TOKEN)}.ics`;
    const r = await sendMessage(env, env.OWNER_CHAT_ID,
      "📅 <b>Your OPH deadlines in Google Calendar</b>\nDo this once, on your laptop (the phone app can't add a calendar by link):\n" +
      "1. Open calendar.google.com\n2. Left side: <b>Other calendars</b> → <b>+</b> → <b>From URL</b>\n3. Paste this and press <b>Add calendar</b>:\n" +
      `<code>${esc(ORIGIN + path)}</code>\n\nGoogle re-reads it by itself, a few times a day. Keep the link private: anyone who has it can see your deadlines.`);
    return r.ok ? json({ ok: true }) : json({ error: "Telegram refused the message." }, 502);
  }
  if (route === "target" && request.method === "PUT") {
    const body = await request.json().catch(() => null);
    const bad = !body ? "body must be JSON" : validTarget(body.target);
    if (bad) return json({ error: bad }, 400);
    const when = new Date().toISOString();
    await kvPut(env, "target", { target: body.target, updated_at: when, source: "phone" });
    return json({ ok: true, updated_at: when });
  }
  if (route === "rate" && request.method === "GET") return json(forApp(await getRate(env.BOT_KV)));
  if (route === "rate" && request.method === "POST") {
    const bad = await putRate(env.BOT_KV, await request.json().catch(() => null), new Date().toISOString().slice(0, 10));
    return bad ? json({ error: bad }, 400) : json({ ok: true });
  }
  if (route === "pack" && request.method === "POST") {
    const body = await request.json().catch(() => ({}));
    if (!/^[0-9a-f]{12}$/.test(body.key || "")) return json({ error: "That item has no valid key." }, 400);
    if (!env.GH_DISPATCH_TOKEN) return json({ error: "Add GH_DISPATCH_TOKEN to the Worker first." }, 503);
    const r = await startPack(env, body.key);
    return r.status === 204 ? json({ ok: true }) : json({ error: `GitHub said ${r.status}` }, 502);
  }
  return json({ error: "not found" }, 404);
}

// ─── opportunity feed (from the public repo) ─────────────────────────
async function getFeed(env, bust) { return (await readFeed(env, bust))?.items || []; }
async function readFeed(env, bust) {
  try {
    // bust=true adds a cache-buster + skips the edge cache, to dodge a stale CDN copy
    // right after a fresh digest (feed.json is pushed seconds after the digest is sent).
    const url = bust ? `${env.OPHUNTER_FEED_URL}?t=${Date.now()}` : env.OPHUNTER_FEED_URL;
    const r = await fetch(url, {
      headers: { "User-Agent": "ophunter-bot" }, cf: { cacheTtl: bust ? 0 : 60 },
    });
    return r.ok ? await r.json() : null;
  } catch (e) { return null; }
}
async function findItem(env, key) {
  let feed = await getFeed(env);
  let item = feed.find((x) => x.key === key);
  if (!item) {                          // stale edge copy? force a fresh fetch and retry once
    feed = await getFeed(env, true);
    item = feed.find((x) => x.key === key);
  }
  if (!item && /^[0-9a-f]{12}$/.test(key || "")) {   // a job EDI handed over is not in the feed
    const p = await kvGet(env, `intake:${key}`, null);
    if (p) item = itemFromPacket(key, p);
  }
  return item;
}

// ─── the daily job: reminders he asked for, and "heard back?" a week after he applies ──────────
async function runDaily(env) {
  const chat = env.OWNER_CHAT_ID;
  if (!chat) return { error: "OWNER_CHAT_ID is not set" };
  const today = new Date().toISOString().slice(0, 10);
  const t = await kvGet(env, "tracker", {});
  // Titles a pack tap never stored (before packItem) come from the pack record — and are kept, so the
  // tracker itself is repaired, not only what GET /tracker shows.
  const packs = await kvGet(env, "packs", []);
  let filled = 0;
  for (const [k, e] of Object.entries(t)) {
    const p = !e.title && packs.find((x) => x.key === k);
    if (p && p.title) { e.title = p.title; filled++; }
  }
  // Three a DAY, not three a run: a manual /cron and the 09:00 trigger on the same day share the budget.
  const already = Object.values(t).filter((e) => e && e.followed_at === today).length;
  const plan = duePlan(t, today, Math.max(0, MAX_PER_DAY - already));
  let sent = 0;
  for (const [key, e] of plan.reminders) {
    const r = await say(env, "reminder", reminderText(e), reminderButtons(key, e));
    if (r.ok) { t[key] = afterReminder(e, today); sent++; }
  }
  for (const [key, e, day] of plan.followups) {
    const r = await say(env, "followup", followupText(e, day), followupButtons(key));
    if (r.ok) { t[key] = markFollowed(e, day, today); sent++; }
  }
  if (sent || filled) await kvPut(env, "tracker", t);
  // Sunday: what has been waiting too long, once, and only when something has.
  let stuck = false;
  if (new Date(today + "T00:00:00Z").getUTCDay() === 0 && (await env.BOT_KV.get("stuck_sent")) !== today) {
    const text = stuckText(t, today), origin = await env.BOT_KV.get("origin");
    if (text) {
      stuck = (await sendMessage(env, chat, text, origin ? [[{ text: "📋 Open my pipeline", web_app: { url: origin + "/app?tab=mine" } }]] : undefined)).ok;
      if (stuck) await env.BOT_KV.put("stuck_sent", today);
    }
  }
  return { reminders: plan.reminders.length, followups: plan.followups.length, sent, titles_repaired: filled, stuck };
}

// The same job on demand (bearer token): to verify it live, or run it from the laptop.
async function cronApi(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
  // {"jobs": ["fresh"]} starts that job now, as the cron would; no body = the follow-ups, as before.
  const body = await request.json().catch(() => ({}));
  const jobs = Array.isArray(body?.jobs) ? body.jobs.filter((j) => typeof j === "string").slice(0, 3) : [];
  return Response.json(jobs.length ? await runJobs(env, jobs) : await runDaily(env));
}

// The laptop and the GitHub Action can't call a service binding, so their messages come through here
// (bearer token): POST /tell {kind, text, buttons?, fallback?} → say(); POST /reply-seen {key} marks that
// a reply to that application landed in Gmail (inbox/replies.py). Only his tap sets the outcome.
async function tellApi(request, env, path) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
  const b = await request.json().catch(() => null);
  if (path === "/reply-seen") {
    const t = await kvGet(env, "tracker", {});
    if (!b || typeof b.key !== "string" || !t[b.key]) return Response.json({ ok: false, why: "no such application" }, { status: 404 });
    t[b.key].reply_seen_at = new Date().toISOString().slice(0, 10);
    await kvPut(env, "tracker", t);
    return Response.json({ ok: true });
  }
  if (!b || !TELL_KINDS.includes(b.kind) || typeof b.text !== "string" || !b.text || b.text.length > 4096
      || (b.buttons !== undefined && !Array.isArray(b.buttons)))
    return Response.json({ ok: false, why: `kind (${TELL_KINDS.join("/")}), text ≤ 4096, buttons a list` }, { status: 400 });
  return Response.json(await say(env, b.kind, b.text, b.buttons, b.fallback !== false));
}

// "Remember this for me": a reminder, or a staged plan of them, set from the laptop (bearer token).
// notifiers/remind.py is the caller. The entry lives in the tracker, so ⏰ Again / Done / Applied work.
async function remindApi(request, env) {
  const auth = request.headers.get("Authorization") || "";
  if (!env.BOT_API_TOKEN || !(await sameSecret(auth, "Bearer " + env.BOT_API_TOKEN)))
    return new Response("unauthorized", { status: 401 });
  if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
  const r = reminderEntry(await request.json().catch(() => null), new Date().toISOString().slice(0, 10));
  if (!Array.isArray(r)) return Response.json(r, { status: 400 });
  const [key, e] = r;
  const t = await kvGet(env, "tracker", {});
  t[key] = { ...(t[key] || {}), ...e };
  if (!e.steps) delete t[key].steps;
  if (!e.note) delete t[key].note;
  await kvPut(env, "tracker", t);
  return Response.json({ ok: true, key, next: e.remind_at, steps: 1 + (e.steps || []).length });
}

// An application made outside OPH (Internshala, a company site): logged like a ✅ Applied tap, so the
// 7- and 14-day "heard back?" and the outcome learning see it too.
async function handleAppliedOutside(env, chatId, rest) {
  const r = await logOutside(env, rest, "outside");
  if (!Array.isArray(r)) return sendMessage(env, chatId, r.error);
  const [, e] = r;
  return sendMessage(env, chatId,
    `✅ Logged: <b>${esc(e.title)}</b>\nI'll ask in 7 days if you heard back — with a follow-up you can send.`);
}

// /applied here and Intake.applied() from EDI write the same row. → [key, entry] or { error }.
async function logOutside(env, text, source) {
  const r = outsideEntry(text, new Date().toISOString().slice(0, 10), source);
  if (!Array.isArray(r)) return r;
  const t = await kvGet(env, "tracker", {});
  t[r[0]] = { ...(t[r[0]] || {}), ...r[1] };
  await kvPut(env, "tracker", t);
  return r;
}

// ─── KV state: tracker + taste ───────────────────────────────────────
async function kvGet(env, k, def) {
  const v = await env.BOT_KV.get(k);
  return v ? JSON.parse(v) : def;
}
async function kvPut(env, k, v) { await env.BOT_KV.put(k, JSON.stringify(v)); }

async function setStatus(env, key, status, item) {
  const t = await kvGet(env, "tracker", {});
  t[key] = withStatus(t[key], status, item, new Date().toISOString().slice(0, 10), Number(env.REMIND_DAYS || 3));
  await kvPut(env, "tracker", t);
  await relearnTaste(env, t);
}

const STOP_TAGS = new Set(["ophunter", "inbox", "opportunity", "program",
  "in-season", "opening-soon", "learning", "news"]);
async function relearnTaste(env, tracker) {
  tracker = tracker || await kvGet(env, "tracker", {});
  const pos = {}, neg = {};
  for (const e of Object.values(tracker)) {
    const tags = (e.tags || []).map((t) => t.toLowerCase()).filter((t) => !STOP_TAGS.has(t));
    const bucket = (e.status === "applied" || e.status === "planned") ? pos
      : (e.status === "skipped" ? neg : null);
    if (!bucket) continue;
    for (const t of tags) bucket[t] = (bucket[t] || 0) + 1;
  }
  const all = new Set([...Object.keys(pos), ...Object.keys(neg)]);
  const net = {}; for (const t of all) net[t] = (pos[t] || 0) - (neg[t] || 0);
  const likes = [...all].filter((t) => net[t] > 0).sort((a, b) => net[b] - net[a]).slice(0, 6);
  const avoids = [...all].filter((t) => net[t] < 0).sort((a, b) => net[a] - net[b]).slice(0, 6);
  const signals = Object.values(pos).reduce((a, b) => a + b, 0) + Object.values(neg).reduce((a, b) => a + b, 0);
  await kvPut(env, "taste", { likes, avoids, signals });
}

// ─── TaskFlow inbox (GitHub Contents API) ────────────────────────────
function ghHeaders(env) {
  return {
    "Authorization": `Bearer ${env.TASKFLOW_SYNC_TOKEN}`,
    "Accept": "application/vnd.github+json",
    "User-Agent": "ophunter-bot",
  };
}
function inboxUrl(env) {
  return `https://api.github.com/repos/${env.TASKFLOW_SYNC_REPO}/contents/inbox.json`;
}
function b64decodeUtf8(b64) {
  const bin = atob((b64 || "").replace(/\n/g, ""));
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}
function b64encodeUtf8(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = ""; for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}
async function ghGetInbox(env) {
  const r = await fetch(inboxUrl(env), { headers: ghHeaders(env) });
  if (r.status === 404) return { items: [], sha: null };
  if (!r.ok) throw new Error(`gh get inbox ${r.status}`);
  const data = await r.json();
  let items = [];
  try { items = JSON.parse(b64decodeUtf8(data.content)); } catch (e) { items = []; }
  return { items: Array.isArray(items) ? items : [], sha: data.sha };
}
async function ghPutInbox(env, items, sha, message) {
  const body = { message, content: b64encodeUtf8(JSON.stringify(items, null, 2)) };
  if (sha) body.sha = sha;
  const r = await fetch(inboxUrl(env), {
    method: "PUT", headers: { ...ghHeaders(env), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`gh put inbox ${r.status}`);
}
async function addToInbox(env, item, score) {
  const { items, sha } = await ghGetInbox(env);
  const ref = `OPH-${item.key}`;
  if (items.some((x) => x.external_ref === ref)) return true;
  items.push(toInboxItem(item, score));
  await ghPutInbox(env, items, sha, `ophunter: queue ${item.title.slice(0, 48)} [skip ci]`);
  return true;
}

// ── inbox item builder (mirrors taskflow/cloud_sync.py + integration.py) ──
const TYPE_RULES = [
  [["internship", "intern"], "internship"],
  [["fellowship"], "fellowship"],
  [["scholarship", "grant"], "scholarship"],
  [["residency"], "residency"],
  [["ambassador"], "ambassador"],
  [["hackathon", "hack2skill"], "hackathon"],
  [["conference", "webinar", "summit", "meetup", "workshop", "expo", "symposium"], "event"],
  [["competition", "contest", "challenge", "kaggle", "codeforces", "leetcode", "codechef", "atcoder"], "competition"],
  [["certification", "certificate", "credential", "course", "nanodegree"], "certification"],
  [["research", "paper", "arxiv", "preprint"], "research"],
];
const SOURCE_FALLBACK = { programs: "program", github: "learning", reddit: "news", hackernews: "news", arxiv: "research" };
const ACTION_VERB = {
  internship: "Apply:", fellowship: "Apply:", scholarship: "Apply:", residency: "Apply:",
  ambassador: "Apply:", program: "Apply:", hackathon: "Register:", competition: "Register:",
  event: "Attend:", research: "Read:", certification: "Start:", learning: "Explore:",
  news: "Read:", opportunity: "Check:",
};
function classifyType(item) {
  const hay = `${item.title} ${item.ai_summary || ""} ${(item.tags || []).join(" ")} ${item.source}`.toLowerCase();
  for (const [keys, tag] of TYPE_RULES) if (keys.some((k) => hay.includes(k))) return tag;
  return SOURCE_FALLBACK[item.source] || "opportunity";
}
function priorityWord(score) { return score >= 9 ? "critical" : score >= 7 ? "high" : "low"; }
function buildTitle(item, score) {
  const type = classifyType(item);
  const verb = ACTION_VERB[type] || "Check:";
  return `${verb} ${item.title.slice(0, 80)} #${type} #OPHunter !${priorityWord(score)}`;
}
function buildNote(item) {
  const parts = [];
  if (item.ai_summary) parts.push(`Why this matters: ${item.ai_summary}`);
  if (item.action_plan && item.action_plan.length)
    parts.push("Plan: " + item.action_plan.map((s, i) => `${i + 1}. ${s}`).join("  "));
  parts.push(`Source: ${item.source} · via OP Hunter`);
  return parts.join("\n");
}
function toInboxItem(item, score) {
  const out = {
    inbox_id: crypto.randomUUID(),
    source: "ophunter",
    external_ref: `OPH-${item.key}`,
    title: buildTitle(item, score),
    priority: priorityWord(score),
    notes: buildNote(item),
    links: item.url ? [{ url: item.url, title: item.title.slice(0, 60) }] : [],
    created_at: new Date().toISOString().slice(0, 19),
  };
  if (item.deadline) { out.deadline = item.deadline; out.deadline_type = "hard"; }
  return out;
}

// ─── profile + prompts (mirror user_profile.py / draft.py / ask.py / coach.py) ──
const PROFILE_BASE =
  `NAME: Mohith
IDENTITY: 2nd-year B.Tech CSE (AI & ML) student in India. Builder over consumer. Author of TaskFlow and Nova. Wants Google/Microsoft-level and international (esp. Japan) opportunities.
LONG-TERM GOAL: Become an exceptional AI engineer, builder, and entrepreneur before graduation.
TOP INTERESTS: AI agents, LLMs, generative AI, AI engineering, machine learning, deep learning, Python, software engineering.
HIGH-VALUE COMPANIES: Google, DeepMind, Microsoft, NVIDIA, Anthropic, OpenAI, Hugging Face, Meta, GitHub, Kaggle, IBM, AWS.
VALUES: Portfolio/resume value over cash or swag. Builder over consumer. International exposure. Startup mindset.`;

async function profileBlock(env) {
  const d = await kvGet(env, "taste", {});
  if ((d.signals || 0) >= 3) {
    const parts = [];
    if (d.likes && d.likes.length) parts.push("gravitates toward: " + d.likes.join(", "));
    if (d.avoids && d.avoids.length) parts.push("tends to skip: " + d.avoids.join(", "));
    if (parts.length) return PROFILE_BASE + "\nLEARNED FROM BEHAVIOUR — " + parts.join("; ") + ".";
  }
  return PROFILE_BASE;
}

function draftPrompt(profile, item) {
  return `You are helping the user write a short application note for an opportunity. The note is in
the FIRST person — it is their own application ("I", "my").

OPPORTUNITY:
${item.title}
${item.ai_summary || ""}

About the user (their profile):
${profile}

Write a first-person application paragraph (120-160 words) they can adapt and send.
Rules:
- Specific to THIS opportunity (reference what it actually is) — not generic.
- Lead with genuine fit: why it matches their goals and what they concretely bring
  (e.g. building TaskFlow and Nova, AI agents, the strengths in the profile).
- Confident but honest. No clichés like "I am passionate", no invented achievements.
- End with one clear line of intent.
Return ONLY the paragraph — no preamble, no greeting, no sign-off block.`;
}

function askPrompt(profile, feed, question) {
  const ctx = feed.slice(0, 30).map((it) =>
    `- ${it.title.slice(0, 72)} | ${it.score} | ${it.deadline || "rolling"} | ${it.source}`).join("\n") || "(no opportunities tracked yet)";
  const today = new Date().toISOString().slice(0, 10);
  return `You are the user's personal opportunity assistant. Answer their question using ONLY the
opportunities listed below (their current feed). Speak to them DIRECTLY in the second person
("you", "your") — never the third person or by name. Be concise and specific, and cite opportunity
titles. If the answer isn't in the data, say so honestly — never invent. Use **bold** for emphasis.

About you (for judging relevance):
${profile}

Today is ${today}.

Your opportunities (title | score/10 | deadline | source):
${ctx}

Question: ${question.slice(0, 300)}

Answer (concise, second person, cite specific titles):`;
}

function coachPrompt(profile, context) {
  return `You are the user's personal career coach — a senior mentor who is direct and honest, not a
cheerleader. Speak to them DIRECTLY in the second person ("you", "your") — never the third person or
by name. Look at the ELITE opportunities below plus their profile, then coach them:

1. GAP: What do these high-value opportunities repeatedly REQUIRE that you most likely don't have
   yet? (a published paper, real open-source contributions, a standout project, a specific skill,
   competition results.) Be specific and honest — name the actual gap.
2. PLAN: Give 2-3 CONCRETE things to build or do over the next 4-6 weeks to close that gap, each tied
   to what these opportunities actually want. Real actions, not "study more". Lead with the
   highest-leverage one.

Keep it tight and skimmable. Use **bold** for the key terms. No clichés, no fluff.

About you (the person you're coaching):
${profile}

Elite opportunities you're seeing right now:
${context}

Coach them now (GAP, then PLAN):`;
}

function coachAskPrompt(profile, context, question) {
  return `You are the user's personal career coach — direct, specific, and genuinely useful (not
generic). They asked you:

"${question}"

Answer THAT question directly with real specifics — e.g. actual research topics, specific
venues/conferences/journals to submit to, concrete next steps — grounded in their profile and the
opportunities below. Speak in the second person ("you", "your"), never the third person or by name.
Use **bold** for key terms. Don't repeat a generic gap analysis; answer what they actually asked.

About you:
${profile}

Opportunities you're seeing:
${context}

Your answer:`;
}

// ─── Telegram + util ─────────────────────────────────────────────────
async function tg(env, method, payload) {
  return fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}
async function answerCallback(env, id, text) {
  return tg(env, "answerCallbackQuery", { callback_query_id: id, text });
}
async function sendMessage(env, chatId, text, buttons) {
  const p = { chat_id: chatId, text, parse_mode: "HTML", disable_web_page_preview: true };
  if (buttons) p.reply_markup = { inline_keyboard: buttons };
  return tg(env, "sendMessage", p);
}
function esc(s) {
  return (s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// LLM output is Markdown; Telegram renders our HTML. Convert so **bold**, headings,
// and * bullets show as real bold / bullets instead of literal asterisks.
function mdToHtml(s) {
  s = esc(s || "");
  s = s.replace(/^#{1,6}\s*(.+?)\s*$/gm, "<b>$1</b>");        // # Heading -> bold
  s = s.replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");           // **bold**
  s = s.replace(/^[ \t]*[*\-]\s+/gm, "• ");                   // "* item" / "- item" -> "• "
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*/g, "$1<i>$2</i>");   // *italic*
  return s;
}

// Exported for unit-testing the inbox-item format against the Python side.
export { classifyType, priorityWord, buildTitle, buildNote, toInboxItem, mdToHtml };
