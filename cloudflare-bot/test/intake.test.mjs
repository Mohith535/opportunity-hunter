// Tests for src/intake.js — run: node test/intake.test.mjs
import assert from "node:assert/strict";
import { validatePacket, intakeKey, statusesFor, applicationsList, itemFromPacket, JD_MIN,
         TELL_KINDS, ediKinds, toEdi } from "../src/intake.js";

const P = {
  v: 1, source: "edi", at: "2026-10-04T10:00:00Z",
  url: "https://jobs.ea.com/en_US/careers/JobDetail/Software-Engineer-Intern/216034",
  title: "Software Engineer Intern", company: "Electronic Arts", team: "EA Mobile - Slingshot Games (India)",
  location: "Hyderabad, Telangana, India", work_model: "hybrid", worker_type: "Intern - Temporary Employee",
  paid: true, deadline: null, jd: "x".repeat(JD_MIN + 50),
  requirements: { must: ["Have a solid foundation of data structures and algorithms"], bonus: [], responsibilities: [] },
  keywords: ["C++", "Java"], research: null, his_words: "private", edi_ref: "apply-to-electronic-arts",
};
let n = 0;
const t = async (name, fn) => { await fn(); n++; console.log("  PASS", name); };

await t("a real v1 packet from EDI is accepted", () => assert.equal(validatePacket(P), ""));
await t("wrong version / source / missing company are refused with a reason", () => {
  assert.match(validatePacket({ ...P, v: 2 }), /version/);
  assert.match(validatePacket({ ...P, source: "x" }), /EDI/);
  assert.match(validatePacket({ ...P, company: "" }), /company/);
});
await t("a sentence is not a posting (jd too short)", () => assert.match(validatePacket({ ...P, jd: "short" }), /jd/));
await t("a non-http url is refused; url null is fine", () => {
  assert.match(validatePacket({ ...P, url: "javascript:alert(1)" }), /url/);
  assert.equal(validatePacket({ ...P, url: null }), "");
});
await t("requirements must be lists of strings", () =>
  assert.match(validatePacket({ ...P, requirements: { must: "x" } }), /requirements/));
await t("the key is 12 hex, and the SAME job re-sent gets the SAME key", async () => {
  const a = await intakeKey(P), b = await intakeKey({ ...P, at: "2026-10-05T00:00:00Z", his_words: "again" });
  assert.match(a, /^[0-9a-f]{12}$/);
  assert.equal(a, b);
  assert.notEqual(a, await intakeKey({ ...P, url: "https://jobs.ea.com/other" }));
});
await t("statuses: 'skipped' in OPH's tracker is 'skip' in EDI's contract", () => {
  const tr = { a: { status: "applied" }, b: { status: "skipped" }, c: { status: "remind" }, d: { status: "planned" } };
  assert.deepEqual(statusesFor(tr, ["a", "b", "c", "d", "z"]),
    { a: "applied", b: "skip", c: "remind", d: "planned", z: null });
});
await t("applications: only 'applied' rows, newest first, in EDI's field names", () => {
  const tr = {
    old: { status: "applied", title: "Old tap", updated_at: "2026-09-01" },              // pre-applied_at tap
    new: { status: "applied", title: "EA SWE", applied_at: "2026-10-04", outcome: "rejected", tags: ["internship", "edi"] },
    "ext-zomato": { status: "applied", title: "Zomato", applied_at: "2026-10-30", source: "outside" },
    sk: { status: "skipped", title: "Sales", applied_at: "2026-11-01" },
    rm: { status: "remind", title: "SRFP" },
  };
  const got = applicationsList(tr);
  assert.deepEqual(got.map((a) => a.key), ["ext-zomato", "new", "old"]);
  assert.deepEqual(got[1], { key: "new", title: "EA SWE", status: "applied", applied_at: "2026-10-04",
                             outcome: "rejected", source: "edi", url: "", company: "", reply_seen_at: "" });
  tr.new.company = "Electronic Arts";
  assert.equal(applicationsList(tr)[1].company, "Electronic Arts");
  assert.equal(got[2].applied_at, "2026-09-01");          // appliedOn: updated_at for older taps
  assert.equal(got[2].outcome, null);
  assert.equal(got[2].source, "oph");
  assert.equal(got[0].source, "outside");
});
await t("applications: an empty tracker is [] (applied to nothing), never null", () => {
  assert.deepEqual(applicationsList({}), []);
  assert.deepEqual(applicationsList(undefined), []);
});
await t("tell: only the switched-over kinds go to EDI; an unknown kind never does", () => {
  assert.deepEqual([...ediKinds(" followup, reminder ,bogus,")], ["followup", "reminder"]);
  assert.equal(ediKinds("").size, 0);
  assert.equal(ediKinds(undefined).size, 0);
});
await t("tell: OPH's keyboard becomes EDI's [[{label, data}]]; link buttons and over-long data are dropped", () => {
  const kb = [[{ text: "🎉 Interview", callback_data: "out:interview:abc123abc123" }, { text: "Open", url: "https://x" }],
              [{ text: "Open only", url: "https://y" }],
              [{ text: "Too long", callback_data: "x".repeat(61) }, { text: "⏰ Again", callback_data: "remind:srfp-2027" }]];
  assert.deepEqual(toEdi(kb), [[{ label: "🎉 Interview", data: "out:interview:abc123abc123" }],
                               [{ label: "⏰ Again", data: "remind:srfp-2027" }]]);
  assert.deepEqual(toEdi(undefined), []);
  assert.ok(TELL_KINDS.includes("reply_alert") && TELL_KINDS.includes("fresh") && TELL_KINDS.includes("health") && TELL_KINDS.length === 8);
});
await t("applications: reply_seen_at travels to EDI ('' until a reply is spotted)", () => {
  const got = applicationsList({ a: { status: "applied", applied_at: "2026-10-05", reply_seen_at: "2026-11-03" },
                                 b: { status: "applied", applied_at: "2026-10-04" } });
  assert.equal(got[0].reply_seen_at, "2026-11-03");
  assert.equal(got[1].reply_seen_at, "");
});
await t("the tracker item carries title, url and key", () => {
  const it = itemFromPacket("abc123abc123", P);
  assert.equal(it.key, "abc123abc123");
  assert.match(it.title, /Software Engineer Intern — Electronic Arts/);
  assert.equal(it.url, P.url);
  assert.equal(it.company, "Electronic Arts");          // kept on the tap, for "did I apply to EA?"
});
console.log(`${n}/${n} passed`);
