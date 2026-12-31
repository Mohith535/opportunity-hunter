/**
 * /relay — make ONE job-search request from Cloudflare's network, for the daily hunt on GitHub's runners.
 *
 * Measured 31 Dec 2026: Adobe, Intel and NVIDIA (Workday) answered 429 in 10 of 10 daily runs on GitHub's
 * runners, Microsoft in 7. Probed from six runners at once: 13 of 24 direct requests were refused, and 12 of
 * 72 relayed ones that tried twice — at random, whatever Cloudflare location made them, and never all three
 * in a row for one company. So the hunt asks directly first, on a 429 asks this Worker, and this Worker tries
 * a few times. (Pinning its region with placement.region was considered: location made no difference.)
 *
 * Not an open proxy: two hosts, the two public API paths their robots.txt leave open (Workday /wday/cxs,
 * Microsoft /api/pcsx), https only, no redirects followed, bounded in and out, and behind BOT_API_TOKEN.
 */

const ALLOWED = [
  [/^[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com$/, "/wday/cxs/"],
  [/^apply\.careers\.microsoft\.com$/, "/api/pcsx/"],
];
const UA = "Mozilla/5.0 (compatible; OpportunityHunter/1.0 (personal bot))";   // = sources/ats.py _BROWSER
const MAX_BODY = 10_000;           // a Workday search body is ~100 bytes
const MAX_ANSWER = 4_000_000;      // a search page or a posting is tens of KB
const RETRY_MS = [1500, 3000, 6000];

/** The URL to fetch, or null when it is not one of the two relayed APIs. */
export function relayTarget(raw) {
  if (typeof raw !== "string" || raw.length > 2000) return null;
  let u;
  try { u = new URL(raw); } catch { return null; }
  if (u.protocol !== "https:" || u.username || u.password || u.port) return null;
  return ALLOWED.some(([host, path]) => host.test(u.hostname) && u.pathname.startsWith(path)) ? u : null;
}

/** {url, body?} → the upstream's own status and body. body present = POST it as JSON, else GET. */
export async function relay(payload, fetchImpl = fetch, wait = (ms) => new Promise((r) => setTimeout(r, ms))) {
  if (!payload || typeof payload !== "object") return new Response("bad relay payload", { status: 400 });
  const target = relayTarget(payload.url);
  if (!target) return new Response("not a relayed API", { status: 403 });
  const body = payload.body == null ? undefined : JSON.stringify(payload.body);
  if (body && body.length > MAX_BODY) return new Response("body too large", { status: 400 });
  const init = {
    method: body ? "POST" : "GET", body, redirect: "manual",
    headers: { "User-Agent": UA, Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
  };
  let r = await fetchImpl(target.href, init);
  for (const ms of RETRY_MS) {
    if (r.status !== 429) break;
    await r.body?.cancel?.();
    await wait(ms);
    r = await fetchImpl(target.href, init);
  }
  if (r.status >= 300 && r.status < 400) return new Response("upstream redirected", { status: 502 });
  const text = await r.text();
  if (text.length > MAX_ANSWER) return new Response("answer too large", { status: 502 });
  return new Response(text, { status: r.status,
                              headers: { "Content-Type": r.headers.get("Content-Type") || "application/json" } });
}
