"""Tests for filters/llm_scorer.complete() — the free-text call every resume line goes through.

Measured 4 Oct 2026: Groq's openai/gpt-oss-120b is a reasoning model, and on the resume's tailoring
prompt at max_tokens=160 it spent 158 tokens thinking and returned an EMPTY answer with
finish_reason "length". complete() returned that '' as a success, so all 8 resume packs it had built
got no tailoring and nothing said so. These tests replay that exact response.

Run:  python tests/test_llm_complete.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
from filters import llm_scorer as L

R = []
def check(name, cond, detail=""):
    R.append((name, bool(cond), detail))

class _Resp:
    status_code, headers = 200, {}
    def __init__(self, content, finish):
        self._j = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    def raise_for_status(self): pass
    def json(self): return self._j

PROVIDERS = [{"name": "groq", "base_url": "https://g", "api_key": "k", "model": "openai/gpt-oss-120b"},
             {"name": "openrouter", "base_url": "https://o", "api_key": "k", "model": "some/model"}]
sent = []
def chain(*answers):
    it = iter(answers)
    def post(url, headers=None, json=None, timeout=None):
        sent.append((url, json))
        return _Resp(*next(it))
    return post

_old_post, _old_prov, _old_use = L.requests.post, config.active_llm_providers, config.USE_LLM_SCORING
config.active_llm_providers = lambda: PROVIDERS
config.USE_LLM_SCORING = True
L.log = lambda *a, **k: None
try:
    L.requests.post = chain(("", "length"), ("LINE: a real sentence.", "stop"))
    check("1. an EMPTY answer cut off by the token limit is a failure — the next provider answers",
          L.complete("p", max_tokens=160) == "LINE: a real sentence.")

    sent.clear()
    L.requests.post = chain(("LINE: Built an always-on bot on Cloud", "length"), ("LINE: whole.", "stop"))
    check("2. a CUT-OFF answer never reaches a resume", L.complete("p", max_tokens=160) == "LINE: whole.")

    sent.clear()
    L.requests.post = chain(("LINE: fine.", "stop"))
    out = L.complete("p", max_tokens=160)
    body = sent[0][1]
    check("3. a finished answer is returned", out == "LINE: fine.")
    check("4. thinking room is added on top of the asked budget",
          body["max_tokens"] == 160 + L.REASONING_HEADROOM, body["max_tokens"])
    check("5. gpt-oss is asked to reason briefly", body.get("reasoning_effort") == "low")

    sent.clear()
    L.requests.post = chain(("x", "stop"))
    L.complete("p")
    sent.clear()
    config.active_llm_providers = lambda: PROVIDERS[1:]
    L.requests.post = chain(("x", "stop"))
    L.complete("p")
    check("6. other models are not sent reasoning_effort", "reasoning_effort" not in sent[0][1])

    config.active_llm_providers = lambda: PROVIDERS
    L.requests.post = chain(("", "length"), ("", "stop"))
    check("7. every provider empty -> '' (the caller then says tailoring failed)", L.complete("p") == "")

    # 21 Oct: Groq's default model was retired, and the cloud asked it again on every call.
    class _Err(Exception):
        def __init__(self, code):
            self.response = type("R", (), {"status_code": code})()
    calls = []
    def post404(url, headers=None, json=None, timeout=None):
        calls.append(url)
        if url.startswith("https://g"):
            r = _Resp("", "stop")
            r.raise_for_status = lambda: (_ for _ in ()).throw(_Err(404))
            return r
        return _Resp("LINE: from openrouter.", "stop")
    L._DEAD.clear()
    L.requests.post = post404
    first, second = L.complete("p"), L.complete("p")
    check("8. a provider answering 404 (retired model) is skipped for the rest of the run",
          first == second == "LINE: from openrouter." and sum(u.startswith("https://g") for u in calls) == 1, calls)
    L._DEAD.clear()

    # 31 Dec 2026: every daily run since at least 5 Dec scored 32/40. The first batch met Groq's 429, _call
    # resent the same request at once without response_format (a second 429), and both fallbacks returned
    # nothing: their reasoning models spent all 3,000 tokens thinking (measured: content 0 chars,
    # finish "length"). Groq's 429 carries retry-after in seconds; waiting it out rescues the batch.
    class _H:
        def __init__(self, code, content="LINE: ok.", headers=None, text=""):
            self.status_code, self.headers, self.text = code, headers or {}, text
            self._j = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
        def json(self): return self._j
        def raise_for_status(self):
            if self.status_code >= 400:
                raise L.requests.HTTPError(str(self.status_code), response=self)
    def script(*resps):
        it, log_ = iter(resps), []
        def post(url, headers=None, json=None, timeout=None):
            log_.append((url, dict(json)))
            return next(it)
        return post, log_
    slept = []
    _old_sleep, L.time.sleep = L.time.sleep, slept.append
    try:
        msg = ("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_secret` on tokens per "
               "minute (TPM): Limit 8000, Used 6000, Requested 4000. Please try again in 1.5s.")
        L.requests.post, got = script(_H(429, headers={"retry-after": "2"}, text=msg), _H(200, "LINE: after waiting."))
        out = L.complete("p")
        check("9. a 429 with retry-after: wait that long, then ask the SAME provider again",
              out == "LINE: after waiting." and slept == [2.0] and all(u.startswith("https://g") for u, _ in got),
              (out, slept, [u for u, _ in got]))

        slept.clear()
        L.requests.post, got = script(*[_H(429, headers={"retry-after": "1"})] * 4, _H(200, "LINE: from openrouter."))
        out = L.complete("p")
        check("10. three waits, then the next provider (1 Jan 2027: one wait still lost 1 batch in 7)",
              out == "LINE: from openrouter." and [u[:9] for u, _ in got] == ["https://g"] * 4 + ["https://o"] and slept == [1.0] * 3,
              [u for u, _ in got])

        slept.clear()
        L.requests.post, got = script(_H(429, headers={"retry-after": "3600"}), _H(200, "LINE: o1."), _H(200, "LINE: o2."))
        first, second = L.complete("p"), L.complete("p")
        check("11. a daily limit (retry-after far beyond the cap) is not waited for; the provider sits out the run",
              (first, second) == ("LINE: o1.", "LINE: o2.") and not slept
              and sum(u.startswith("https://g") for u, _ in got) == 1, (slept, [u for u, _ in got]))
        L._DEAD.clear()

        L.requests.post, got = script(_H(429))
        try:
            L._call(PROVIDERS[0], "p", json_mode=True)
        except L.requests.HTTPError:
            pass
        check("12. a 429 is never resent at once without response_format (that was a second refusal)",
              len(got) == 1, len(got))

        L.requests.post, got = script(_H(400, text="response_format not supported"), _H(200, '{"results": []}'))
        L._call(PROVIDERS[1], "p", json_mode=True)
        check("13. a 400 is still resent once without response_format",
              len(got) == 2 and "response_format" in got[0][1] and "response_format" not in got[1][1], got)

        nv = next(p for p in config.LLM_PROVIDERS if p["name"] == "nvidia")
        orr = next(p for p in config.LLM_PROVIDERS if p["name"] == "openrouter")
        L.requests.post, got = script(_H(200), _H(200))
        L._call({**nv, "api_key": "k"}, "p")
        L._call({**orr, "api_key": "k"}, "p")
        check("14. the fallbacks are asked not to think (measured 31 Dec: 8/8 parsed with it, 0/8 without)",
              got[0][1].get("chat_template_kwargs") == {"enable_thinking": False}
              and got[1][1].get("reasoning") == {"enabled": False}, [b for _, b in got])
        from models import Opportunity as _Op
        from types import SimpleNamespace as _NS
        L._DEAD.clear()
        config.active_llm_providers = lambda: PROVIDERS
        ok2 = '{"results": [{"i": 0, "score": 7}, {"i": 1, "score": 3}]}'
        L.requests.post, got = script(_H(402), _H(200, ok2))
        L.score_items([_Op(f"Job {i}", "https://x", "ats") for i in range(2)], _NS(name="M", to_prompt_block=lambda: "p"))
        check("14b. the run keeps what health.py needs: how many were read, and who failed with which code",
              L.LAST["wanted"] == 2 and L.LAST["scored"] == 2 and list(L.LAST["failed"].values()) == ["402"], L.LAST)
        L._DEAD.clear()
        check("15. the 429's limit is named in the log without the organisation id",
              L._limit_kind(msg) == "tokens per minute" and "org_secret" not in L._limit_kind(msg))
    finally:
        L.time.sleep = _old_sleep
finally:
    L.requests.post, config.active_llm_providers, config.USE_LLM_SCORING = _old_post, _old_prov, _old_use

from models import Opportunity  # noqa: E402
_posting = ("**About Karya** " + "Karya builds better AI for the Global Majority. " * 30 + "\n## About the Role:\nYou will build and run "
            "evaluations of AI models. " + "Strong Python. " * 40)
_o = Opportunity("Research Engineering Intern, AI Evaluations — Karya", "https://x", "ats", "Karya | Bengaluru, India | via Greenhouse")
check("16. without the posting the model sees the listing line only", L._item_payload(0, _o)["description"] == _o.description)
_o.raw["role_text"] = L.role_text(_posting)
check("17. with it, the model reads what the job is, not the company's story",
      "build and run evaluations" in L._item_payload(0, _o)["description"][:140] and "Global Majority" not in _o.raw["role_text"],
      L._item_payload(0, _o)["description"][:160])
check("18. the posting text never reaches history (data/ is public, and it is long)", "role_text" not in str(_o.to_dict()))
check("19. a posting without headings still gives its start", L.role_text("We need a backend intern who writes Python.") ==
      "We need a backend intern who writes Python.")

print("=" * 72)
for name, ok, detail in R:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
print("=" * 72)
passed = sum(1 for _, ok, _ in R if ok)
print(f"{passed}/{len(R)} passed")
sys.exit(0 if passed == len(R) else 1)
