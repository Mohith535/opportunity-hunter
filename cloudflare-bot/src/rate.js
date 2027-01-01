/**
 * The "Rate" tab: he answers "would you have wanted to see this?" for ~50 past listings, and those answers are
 * the key every ranking change is marked against (filters/answer_key.py makes the list and does the marking).
 *
 *   PUT  /rate            bearer: { items: [card] }     the laptop uploads the cards
 *   GET  /rate            bearer: { items, ratings }    ...and reads the answers back
 *   GET  /app/api/rate    the app: cards without scores, his answers, and the result once every card is answered
 *   POST /app/api/rate    the app: { key, v: yes|no|unsure, why?: role|place|pay|fake }
 *
 * One KV key per answer, with the answer in its metadata: KV takes one write a second per key and its reads lag,
 * so quick taps into one shared object would lose answers, and a list() returns every answer in one call.
 */
const PREFIX = "rate:";
const KEY = /^[0-9a-f]{12}$/;
const ANSWERS = ["yes", "no", "unsure"];
const REASONS = ["role", "place", "pay", "fake"];

export function badSet(items) {
  if (!Array.isArray(items) || !items.length || items.length > 300) return "items must be a list of 1 to 300 cards";
  return items.every((i) => i && KEY.test(i.key || "") && i.title) ? "" : "every card needs a key and a title";
}

export async function getRate(kv) {
  const items = JSON.parse((await kv.get("rate_set")) || "[]");
  const { keys } = await kv.list({ prefix: PREFIX });      // ponytail: the first 1,000 answers; page with the cursor past that
  return { items, ratings: Object.fromEntries(keys.map((k) => [k.name.slice(PREFIX.length), k.metadata])) };
}

/** Store one answer. Returns "" or what is wrong with it. */
export async function putRate(kv, body, at) {
  const { key, v, why = "" } = body || {};
  if (!KEY.test(key || "") || !ANSWERS.includes(v)) return "bad answer";
  if (why && (v !== "no" || !REASONS.includes(why))) return "bad reason";
  await kv.put(PREFIX + key, "1", { metadata: { v, why, at } });
  return "";
}

/** What the app gets. The hunt's own score is left out: seeing 9/10 would sway the answer. */
export function forApp({ items, ratings }) {
  const mine = Object.fromEntries(items.filter((i) => ratings[i.key]).map((i) => [i.key, ratings[i.key]]));
  const done = items.length > 0 && items.every((i) => mine[i.key]);
  return { items: items.map(({ score, ...card }) => card), ratings: mine, result: done ? result(items, mine) : null };
}

function result(items, ratings) {
  const count = (inBand) => {
    const said = items.filter((i) => inBand(i.score)).map((i) => ratings[i.key].v).filter((v) => v !== "unsure");
    return [said.filter((v) => v === "yes").length, said.length];
  };
  const why = {};
  for (const r of Object.values(ratings)) if (r.why) why[r.why] = (why[r.why] || 0) + 1;
  return { high: count((s) => s >= 7), low: count((s) => s <= 3), why };
}
