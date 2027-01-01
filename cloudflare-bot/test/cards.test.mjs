// Tests for src/cards.js — run: node test/cards.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { istDate, hookOf, when, card, todayScreen, pipeline, applyActs, connectNote, stuckText, ics, buildLabel } from "../src/cards.js";

let n = 0;
const t = (name, fn) => { fn(); n++; console.log("  PASS", name); };
const T = "2027-01-01";                                           // a Friday
const K = (i) => i.toString(16).padStart(12, "0");
const it = (i, o = {}) => ({ key: K(i), title: `ML Intern ${i}`, company: "Karya Private Limited", url: "https://x.co/" + i, source: "unstop",
  score: 7, deadline: null, tags: ["internship"], ai_summary: "why", kind: "internship", place: "Remote", abroad: false, pitch: "", checked: "",
  found: "2026-12-30", ...o });

t("the day is the Indian day, not the server's", () => {
  assert.equal(istDate(Date.parse("2026-12-31T18:29:00Z")), "2026-12-31");
  assert.equal(istDate(Date.parse("2026-12-31T18:31:00Z")), "2027-01-01");
});
t("the hook keeps money, prize, fee and company, and drops 'days left', which goes stale", () => {
  assert.equal(hookOf("🔥 💰 ₹70,000/month · 🏢 Microsoft\n🏠 remote · ⏳ 10 days left"), "🔥 💰 ₹70,000/month · 🏢 Microsoft");
  assert.equal(hookOf("📍 Nagpur"), "");
  assert.equal(hookOf(undefined), "");
  assert.equal(card(it(1, { title: "Microsoft — SWE Intern", pitch: "💰 ₹9,000/month · 🏢 Microsoft" }), T).hook, "💰 ₹9,000/month");
});
t("deadlines read as a person would say them", () => {
  assert.deepEqual(["2027-01-01", "2027-01-02", "2027-01-04", "2027-02-07", null, "2026-12-30"].map((d) => when(d, T)),
    ["closes today", "closes tomorrow", "closes in 3 days", "closes 7 Feb", "", "closed 30 Dec"]);
});
t("each card says how sure OPH is, and what is left for him to check", () => {
  assert.equal(card(it(1, { checked: "2027-01-01" }), T).trust, "✔ Full posting read on 1 Jan");
  assert.equal(card(it(1, { checked: "failed" }), T).trust, "Couldn't open the full posting");
  assert.equal(card(it(1), T).trust, "From the listing only");
  assert.match(card(it(1, { tags: ["eligibility:verify"], abroad: true }), T).check, /take students from India/);
  assert.match(card(it(1, { tags: ["eligibility:verify"] }), T).check, /rules aren't stated/);
  assert.equal(card(it(1), T).check, "");
});
t("people, note, share and calendar links open the right thing", () => {
  const c = card(it(1, { deadline: "2027-01-14", title: "Applied Scientist Intern & more", pitch: "💰 ₹30,000/month" }), T);
  assert.equal(new URL(c.people).searchParams.get("keywords"), "Karya SRM Institute of Science and Technology");
  const wa = new URL(c.wa).searchParams.get("text");
  assert.ok(wa.length < 300 && wa.includes("Applied Scientist Intern & more") && wa.includes("14 Jan") && wa.includes("https://x.co/1"), wa);
  const tg = new URL(c.tg);
  assert.ok(tg.searchParams.get("url") === "https://x.co/1" && !tg.searchParams.get("text").includes("https://"));
  assert.equal(new URL(c.cal).searchParams.get("dates"), "20270114/20270115");
  const long = card(it(1, { title: "x".repeat(400), url: "https://x.co/" + "y".repeat(150) }), T);
  assert.ok(new URL(long.wa).searchParams.get("text").length < 300);
  assert.equal(card(it(1), T).cal, "");                           // no deadline, nothing to put in a calendar
  const h = card(it(1, { kind: "hackathon" }), T);
  assert.ok(!h.people && !h.note);                                // a referral is for a job
  assert.ok(!card(it(1, { company: "" }), T).people);
});
t("the note always fits LinkedIn's 200 characters, and his year moves on by itself", () => {
  for (const title of ["ML Intern", "Research Engineering Intern (AI Evaluations and Benchmarks for Indic Languages) Summer 2027 Cohort"])
    assert.ok(connectNote("Karya", title, T).length <= 200);
  assert.match(connectNote("A very long company name that goes on for a while", "Intern", T), /^.{1,200}$/s);
  assert.match(connectNote("Karya", "ML Intern", T), /2nd-year CSE student at SRM/);
  assert.match(connectNote("Karya", "ML Intern", "2027-08-10"), /3rd-year/);
});
t("Today: act-now first, then worth applying to, the rest last, and nothing he has dealt with", () => {
  const feed = [it(1, { score: 9 }), it(2, { deadline: "2027-01-03" }), it(3), it(4, { score: 3, deadline: "2027-01-02" }), it(5, { score: 8, found: T }),
    it(6, { score: 9 }), it(7), it(8), it(9, { deadline: "2026-12-31", score: 9 })];
  const s = todayScreen(feed, { [K(6)]: { status: "applied" }, [K(7)]: { status: "skipped" }, [K(8)]: { status: "planned" } }, T);
  assert.deepEqual(s.now.map((c) => c.key), [K(2), K(1)]);        // closing soonest first
  assert.deepEqual(s.week.map((c) => c.key), [K(5), K(3)]);       // found today first
  assert.deepEqual(s.more.map((c) => c.key), [K(4)]);             // a 3/10 closing tomorrow is not "act now"
});

const mine = {
  [K(1)]: { status: "planned", title: "A", deadline: "2027-01-05", updated_at: "2026-12-30", url: "https://x.co/a" },
  [K(2)]: { status: "planned", title: "B", deadline: "2026-12-01", updated_at: "2026-11-20" },
  [K(3)]: { status: "applied", title: "C", applied_at: "2026-12-10" },
  [K(4)]: { status: "applied", title: "D", applied_at: "2026-12-01", outcome: "interview", outcome_at: "2026-12-10" },
  [K(5)]: { status: "applied", title: "E", applied_at: "2026-12-01", outcome: "rejected" },
  [K(6)]: { status: "skipped", title: "F" },
  [K(7)]: { status: "applied", title: "G", applied_at: "2026-12-30" },
  "gsoc-2027": { status: "remind", title: "GSoC", remind_at: "2027-01-15", note: "Pick a project", deadline: "2027-03-30", steps: [{ at: "2027-02-18", note: "Orgs out" }] },
  "oph-todo": { status: "done", title: "done" },
  [K(8)]: { status: "applied", applied_at: "2026-12-30" },
};
const stage = (p, id) => p.find((s) => s.id === id);
t("every application is in exactly one stage, with what happens next", () => {
  const p = pipeline(mine, T);
  assert.deepEqual(p.map((s) => [s.id, s.rows.length]), [["reminder", 1], ["planned", 1], ["applied", 3], ["interview", 1], ["offer", 0], ["closed", 2]]);
  assert.equal(stage(p, "planned").rows[0].next, "closes in 4 days");
  assert.equal(stage(p, "reminder").rows[0].next, "15 Jan: Pick a project");
  const applied = Object.fromEntries(stage(p, "applied").rows.map((r) => [r.title, r.next]));
  assert.match(applied.C, /22 days ago.*send a follow-up/);
  assert.match(applied.G, /2 days ago.*ask you on 6 Jan/);
  assert.ok(applied["Application (title not saved)"]);
  assert.ok(stage(p, "closed").rows.some((r) => r.title === "B" && /closed 1 Dec/.test(r.next)));
});
t("a tap moves it: plan, apply, interview, offer", () => {
  const tr = {};
  const r = applyActs(tr, [{ key: K(1), action: "plan", item: it(1, { deadline: "2027-01-14" }) }], T);
  assert.ok(tr[K(1)].status === "planned" && tr[K(1)].title === "ML Intern 1" && tr[K(1)].deadline === "2027-01-14");
  assert.deepEqual(r.plan.map((x) => x.key), [K(1)]);
  applyActs(tr, [{ key: K(1), action: "applied" }], "2027-01-02");
  assert.ok(tr[K(1)].status === "applied" && tr[K(1)].applied_at === "2027-01-02" && tr[K(1)].title === "ML Intern 1");
  applyActs(tr, [{ key: K(1), action: "out:interview" }], "2027-01-09");
  applyActs(tr, [{ key: K(1), action: "out:offer" }], "2027-01-20");
  assert.ok(tr[K(1)].outcome === "offer" && stage(pipeline(tr, "2027-01-21"), "offer").rows.length === 1);
});
t("the same tap sent twice changes nothing more, so a lagging store can be sent it again", () => {
  const tr = {}, acts = [{ key: K(1), action: "plan", item: it(1) }, { key: K(2), action: "skip", item: it(2) }];
  applyActs(tr, acts, T); const once = JSON.stringify(tr), again = applyActs(tr, acts, T);
  assert.equal(JSON.stringify(tr), once);
  assert.equal(again.plan.length, 0);                             // not queued in TaskFlow twice
});
t("undo puts back exactly what was there: nothing, a plan, an outcome, a reminder with its steps", () => {
  const tr = structuredClone({ [K(1)]: mine[K(1)], [K(4)]: mine[K(4)], "gsoc-2027": mine["gsoc-2027"] }), before = JSON.stringify(tr);
  const taps = [[K(2), "skip"], [K(1), "applied"], [K(4), "out:rejected"], ["gsoc-2027", "skip"]].map(([key, action]) => ({ key, action, item: it(2) }));
  applyActs(tr, taps, T); applyActs(tr, taps, T);                  // re-sent, as the app does
  assert.ok(tr[K(2)].status === "skipped" && tr[K(4)].outcome === "rejected");
  const undo = taps.map(({ key }) => ({ key, action: "undo" }));
  applyActs(tr, undo, T); assert.equal(JSON.stringify(tr), before);
  applyActs(tr, [...taps, ...undo], T); assert.equal(JSON.stringify(tr), before);
  applyActs(tr, [{ key: K(1), action: "undo" }], T); assert.equal(JSON.stringify(tr), before);   // nothing to undo: untouched
});
t("a wrong outcome can be reopened later", () => {
  const tr = { [K(5)]: { ...mine[K(5)] } };
  applyActs(tr, [{ key: K(5), action: "reopen" }], T);
  assert.equal(stage(pipeline(tr, T), "applied").rows.length, 1);
});
t("bad taps are refused, and a made-up link never gets in", () => {
  const tr = {};
  const r = applyActs(tr, [{ key: "__proto__", action: "plan" }, { key: K(1), action: "format" }, null, { key: K(2), action: "out:offer" },
    { key: K(3), action: "plan", item: { title: "ok", url: "javascript:alert(1)", deadline: "soon" } }], T);
  assert.deepEqual(Object.keys(tr), [K(3)]);
  assert.ok(!tr[K(3)].url && !tr[K(3)].deadline && r.refused === 4);
});
t("the Sunday message names what is stuck, and stays silent when nothing is", () => {
  const s = stuckText(mine, T);
  assert.match(s, /A\b.*closes in 4 days/); assert.match(s, /C\b.*22 days/); assert.match(s, /D\b.*interview/i);
  assert.ok(!/\bG\b|\bE\b|\bB\b/.test(s.replace(/<[^>]+>/g, "")), s);
  assert.equal(stuckText({ [K(7)]: mine[K(7)] }, T), "");
  assert.ok(!stuckText({ [K(1)]: { ...mine[K(1)], title: "<b>x" } }, T).includes("<b>x"));
});
t("the calendar file has each planned deadline, a three-day warning and each reminder", () => {
  const f = ics(mine, T);
  assert.ok(f.startsWith("BEGIN:VCALENDAR\r\n") && f.endsWith("END:VCALENDAR\r\n"));
  assert.ok(f.includes("DTSTART;VALUE=DATE:20270105\r\nDTEND;VALUE=DATE:20270106"));   // A closes
  assert.ok(f.includes("DTSTART;VALUE=DATE:20270102"));                                 // ...and 3 days before
  assert.ok(f.includes("DTSTART;VALUE=DATE:20270115") && f.includes("DTSTART;VALUE=DATE:20270218") && f.includes("DTSTART;VALUE=DATE:20270330"));
  assert.ok(!/SUMMARY:[^\r]*\bB\b/.test(f) && !/SUMMARY:[^\r]*\bF\b/.test(f));           // missed or skipped: not in his calendar
  const uids = [...f.matchAll(/UID:(.+)\r\n/g)].map((m) => m[1]);
  assert.equal(new Set(uids).size, uids.length);
  const odd = ics({ [K(1)]: { status: "planned", title: "Café, Tea; x\nEND:VCALENDAR " + "é".repeat(90), deadline: "2027-02-05" } }, T);
  assert.equal(odd.match(/^END:VCALENDAR/gm).length, 1);                                // a title can't end the file early
  assert.ok(odd.split("\r\n").every((l) => new TextEncoder().encode(l).length <= 75));  // RFC 5545 line length
  assert.ok(odd.includes("Café\\, Tea\\; x"));
});
t("a job builds a resume pack, a hackathon a prep sheet, a paper nothing", () => {
  const c = (kind) => card({ key: "k", title: "T", kind, url: "https://x.co" }, "2027-01-01").build;
  assert.deepEqual(["internship", "fellowship", "hackathon", "program", "research", "news", undefined].map(c), ["📦 Pack", "📦 Pack", "🗺 Prep", "🗺 Prep", "", "", ""]);
});
t("the bot and the app offer a prep sheet for exactly the kinds resume/prep.py builds", () => {
  const kinds = [...readFileSync(new URL("../../resume/prep.py", import.meta.url), "utf8").match(/^KINDS = \{(.*)\}/m)[1].matchAll(/"(\w+)"/g)].map((m) => m[1]).sort();
  for (const k of kinds) assert.equal(buildLabel(k), "🗺 Prep");
  const app = readFileSync(new URL("../src/app.html", import.meta.url), "utf8").match(/\/\^\((hackathon\|[\w|]+)\)\$\//)[1].split("|").sort();
  assert.deepEqual(app, kinds);
});
console.log(`${n}/${n} passed`);
