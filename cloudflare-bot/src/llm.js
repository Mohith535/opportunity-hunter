/**
 * The bot's own AI answers (questions, ✍️ Draft, /coach): the first provider that answers wins.
 *
 * 1 Jan 2027: every provider here had been failing, so each of those said "couldn't, try again shortly". Groq
 * had retired llama-3.3-70b-versatile (404, since 21 Oct), Cerebras' free tier is gone (402) and OpenRouter's
 * gemma was rate-limited (429). These are the models the hunt uses. Both think before they answer, and that
 * comes out of the same allowance, so each gets SPARE tokens on top; an empty or cut-off answer is a miss.
 * When a provider retires one of them, config.py's LLM_PROVIDERS has to change too.
 */
const SPARE = 1500;

export function providers(env) {
  return [
    { base: "https://api.groq.com/openai/v1", key: env.GROQ_API_KEY, model: "openai/gpt-oss-120b", extra: { reasoning_effort: "low" } },
    { base: "https://openrouter.ai/api/v1", key: env.OPENROUTER_API_KEY, model: "nvidia/nemotron-3.5-lightning:free", extra: { reasoning: { enabled: false } } },
    { base: "https://openrouter.ai/api/v1", key: env.OPENROUTER_API_KEY, model: "google/gemma-4-31b-it:free", extra: {} },
  ].filter((p) => p.key);
}

export async function llmComplete(env, prompt, maxTokens = 500, get = fetch) {
  for (const p of providers(env)) {
    try {
      const r = await get(`${p.base}/chat/completions`, {
        method: "POST", signal: AbortSignal.timeout(20_000),
        headers: { Authorization: `Bearer ${p.key}`, "Content-Type": "application/json" },
        body: JSON.stringify({ model: p.model, messages: [{ role: "user", content: prompt }], temperature: 0.5, max_tokens: maxTokens + SPARE, ...p.extra }),
      });
      const c = r.ok ? ((await r.json()).choices || [])[0] : null;
      const text = c && c.finish_reason !== "length" && c.message && c.message.content;
      if (text && text.trim()) return text.trim();
      console.log("llm:", p.model, r.status, c ? c.finish_reason : "");     // never the prompt: it holds his profile
    } catch (e) { console.log("llm:", p.model, e && e.name); }
  }
  return "";
}
