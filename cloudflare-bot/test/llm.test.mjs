// Tests for src/llm.js — run: node test/llm.test.mjs       (--live: one real call, keys from ../.env)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { llmComplete, providers } from "../src/llm.js";

let n = 0;
const t = async (name, fn) => { await fn(); n++; console.log("  PASS", name); };
const env = { GROQ_API_KEY: "g", OPENROUTER_API_KEY: "o" };
const answers = (...list) => { const sent = []; return [sent, async (url, o) => { sent.push({ url, ...JSON.parse(o.body) }); const a = list.shift();
  if (a instanceof Error) throw a; return { ok: a.status === 200, status: a.status, json: async () => ({ choices: [{ finish_reason: a.why || "stop", message: { content: a.text } }] }) }; }]; };
console.log = ((log) => (...a) => (String(a[0]).startsWith("llm:") ? 0 : log(...a)))(console.log);

await t("the first provider that answers wins", async () => {
  const [sent, get] = answers({ status: 200, text: " hi " });
  assert.equal(await llmComplete(env, "q", 400, get), "hi");
  assert.equal(sent.length, 1);
});
await t("retired, refused, unreachable, empty or cut off: the next one is asked", async () => {
  for (const bad of [{ status: 404 }, { status: 429 }, new Error("net"), { status: 200, text: "" }, { status: 200, text: "half an ans", why: "length" }]) {
    const [sent, get] = answers(bad, { status: 200, text: "ok" });
    assert.equal(await llmComplete(env, "q", 400, get), "ok"); assert.equal(sent.length, 2);
  }
});
await t("all down: an empty answer, never a crash", async () => {
  const [, get] = answers({ status: 404 }, { status: 402 }, { status: 429 });
  assert.equal(await llmComplete(env, "q", 400, get), "");
});
await t("a thinking model gets room to think on top of the answer", async () => {
  const [sent, get] = answers({ status: 200, text: "ok" });
  await llmComplete(env, "q", 400, get);
  assert.ok(sent[0].max_tokens >= 1500 && sent[0].reasoning_effort === "low");
});
await t("the bot and the hunt name the same Groq and OpenRouter models, so one retiring is fixed in both", () => {
  const cfg = readFileSync(new URL("../../config.py", import.meta.url), "utf8");
  for (const p of providers(env).slice(0, 2)) assert.ok(cfg.includes(`"${p.model}"`), p.model);
});
if (process.argv.includes("--live")) {
  const e = Object.fromEntries(readFileSync(new URL("../../.env", import.meta.url), "utf8").split(/\r?\n/).map((l) => /^([A-Z_]+)=(.*)$/.exec(l)).filter(Boolean).map((m) => [m[1], m[2].trim().replace(/^["']|["']$/g, "")]));
  await t("live: each of the first two really answers", async () => {
    const q = "In one sentence, what is an open-source mentorship?";
    const [a, b] = await Promise.all([llmComplete({ GROQ_API_KEY: e.GROQ_API_KEY }, q, 200), llmComplete({ OPENROUTER_API_KEY: e.OPENROUTER_API_KEY }, q, 200)]);
    console.log("   groq:", a.slice(0, 90)); console.log("   openrouter:", b.slice(0, 90)); assert.ok(a && b);
  });
}
console.log(`${n}/${n} passed`);
