---
name: mentions-full
version: 1.3.0
description: Complete AI brand-visibility toolkit via MentionsAPI.com. Check mentions, ranks and citations across ChatGPT, Claude, Gemini, Perplexity, Google AI Overviews/AI Mode, Microsoft Copilot and Grok; read past results; discover queries to track; compare brands; measure share of voice and visibility trends; and watch for changes over time.
license: MIT-0
author: MentionsAPI
homepage: https://mentionsapi.com
repository: https://github.com/mentionsapi/ai-search-skills
tags:
  - mentionsapi
  - geo
  - generative-engine-optimization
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

# mentions-full

Complete AI brand-visibility toolkit via MentionsAPI.com. Use when the user **explicitly asks** whether a brand appears in AI answers, what to track, how it compares to a competitor, or to monitor it over time — across ChatGPT, Claude, Gemini, Perplexity, Google AI Overviews, Google AI Mode, Microsoft Copilot, and Grok.

## When to use this skill

Each tool call consumes MentionsAPI credits, so this skill activates only when the request is genuinely about measuring AI visibility — not when a brand name or query merely appears in passing.

**DO use when the user:**

- Asks whether a brand is mentioned/ranked/cited for a question → `check_mentions`
- Asks which queries to track for a brand's AI visibility → `discover_queries`
- Asks how a brand compares to a competitor in AI answers → `compare_mentions`
- Asks how a brand did before, or what changed since the last check → `check_history` (free)
- Asks for market share of AI mentions, top competitors, most-cited pages or a trend over months → `share_of_voice`, `visibility`
- Asks to see, pause or resume a watch → `list_watches`, `watch_runs`, `update_watch` (free)
- Asks to be alerted when a brand's mentions, rank, or citations change → `watch_brand`

**Do NOT use when:**

- A brand or query appears incidentally (email signatures, unrelated docs, news)
- The user is discussing GEO/AI search abstractly without a specific brand + query
- The user has not signaled they want a visibility lookup

When intent is ambiguous, confirm the brand and query before calling — these tools cost credits.

## Tools

### `check_mentions` — from 15 credits
Check whether `brand` is mentioned, where it ranks, and what got cited for `query`. Args: `query` (required), `brand` (required), `mode` (default `quick`), `providers` (mode:quick only), `runs` (1–7, each run costs the price of the mode), `region` (two-letter country code), `domain` (the brand's website: adds `cited` and `cited_urls` per engine), `include` (any of `raw`, `sentiment`, `branding`), `city` and `models` (mode:quick only). `domain` and `include` cost nothing extra.

Modes (credits): `ai_overview` 15 · `bing_copilot` 15 · `chatgpt_live` 35 · `gemini_live` 35 · `ai_mode` 35 · `grok_live` 35 · `perplexity_live` 85 (citations + fan-out) · `quick` 150 (ChatGPT and Gemini as people see them in the apps, Claude and Perplexity through their APIs) · `all_live` 165 (six live surfaces in one call; Grok is its own mode).

Returns per-surface `{mentioned, rank, context, citations[], fan_out[]}` plus `cost_credits` (what the call cost) and `balance_credits` (what is left). With `runs` of 2 or more it adds `summary` (per engine: `named` of `answered` runs, `mention_rate`, best, worst and median rank) and `results` (every run). Report the rate, not just one run.

### `get_check_result` — free

Collects a check that was still running. `check_mentions` waits up to 90 seconds (`wait_seconds`). Repeated and live checks can take longer; you then get `{"status": "running", "check_id": "chk_..."}`. Call `get_check_result(check_id)` until the result arrives. **Never run `check_mentions` again for the same question while it is running**: that starts and bills a new check.

### `check_history` — free
Every past check and watch run of one question about one brand, newest first. Args: `brand` and `query` (required, must match what was checked), `date_from`, `date_to` (YYYY-MM-DD), `limit` (1–50), `cursor`. Look here before paying for a new check when the user asks about the past. Free accounts keep 30 days; paid accounts keep results while subscribed.

### `discover_queries` — 165 credits
Suggest ~50 queries worth tracking for `brand`, spanning informational, commercial, comparison and transactional intents. Args: `brand` (required), `industry`, `count` (1–100, default 50).

### `compare_mentions` — 500 credits
Compute the delta between two brands (same query) or two queries (same brand). Args: `query_a` (required), `brand_a` (required), and one of `brand_b` (a competitor, same query) or `query_b` (a second phrasing, same brand). A flat 500 credits; a comparison has no `mode`.

### `share_of_voice` — 350 credits (Beta)
How often ChatGPT and Google AI Overviews mention each of 1–5 brands, each one's share of the mentions counted for those brands (not of the whole market), and the top cited domains for the first brand. Args: `brands` (required), `region`, `window` (`30d` | `90d`). English-language answers only; ChatGPT data covers the US only.

### `visibility` — 300 credits (`trend` 350)
Reports over a dataset of real ChatGPT and Google AI Overview answers. The questions are the dataset's, not yours: use `check_mentions` to ask your own. Args: `report` (required), `brand` (a name, or a bare domain to match answers that cite it) or `targets`, `platform` (`chatgpt` | `google`, default both), `region`, plus:

| `report` | What it returns | Extra args |
|---|---|---|
| `history` | Mentions and AI search volume per month, from 2025-08-01 | `date_from`, `date_to` |
| `trend` | Change per period, with new and lost mentions | `date_from`, `date_to` (both required), `interval` (`day`, `week`, `month`, `year`) |
| `top-brands` | Brands named most in matching answers | `window`, `limit` |
| `top-categories` | Brand categories named most | `window`, `limit` |
| `top-pages` | Pages cited most | `window`, `limit`, `links` (`cited`, `retrieved`) |
| `top-domains` | Domains cited most | `window`, `limit`, `links` |
| `answers` | The matching answers themselves | `window`, `limit` (up to 50), `sort`, `cursor` |

### `watch_brand` — billed per scheduled run
Create a persistent monitor that calls an HMAC-signed webhook when mentions, rank, or citations change. Args: `query` (required), `brand` (required), `webhook_url` (required), `webhook_secret` (required, ≥16 chars), `mode` (default `quick`), `interval` (`hourly` | `daily` | `weekly`, default `daily`), `trigger_on` (subset of `mention_added`, `mention_removed`, `rank_changed`, `citation_changed`, `sentiment_changed`, `domain_cited_changed`; default the first four), `region`, `domain`, `webhook_on` (`change` | `every_run`, default `change`). If the call fails with `network`, check `list_watches` before trying again, so you don't create it twice. You must host the webhook endpoint; billing is per scheduled run.

### `list_watches`, `watch_runs`, `update_watch`, `get_balance` — free
`list_watches()` returns your watches. `watch_runs(watch_id)` returns what each run found and what changed. `update_watch(watch_id, status=..., webhook_on=...)` pauses (`paused`) or resumes (`active`) a watch, or changes when it calls the webhook; a resumed watch bills per run again. `get_balance()` returns the credits left: call it before a large job.

**Security — read before using `watch_brand`:** the webhook receives your brand-visibility data (sensitive competitive intelligence). Use an **HTTPS** endpoint you control and never point it at a third party you don't trust. Every delivery is HMAC-signed with `webhook_secret` — **verify that signature on every request** and reject unsigned, altered, or replayed deliveries (check the timestamp/nonce). Treat `webhook_secret` like a password: ≥16 characters, stored securely, rotated if leaked.

## Authentication

Set `MENTIONSAPI_KEY` to your MentionsAPI key. Keys are `lvk_live_...` strings.

```bash
export MENTIONSAPI_KEY="lvk_live_..."
```

Get a free key with 300 credits at <https://mentionsapi.com/signup> — no card required.

## Pricing

- **300 free credits on signup** — no card required
- **$5/month** for 1,000 credits, or **$54/year** for 12,000, plus top-up packs
- Per-call cost (credits): `check` from 15 (by mode) · `discover` 165 · `compare` 500 · `share_of_voice` 350 · `visibility` 300 (`trend` 350) · `watch` billed per scheduled run
- Free: `get_check_result`, `check_history`, `list_watches`, `watch_runs`, `update_watch`, `get_balance`

Failed calls are refunded.

## Errors

All functions return a Python dict. On success it's the API response; on failure it has an `error` key:

- `{"error": "auth_required", ...}` — `MENTIONSAPI_KEY` not set (includes `signup_url`)
- `{"error": "auth_invalid", ...}` — key rejected; rotate at `/app/keys`
- `{"error": "insufficient_balance", ...}` — wallet empty; includes `top_up_url`
- `{"error": "rate_limit_exceeded", ...}` — back off and retry
- `{"error": "feature_disabled", ...}` — that feature is switched off right now and nothing was charged; if you sent `include: ["sentiment"]`, retry without it
- `{"error": "mode_roadmap", ...}` — `deep`/`change_track` not yet shipped; use a shippable mode
- `{"error": "network" | "HTTP <code>" | "unexpected", ...}` — transport / other failures

## API reference

- Endpoint reference: <https://mentionsapi.com/docs/api/check>
- OpenAPI spec: <https://mentionsapi.com/openapi.json>
- Recipes: <https://mentionsapi.com/docs/recipes>
- MCP server (alternative to this skill): `https://api.mentionsapi.com/mcp`, or run it locally with `npx @mentionsapi/mcp`

## Independence and trademarks

MentionsAPI is an independent service and is not affiliated with, endorsed by, or sponsored by OpenAI, Anthropic, Google, Microsoft, Perplexity, or xAI. "ChatGPT" is a trademark of OpenAI; "Claude" of Anthropic; "Gemini" and "AI Overviews" of Google; "Copilot" of Microsoft; "Perplexity" of Perplexity AI; "Grok" of xAI. All product names are the property of their respective owners.
