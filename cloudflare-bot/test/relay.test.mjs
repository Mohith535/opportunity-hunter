// Tests for src/relay.js — run: node test/relay.test.mjs
import assert from "node:assert/strict";
import { relay, relayTarget } from "../src/relay.js";

let n = 0;
const t = async (name, fn) => { await fn(); n++; console.log("  PASS", name); };
const NV = "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs";
const MS = "https://apply.careers.microsoft.com/api/pcsx/search?domain=microsoft.com&query=intern&location=India&start=0";

await t("only the two job-search APIs that refuse GitHub's runners are relayed", () => {
  assert.ok(relayTarget(NV));
  assert.ok(relayTarget(MS));
  assert.ok(relayTarget("https://intel.wd1.myworkdayjobs.com/wday/cxs/intel/External/job/India/Intern_JR1"));
  assert.ok(relayTarget("https://apply.careers.microsoft.com/api/pcsx/position_details?position_id=1"));
});
await t("anything else is refused: other hosts, look-alikes, other paths, http, a port, credentials", () => {
  for (const bad of [
    "https://example.com/wday/cxs/x/y/jobs",
    "https://nvidia.wd5.myworkdayjobs.com.evil.net/wday/cxs/nvidia/x/jobs",
    "https://evilmyworkdayjobs.com/wday/cxs/a/b/jobs",
    "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite",
    "https://apply.careers.microsoft.com/careers/job/1",
    "https://apply.careers.microsoft.com.evil/api/pcsx/search",
    "http://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/x/jobs",
    "https://nvidia.wd5.myworkdayjobs.com:8443/wday/cxs/nvidia/x/jobs",
    "https://user:pw@nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/x/jobs",
    "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/../../admin",
    "not a url", "", null, 42,
  ]) assert.equal(relayTarget(bad), null, String(bad));
});

const calls = [];
const fakeFetch = (...answers) => async (url, init) => {
  calls.push({ url: String(url), init });
  const [status, body, headers] = answers.shift();
  return new Response(body, { status, headers: headers || { "Content-Type": "application/json" } });
};
const noWait = async () => {};

await t("a Workday search goes out as the same POST, and its answer comes back as it was", async () => {
  calls.length = 0;
  const r = await relay({ url: NV, body: { searchText: "intern India", limit: 20 } },
                        fakeFetch([200, '{"jobPostings":[1,2]}']), noWait);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), '{"jobPostings":[1,2]}');
  assert.equal(calls[0].init.method, "POST");
  assert.equal(calls[0].init.body, '{"searchText":"intern India","limit":20}');
  assert.equal(calls[0].init.redirect, "manual");
});
await t("Microsoft's search goes out as a GET with no body", async () => {
  calls.length = 0;
  await relay({ url: MS }, fakeFetch([200, '{"data":{}}']), noWait);
  assert.equal(calls[0].init.method, "GET");
  assert.equal(calls[0].init.body, undefined);
});
await t("a 429 is asked up to three more times, each after a longer pause; a fourth 429 is the answer", async () => {
  const waits = [], wait = async (ms) => { waits.push(ms); };
  calls.length = 0;
  const ok = await relay({ url: MS }, fakeFetch([429, "a"], [429, "b"], [429, "c"], [200, '{"data":{}}']), wait);
  assert.equal(ok.status, 200);
  assert.equal(calls.length, 4);
  assert.ok(waits.length === 3 && waits[0] < waits[1] && waits[1] < waits[2], String(waits));
  assert.ok(waits.reduce((a, b) => a + b) <= 15000, "must finish inside the hunt's 30 s read timeout");
  calls.length = 0;
  const no = await relay({ url: MS }, fakeFetch([429, "a"], [429, "b"], [429, "c"], [429, "d"]), wait);
  assert.equal(no.status, 429);
  assert.equal(calls.length, 4);
  calls.length = 0; waits.length = 0;
  assert.equal((await relay({ url: MS }, fakeFetch([200, "{}"]), wait)).status, 200);
  assert.ok(calls.length === 1 && waits.length === 0);
  calls.length = 0;
  assert.equal((await relay({ url: MS }, fakeFetch([404, "gone"]), wait)).status, 404);
  assert.equal(calls.length, 1);              // only "slow down" is asked again
});
await t("refused targets, bad bodies and redirects never reach the network", async () => {
  calls.length = 0;
  assert.equal((await relay({ url: "https://example.com/x" }, fakeFetch(), noWait)).status, 403);
  assert.equal((await relay({ url: NV, body: "x".repeat(20000) }, fakeFetch(), noWait)).status, 400);
  assert.equal((await relay(null, fakeFetch(), noWait)).status, 400);
  assert.equal(calls.length, 0);
  const moved = await relay({ url: MS }, fakeFetch([302, "", { Location: "https://evil.example/" }]), noWait);
  assert.equal(moved.status, 502);
});
console.log(`${n}/${n} passed`);
