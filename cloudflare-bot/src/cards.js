/**
 * What the app shows (1 Jan 2027): the Today screen in three groups, the pipeline of his own applications, and
 * his deadlines as a calendar file. Pure functions: index.js reads the feed and KV. node test/cards.test.mjs
 */
import { appliedOn, daysBetween, recordOutcome, FOLLOW_DAYS, OUTCOMES } from "./followup.js";

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ISO = /^\d{4}-\d{2}-\d{2}$/;
export const JOBS = ["internship", "job", "fellowship"];           // the kinds a referral and a resume pack are for
const esc = (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const cut = (s, n) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);

/** Today in India: between midnight and 05:30 IST the server's own date is still yesterday's. */
export const istDate = (ms = Date.now()) => new Date(ms + 5.5 * 36e5).toISOString().slice(0, 10);
const plus = (iso, days) => new Date(Date.parse(iso + "T00:00:00Z") + days * 864e5).toISOString().slice(0, 10);
const short = (iso) => `${Number(iso.slice(8, 10))} ${MON[Number(iso.slice(5, 7)) - 1]}`;

/** The stored hook, minus "10 days left": that was true on the day the hunt found it, not today. */
export function hookOf(pitch) {
  return String(pitch || "").split(/\n| · /).filter((p) => /^(🔥 )?(💰|🏆|💸|🏢)/u.test(p)).join(" · ");
}

export function when(deadline, today) {
  if (!ISO.test(deadline || "")) return "";
  const d = daysBetween(today, deadline);
  return d < 0 ? `closed ${short(deadline)}` : d === 0 ? "closes today" : d === 1 ? "closes tomorrow"
    : d <= 14 ? `closes in ${d} days` : `closes ${short(deadline)}`;
}

const shortCompany = (c) => String(c || "").replace(/[\s,]+(private|pvt\.?)?\s*(limited|ltd\.?|llp|inc\.?)$/i, "").trim();

/** The button that builds something for this kind: a resume pack, a prep sheet (resume/prep.py KINDS), or nothing. */
export const buildLabel = (kind) => JOBS.includes(kind) ? "📦 Pack"
  : ["hackathon", "contest", "program", "scholarship", "grant", "startup", "ambassador"].includes(kind) ? "🗺 Prep" : "";

/** The LinkedIn connection note: 200 characters is its limit. A pack's outreach.md has the one tailored to the job. */
export function connectNote(company, title, today) {
  const year = ["1st", "2nd", "3rd", "4th"][Math.min(3, Number(today.slice(0, 4)) - 2026 + (Number(today.slice(5, 7)) >= 7 ? 1 : 0))];
  const role = title.split(/\s+[—–]\s+/).pop(), built = " I built nova-cortex, an agent memory that is allowed to say “no”.";
  const say = (r, b, co) => `Hi [Name], I'm a ${year}-year CSE student at SRM, applying to ${co}'s ${r}.${b} Could I ask you one question about the team?`;
  const plain = /intern/i.test(title) ? "internship" : "role";
  return [say(role, built, company), say(plain, built, company), say(plain, "", company)].find((s) => s.length <= 200)
    || say(plain, "", cut(company, 40));
}

/** One feed item as the app shows it. */
export function card(it, today) {
  const company = shortCompany(it.company), title = String(it.title || ""), due = when(it.deadline, today);
  const hook = hookOf(it.pitch).split(" · ").filter((p) => !title.includes(p.replace("🏢 ", ""))).join(" · ");   // "Microsoft — …" says it already
  const job = JOBS.includes(it.kind), verify = (it.tags || []).includes("eligibility:verify");
  const line = [hook, due && `closes ${short(it.deadline)}`].filter(Boolean).join(" · ");   // a date: a friend may read it later
  const c = { key: it.key, title, company: title.includes(company) ? "" : company, kind: it.kind || "", place: it.place || "", abroad: !!it.abroad,
    score: it.score || 0, url: it.url || "", source: it.source || "", deadline: it.deadline || "", when: due, hook, why: it.ai_summary || "",
    fresh: it.found === today, job, build: buildLabel(it.kind), people: "", note: "", cal: "",
    trust: ISO.test(it.checked || "") ? `✔ Full posting read on ${short(it.checked)}`
      : it.checked === "failed" ? "Couldn't open the full posting" : "From the listing only",
    check: !verify ? "" : it.abroad ? "Abroad: check they take students from India" : "Its rules aren't stated: check you can apply" };
  if (job && company) {
    c.people = "https://www.linkedin.com/search/results/people/?keywords=" + encodeURIComponent(`${company} SRM Institute of Science and Technology`);
    c.note = connectNote(company, title, today);
  }
  const room = 290 - c.url.length, text = cut([cut(title, 120), line].filter(Boolean).join("\n"), Math.max(40, room));
  c.tg = "https://t.me/share/url?url=" + encodeURIComponent(c.url) + "&text=" + encodeURIComponent(text);
  c.wa = "https://wa.me/?text=" + encodeURIComponent(`${text}\n${c.url}`);
  if (ISO.test(c.deadline))
    c.cal = "https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + encodeURIComponent(`⏳ Closes: ${cut(title, 90)}`)
      + `&dates=${c.deadline.replace(/-/g, "")}/${plus(c.deadline, 1).replace(/-/g, "")}&details=` + encodeURIComponent(c.url);
  return c;
}

/** {now, week, more}. Act now = 9+/10, or 7+ and closing within 3 days. Anything he has acted on lives in "Mine". */
export function todayScreen(feed, tracker, today) {
  const out = { now: [], week: [], more: [] };
  for (const it of feed || []) {
    const left = ISO.test(it.deadline || "") ? daysBetween(today, it.deadline) : Infinity;
    if (left < 0 || (tracker[it.key] || {}).status) continue;
    const c = { ...card(it, today), left: left === Infinity ? null : left };
    (c.score >= 9 || (c.score >= 7 && left <= 3) ? out.now : c.score >= 7 ? out.week : out.more).push(c);
  }
  const soon = (c) => (c.left === null ? 999 : c.left);
  out.now.sort((a, b) => soon(a) - soon(b) || b.score - a.score);
  for (const k of ["week", "more"]) out[k].sort((a, b) => b.fresh - a.fresh || b.score - a.score || soon(a) - soon(b));
  return out;
}

const STAGES = [["reminder", "Reminders"], ["planned", "Planned"], ["applied", "Applied, waiting"], ["interview", "Interview"],
  ["offer", "Offer"], ["closed", "Closed"]];

function stageOf(e, today) {
  if (e.status === "remind") return "reminder";
  if (e.status === "planned") return e.deadline && e.deadline < today ? "closed" : "planned";
  if (e.status !== "applied") return "";                     // skipped, done
  return !e.outcome ? "applied" : ["interview", "offer"].includes(e.outcome) ? e.outcome : "closed";
}

function nextStep(stage, e, today) {
  if (stage === "reminder") return [e.remind_at && short(e.remind_at), e.note].filter(Boolean).join(": ");
  if (stage === "planned") return when(e.deadline, today) || `planned ${daysBetween(e.updated_at, today) || 0} days ago, no deadline`;
  if (stage === "interview") return `Prepare from the pack's job.md${e.outcome_at ? ` · logged ${short(e.outcome_at)}` : ""}`;
  if (stage === "offer") return e.outcome_at ? `logged ${short(e.outcome_at)}` : "";
  if (stage === "closed") return e.status === "planned" ? `${when(e.deadline, today)}, before you applied`
    : e.outcome === "rejected" ? "Rejected" : "No reply";
  const on = appliedOn(e), ago = daysBetween(on, today);
  const ask = FOLLOW_DAYS.map((d) => plus(on, d)).find((d) => d > today);
  return `Applied ${ago <= 0 ? "today" : ago === 1 ? "yesterday" : `${ago} days ago`}. ` + (ask ? `I'll ask you on ${short(ask)}.` : "No answer: send a follow-up, or close it.");
}

/** His applications, one stage each, soonest or newest first. */
export function pipeline(tracker, today) {
  const by = Object.fromEntries(STAGES.map(([id]) => [id, []]));
  for (const [key, e] of Object.entries(tracker || {})) {
    const id = e && stageOf(e, today);
    if (id) by[id].push({ key, title: e.title || "Application (title not saved)", url: e.url || "", todo: !!e.todo, next: nextStep(id, e, today),
      at: { reminder: e.remind_at, planned: e.deadline }[id] || (id === "planned" ? "9999" : ""), on: e.outcome_at || appliedOn(e) || e.updated_at || "" });
  }
  return STAGES.map(([id, label]) => ({ id, label, rows: by[id].sort((a, b) => (a.at === b.at ? (a.on < b.on ? 1 : -1) : a.at < b.at ? -1 : 1))
    .map(({ at, on, ...r }) => r) }));
}

/** A tracker row after a tap (also what a button in the chat does). */
export function withStatus(e, status, item, today, remindDays = 3) {
  const out = { ...(e || {}), status, updated_at: today };
  if (status === "applied" && !out.applied_at) out.applied_at = today;
  if (item) {
    Object.assign(out, { title: item.title, url: item.url, score: item.score, deadline: item.deadline, tags: item.tags || [] });
    if (item.company) out.company = item.company;
  }
  if (status === "remind") out.remind_at = plus(today, remindDays); else delete out.remind_at;
  return out;
}

const KEY = /^([0-9a-f]{12}|[a-z0-9][a-z0-9-]{2,60})$/;
const STATUS = { plan: "planned", applied: "applied", skip: "skipped", done: "done" };

/** The item details the app sends along, for a listing that has left the feed (Search). Nothing odd gets stored. */
function cleanItem(i) {
  if (!i || typeof i.title !== "string" || !i.title.trim()) return null;
  return { title: i.title.trim().slice(0, 200), url: /^https?:\/\//.test(i.url || "") ? String(i.url).slice(0, 1000) : "", score: Number(i.score) || 0,
    deadline: ISO.test(i.deadline || "") ? i.deadline : null, source: String(i.source || "").slice(0, 30), company: String(i.company || "").slice(0, 120),
    tags: i.kind ? [String(i.kind).slice(0, 30)] : [] };
}

/**
 * The app's taps, in order, onto the tracker (changed in place). Sending the same tap again changes nothing,
 * because the app re-sends its last minute of taps: KV can hand back a tracker up to a minute old, and the
 * write would otherwise drop them. find(key) is the feed's own copy of an item. `prev` is the row before the
 * tap, for undo.
 */
export function applyActs(tracker, acts, today, find = () => null) {
  const plan = []; let changed = 0, refused = 0;
  for (const a of acts || []) {
    const { key, action } = a || {}, e = key && Object.hasOwn(tracker, key) ? tracker[key] : null;
    const out = /^out:(interview|rejected|noreply|offer)$/.exec(action || "");
    if (!KEY.test(key || "") || !(out || ["reopen", "undo"].includes(action) ? e : STATUS[action])) { refused++; continue; }
    changed++;
    if (action === "undo") {                                   // back to the row as it was before the last tap
      if (e.prev) tracker[key] = e.prev; else if (e.prev === null) delete tracker[key];
      continue;
    }
    const { prev, ...was } = e || {};
    let row;
    if (out) row = recordOutcome(was, out[1], today);
    else if (action === "reopen") { row = { ...was }; delete row.outcome; delete row.outcome_at; }
    else {
      const seen = find(key) || cleanItem(a.item);
      if (action === "plan" && was.status !== "planned") plan.push({ key, item: seen });
      row = withStatus(was, STATUS[action], was.title ? null : seen, today);
    }
    const same = row.status === was.status && row.outcome === was.outcome && row.noreply_at === was.noreply_at;
    tracker[key] = same ? e : { ...row, prev: e ? was : null };
  }
  return { changed, refused, plan: plan.filter((p) => p.item && tracker[p.key] && tracker[p.key].status === "planned") };
}

/** Sunday: what has been waiting too long. "" when nothing is. */
export function stuckText(tracker, today) {
  const L = [], add = (icon, rows, say) => rows.slice(0, 3).forEach((e) => L.push(`${icon} ${esc(cut(e.title, 70))} — ${say(e)}`));
  const all = Object.values(tracker || {}).filter((e) => e && e.title), at = (id) => all.filter((e) => stageOf(e, today) === id);
  add("⏳", at("planned").filter((e) => e.deadline && daysBetween(today, e.deadline) <= 7).sort((a, b) => (a.deadline < b.deadline ? -1 : 1)),
    (e) => `<b>${when(e.deadline, today)}</b>, not applied yet`);
  add("📮", at("applied").filter((e) => { const d = daysBetween(appliedOn(e), today); return d >= 21 && d <= 60; }),
    (e) => `no answer for ${daysBetween(appliedOn(e), today)} days`);
  add("🎉", at("interview").filter((e) => daysBetween(e.outcome_at, today) >= 14), (e) => `interview logged ${short(e.outcome_at)}. Any news?`);
  const old = at("planned").filter((e) => !e.deadline && daysBetween(e.updated_at, today) >= 14).length;
  if (old) L.push(`🗂 ${old} planned more than two weeks ago with no deadline: apply or skip them.`);
  return L.length ? `📋 <b>Your pipeline this Sunday</b>\n${L.join("\n")}` : "";
}

/** His planned deadlines and reminders as a calendar he subscribes to once. Each deadline also gets its own
 *  event three days earlier, because Google Calendar ignores the alarms inside a subscribed calendar. */
export function ics(tracker, today) {
  const L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Opportunity Hunter//EN", "CALSCALE:GREGORIAN", "X-WR-CALNAME:OPH deadlines"];
  const text = (s) => String(s || "").replace(/\\/g, "\\\\").replace(/([,;])/g, "\\$1").replace(/\s*[\r\n]+\s*/g, " ");
  const stamp = today.replace(/-/g, "") + "T000000Z";
  const event = (uid, date, title, about) => {
    if (!ISO.test(date || "")) return;
    L.push("BEGIN:VEVENT", `UID:${uid}@oph`, `DTSTAMP:${stamp}`, `DTSTART;VALUE=DATE:${date.replace(/-/g, "")}`,
      `DTEND;VALUE=DATE:${plus(date, 1).replace(/-/g, "")}`, `SUMMARY:${text(title)}`, `DESCRIPTION:${text(about)}`, "TRANSP:TRANSPARENT", "END:VEVENT");
  };
  for (const [key, e] of Object.entries(tracker || {})) {
    const stage = e && stageOf(e, today);
    if (stage !== "planned" && stage !== "reminder") continue;
    const title = cut(e.title || "", 120), about = [e.note, e.url].filter(Boolean).join(" — ");
    if (e.deadline && e.deadline >= today) {
      event(`${key}-due`, e.deadline, `⏳ Closes today: ${title}`, about);
      if (plus(e.deadline, -3) >= today) event(`${key}-soon`, plus(e.deadline, -3), `3 days left: ${title}`, about);
    }
    if (stage === "reminder") [{ at: e.remind_at, note: e.note }, ...(e.steps || [])].forEach((s, i) =>
      event(`${key}-step-${s.at}-${i}`, s.at, `⏰ ${title}`, [s.note, e.url].filter(Boolean).join(" — ")));
  }
  L.push("END:VCALENDAR");
  return L.map(fold).join("\r\n") + "\r\n";
}

// RFC 5545: a line is at most 75 bytes; a longer one continues on the next, after a space. Never splits a character.
function fold(line) {
  const enc = new TextEncoder(); let out = "", size = 0;
  for (const ch of line) {
    const b = enc.encode(ch).length;
    if (size + b > 74) { out += "\r\n "; size = 1; }
    out += ch; size += b;
  }
  return out;
}
