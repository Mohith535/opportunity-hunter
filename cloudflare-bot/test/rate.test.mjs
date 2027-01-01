// Tests for src/rate.js — run: node test/rate.test.mjs
import assert from "node:assert/strict";
import { badSet, getRate, putRate, forApp } from "../src/rate.js";

let n = 0;
const t = async (name, fn) => { await fn(); n++; console.log("  PASS", name); };
const K = (i) => i.toString(16).padStart(12, "0");
const item = (i, score) => ({ key: K(i), title: `Role ${i}`, score });
// Workers KV as far as this uses it: get, put with metadata, list by prefix.
const fakeKv = () => {
  const m = new Map();
  return { m, get: async (k) => (m.has(k) ? m.get(k).v : null),
           put: async (k, v, o) => { m.set(k, { v, meta: o && o.metadata }); },
           list: async ({ prefix }) => ({ keys: [...m].filter(([k]) => k.startsWith(prefix)).map(([name, x]) => ({ name, metadata: x.meta })) }) };
};
const withSet = async (items) => { const kv = fakeKv(); await kv.put("rate_set", JSON.stringify(items)); return kv; };

await t("an answer is stored per item, and changing your mind replaces it", async () => {
  const kv = await withSet([item(1, 9), item(2, 2)]);
  assert.equal(await putRate(kv, { key: K(1), v: "no", why: "role" }, "2027-01-01"), "");
  assert.equal(await putRate(kv, { key: K(2), v: "yes" }, "2027-01-01"), "");
  assert.equal(await putRate(kv, { key: K(1), v: "yes" }, "2027-01-02"), "");
  const { ratings } = await getRate(kv);
  assert.deepEqual(ratings, { [K(1)]: { v: "yes", why: "", at: "2027-01-02" }, [K(2)]: { v: "yes", why: "", at: "2027-01-01" } });
});
await t("two quick taps on different cards can't overwrite each other (one storage key per card)", async () => {
  const kv = await withSet([item(1, 9), item(2, 2)]);
  await Promise.all([putRate(kv, { key: K(1), v: "yes" }, "d"), putRate(kv, { key: K(2), v: "no" }, "d")]);
  assert.equal(Object.keys((await getRate(kv)).ratings).length, 2);
});
await t("a wrong key, answer or reason is refused and stores nothing", async () => {
  const kv = await withSet([item(1, 9)]);
  for (const bad of [null, {}, { key: "x", v: "yes" }, { key: K(1), v: "maybe" }, { key: K(1), v: "no", why: "because" },
                     { key: K(1), v: "yes", why: "role" }, { key: "tracker", v: "yes" }])
    assert.notEqual(await putRate(kv, bad, "d"), "", JSON.stringify(bad));
  assert.equal(kv.m.size, 1);
});
await t("the app never sees the hunt's score while cards are left: it would sway the answer", async () => {
  const items = [item(1, 9), item(2, 2)];
  const out = forApp({ items, ratings: { [K(1)]: { v: "yes" } } });
  assert.ok(!JSON.stringify(out).includes("score"));
  assert.equal(out.result, null);
});
await t("when every card is answered it says what the hunt got right and what it buried", async () => {
  const items = [item(1, 9), item(2, 7), item(3, 5), item(4, 3), item(5, 0), item(6, 10)];
  const r = (v, why = "") => ({ v, why });
  const out = forApp({ items, ratings: { [K(1)]: r("yes"), [K(2)]: r("no", "role"), [K(3)]: r("yes"), [K(4)]: r("yes"),
                                         [K(5)]: r("no", "role"), [K(6)]: r("unsure"), [K(99)]: r("yes") } });
  assert.deepEqual(out.result, { high: [1, 2], low: [1, 2], why: { role: 2 } });   // [wanted, answered]; unsure counts in neither
  assert.ok(!JSON.stringify(out.items).includes("score"));
});
await t("with no set uploaded there is nothing to rate, and that is not 'finished'", async () => {
  const out = forApp(await getRate(fakeKv()));
  assert.deepEqual(out, { items: [], ratings: {}, result: null });
});
await t("only a real list of cards can be uploaded", () => {
  assert.equal(badSet([item(1, 9)]), "");
  for (const bad of [null, [], {}, [{ key: "x", title: "a" }], [{ key: K(1) }], Array(301).fill(item(1, 1))]) assert.notEqual(badSet(bad), "");
});
console.log(`${n}/${n} passed`);
