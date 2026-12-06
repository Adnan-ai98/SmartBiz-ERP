# 0005 Gemini as the AI provider

**Status:** accepted (2026-12-04). Implements D5.

**Context.** The assistant needs a hosted model for answers and tool calls. The owner chose
Google Gemini and asked not to use OpenAI.

**Decision.**
- The backend calls Gemini through Google's official `google-genai` SDK (pinned in
  `requirements/base.txt`). No AI call is made from the browser.
- Configuration comes only from the environment: `AI_PROVIDER=gemini` (default),
  `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.8-flash`), `AI_TIMEOUT_SECONDS`,
  `AI_FALLBACK_TO_LOCAL`. The key is never logged or returned by the API.
- The adapter turns the assistant's tool list into Gemini function declarations. Only
  tools the asking user is allowed to use are declared, and every call is checked again
  before it runs, inside the active organization.
- Errors are classified (timeout, rate limit, provider error, invalid or blocked
  response). With `AI_FALLBACK_TO_LOCAL=true` the offline helper answers instead and the
  reply carries a notice saying so; with `false` the API returns 503 or 429.
- Daily token limits are checked before the provider is called.

**Consequences.** Switching models is an environment change. Tests use a fake SDK client,
so CI never needs a key; a real call has to be checked locally with the owner's key.
