---
name: check-my-brand
description: Checks whether a brand is named, ranked and cited in live AI answers (ChatGPT, Gemini, Perplexity, Google AI Overviews, Google AI Mode, Copilot, Claude, Grok) for a question its buyers ask. Use when the user asks if a brand shows up in ChatGPT or another AI engine, what AI recommends for a question, or whether AI answers cite their site. Not for general talk about AI search with no brand to check.
---

# Check my brand

One question, one brand, a verdict per engine. Uses the MentionsAPI connector. If its tools are missing,
tell the user to connect MentionsAPI under Connectors (in Claude Code, `/mcp`), and stop. Never estimate a result from
your own knowledge and present it as a check.

## Steps

1. **Settle the question.** Use the user's own words if they gave a question. If not, propose three that a
   buyer would type, without the brand name in them, and let the user choose. Ask for the website if you
   don't have it: passing it as `domain` costs nothing and shows whether the site is cited.
2. **Pick the mode** that answers what they asked:

   | They want | `mode` | Credits |
   |---|---|---|
   | The full picture | `all_live` (six engines; no Claude or Grok) | 165 |
   | ChatGPT, Claude, Gemini and Perplexity | `quick` | 150 |
   | One engine | `ai_overview`, `bing_copilot` | 15 |
   | One engine | `chatgpt_live`, `gemini_live`, `ai_mode`, `grok_live` | 35 |
   | One engine | `perplexity_live` | 85 |

3. **State the cost and get a yes**, unless the user already agreed to it. `mentions_balance` is free.
4. **Run `mentions_check`** once, with `include: ["sentiment"]` (no extra cost) to get the other brands named.
   If it returns `status: running`, call `mentions_check_result` with the `check_id` until it finishes. Never
   run the same check again while it is running: that is a second charge.
5. **Answer.**
   - One line first: "Named by 3 of the 5 engines that answered, first on Gemini."
   - A table: engine, named, position, your site cited.
   - Who is named instead, where the brand is missing, and the pages those answers cite.
   - One suggestion for what to do next.

For "has this changed?", read `mentions_check_history` (free) before running anything new.

## Rules

- An engine that failed, or has `surface_present: false` (it showed no AI answer), is "no answer". Leave it out of the count; never call it "not named".
- Position is the order the answer presents brands, not proof of a recommendation.
- One check is a snapshot. For a decision, offer `runs: 3`, and say it costs three times as much.
- Report costs in credits.
