---
name: mentions-check
version: 1.3.0
description: Check whether a brand is mentioned, ranked, and cited across AI search surfaces (ChatGPT, Claude, Gemini, Perplexity, Google AI Overviews/AI Mode, Microsoft Copilot, Grok) via MentionsAPI.com. The smallest MentionsAPI skill.
license: MIT-0
author: MentionsAPI
homepage: https://mentionsapi.com
repository: https://github.com/mentionsapi/ai-search-skills
tags:
  - mentionsapi
  - geo
  - ai-visibility
  - brand-monitoring
  - chatgpt
  - perplexity
  - api
  - mcp
metadata:
  openclaw:
    primaryEnv: MENTIONSAPI_KEY
    homepage: https://mentionsapi.com
    requires:
      env:
        - MENTIONSAPI_KEY
---

# mentions-check

Focused AI brand-visibility skill. Use only when the user **explicitly asks** whether a brand shows up in AI answers — its mention, rank, or citations for a specific question — not when a brand name merely appears in passing.

## When to use this skill

**DO use when the user asks:**

- "Is HubSpot mentioned when people ask ChatGPT about CRMs?"
- "Does Perplexity cite Stripe for 'best payment API'?"
- "What rank does Notion get in AI answers for 'best note-taking app'?"
- "Show up in Google AI Overviews for 'project management software'?"
- "Which brands does ChatGPT name first for 'top observability tools'?"

**Do NOT use when:**

- A brand or query appears incidentally in context
- The user is discussing GEO/AI search abstractly without a specific brand + query to measure
- The user has not signaled they want a visibility check

Each call costs credits (from 15). When the intent is ambiguous, confirm the brand and query with the user before calling.

## Tools

### `check_mentions` — from 15 credits per call

Ask one question against one or more AI surfaces and see whether `brand` is mentioned, where it ranks, and what got cited.

Arguments:

- `query` *(required)* — the natural-language question to test, e.g. `"best CRM for startups"`
- `brand` *(required)* — the brand name to look for, e.g. `"HubSpot"`
- `mode` — which surface(s) to hit (default `quick`):
  - `quick` (150 credits) — four engines in parallel: ChatGPT and Gemini as people see them in the apps, Claude and Perplexity through their APIs
  - `ai_overview` (15) · `bing_copilot` (15)
  - `chatgpt_live` (35) · `gemini_live` (35) · `ai_mode` (35) · `grok_live` (35)
  - `perplexity_live` (85) — live Perplexity answers with citations + fan-out
  - `all_live` (165) — six live surfaces in one call (Grok is its own mode)
- `providers` — subset of `["chatgpt","claude","gemini","perplexity"]` (only applies to `mode:quick`)
- `runs` — integer 1–7. AI answers vary, so several runs show how often each engine names the brand. Each run costs the price of the mode, so 3 `quick` runs cost 450 credits
- `region` — two-letter country code, e.g. `"us"`, `"gb"` (default `us`)
- `domain` — the brand's website, e.g. `"hubspot.com"`. Adds `cited` and `cited_urls` per engine: whether the answer cites that site, and which pages. No extra charge
- `include` — any of `"raw"` (the full answer), `"sentiment"` (how the answer describes the brand, and every brand it names), `"branding"` (logo and site name of cited pages). No extra charge
- `city` — localise ChatGPT and Claude to a city (`mode:quick` only)
- `models` — ask exact models, e.g. `{"claude": "claude-sonnet-5"}` (`mode:quick` only)

With `runs` of 2 or more the result adds `summary` (per engine: `named` of `answered` runs, `mention_rate`, best, worst and median rank) and `results` (every run). Report the rate, not just one run.

Example response (`mode:quick`):

```json
{
  "id": "chk_...",
  "mode": "quick",
  "query": "best CRM for startups",
  "brand": "HubSpot",
  "providers": {
    "chatgpt":    { "mentioned": true,  "rank": 1,    "context": "...", "citations": [{ "url": "https://...", "title": "..." }], "fan_out": [] },
    "claude":     { "mentioned": true,  "rank": 2,    "context": "...", "citations": [], "fan_out": [] },
    "gemini":     { "mentioned": false, "rank": null, "context": "",    "citations": [], "fan_out": [] },
    "perplexity": { "mentioned": true,  "rank": 3,    "context": "...", "citations": [{ "url": "https://...", "title": "..." }], "fan_out": [] }
  },
  "cost_credits": 150,
  "balance_credits": 150
}
```

### `get_check_result` — free

Collects a check that was still running. `check_mentions` waits up to 90 seconds (`wait_seconds`). Repeated and live checks can take longer; you then get `{"status": "running", "check_id": "chk_..."}`. Call `get_check_result(check_id)` until the result arrives. **Never run `check_mentions` again for the same question while it is running**: that starts and bills a new check.

## Authentication

Set `MENTIONSAPI_KEY` to your MentionsAPI key (format `lvk_live_...`). Free key with 300 credits at <https://mentionsapi.com/signup> — no card.

## Pricing

300 free credits on signup, no card. Then $5/month for 1,000 credits, or $54/year for 12,000, with top-up packs. Per-call cost is set by `mode` (see the list above). Failed calls are refunded.

## Errors

Every call returns a Python dict. On success it's the API response; on failure it has an `error` key:

- `{"error": "auth_required", ...}` — `MENTIONSAPI_KEY` not set (includes signup URL)
- `{"error": "auth_invalid", ...}` — key rejected; rotate at <https://mentionsapi.com/app/keys>
- `{"error": "insufficient_balance", ...}` — wallet empty; top up at <https://mentionsapi.com/app/billing>
- `{"error": "rate_limit_exceeded", ...}` — back off and retry
- `{"error": "feature_disabled", ...}` — that feature is switched off right now and nothing was charged; if you sent `include: ["sentiment"]`, retry without it
- `{"error": "mode_roadmap", ...}` — `deep`/`change_track` are on the roadmap; use a shippable mode

## API reference

- Endpoint reference: <https://mentionsapi.com/docs/api/check>
- OpenAPI spec: <https://mentionsapi.com/openapi.json>
- MCP server (alternative to this skill): `https://api.mentionsapi.com/mcp`, or run it locally with `npx @mentionsapi/mcp`

## Independence and trademarks

MentionsAPI is an independent service and is not affiliated with, endorsed by, or sponsored by OpenAI, Anthropic, Google, Microsoft, Perplexity, or xAI. All product names are the property of their respective owners.
