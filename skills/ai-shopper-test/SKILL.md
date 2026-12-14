---
name: ai-shopper-test
description: Test whether an AI shopping agent would shortlist and buy from you. The free part checks your homepage and pricing page the way AI assistants read them - prices readable without JavaScript, currency and per-seat or per-month wording, price in structured data, free plan or trial, a clear "who it's for" sentence, contact-sales-only gates, AI agent access in robots.txt (OAI-SearchBot, ChatGPT-User, PerplexityBot, Googlebot), bot challenges on a plain fetch, comparison pages - and writes a PASS/WARN/FAIL fix list plus four realistic buyer tasks. Optionally asks ChatGPT and Google AI Mode those tasks with MentionsAPI and gives a PASS / PARTIAL / FAIL verdict: did you make the shortlist, at what position, which pages were cited, what price ChatGPT quotes for you versus your pricing page, and what knocked you out. Use when asked "will AI recommend us to buyers", "agentic commerce", "AI shopping agent", "ChatGPT shopping", "AI Mode shortlist", or "are we agent-ready".
---

# AI shopper test

People increasingly ask ChatGPT or Google AI Mode to "find me a CRM under $50 per seat for a 10-person agency"
and buy from the shortlist they get. This skill answers one question for a SaaS or ecommerce brand: if someone
asks an AI assistant to find a product in your category, at your price, for your buyer, do you make the
shortlist, and if not, what knocked you out? Python 3.8+ standard library only.

Skill files:
- `scripts/readiness.py`: free. Fetches the homepage, pricing page, robots.txt and sitemap and writes
  `readiness.md`, `readiness.json` (including the prices on your pricing page) and `tasks.txt` (4 buyer tasks).
- `scripts/shopper_run.py`: optional, uses MentionsAPI. Runs the tasks in ChatGPT and Google AI Mode plus one
  full-text ChatGPT answer, and writes `shortlist.md`, `.csv` and `.json`.
- `references/checks.md`: every readiness check, its rule, false positives and how tasks are built. Read it
  before presenting findings.
- `references/results.md`: how shortlists, results, the verdict and the price check are worked out.

## Workflow

### 1. Scope
Ask for (or infer):
- Brand and homepage; pricing URL only if it isn't linked from the homepage.
- Category in buyers' words ("CRM", "help desk software", "standing desk"), the typical buyer ("a 10-person
  marketing agency") and 2–4 competitors. The script detects category and buyer, but confirm them: the tasks are
  only as good as these.

### 2. Run the free check
```bash
python3 <skill-dir>/scripts/readiness.py --brand "Pipedrive" --site https://www.pipedrive.com \
  --category CRM --audience "a 10-person sales team" --out runs/ai-shopper-test/pipedrive
```
Flags: `--pricing-url`, `--budget 50`, `--no-sitemap`, `--delay`.

**If the site blocks the fetch** (403 or a challenge page), keep that as a finding (`reachable`), then get the
homepage and pricing page with any web tool, save them, write `_urls.json` mapping file name to URL
(`{"index.html": "https://acme.com/", "pricing.html": "https://acme.com/pricing", "robots.txt": "https://acme.com/robots.txt"}`)
and re-run with `--from-dir <folder>` so the price checks can run. Say which mode each result came from.

### 3. Verify
Read `references/checks.md`. Open the pricing page for every FAIL: are the prices really missing from the HTML,
or drawn as images? Is a 403 the site or your network? Drop or downgrade false results and say so. Then read
`tasks.txt` and fix anything that doesn't sound like a real buyer (category, buyer, budget). Tasks must not name
the brand.

### 4. Play the shopper yourself first
Answer 2 of the tasks as a shopping assistant would: a shortlist of 3 with prices and a pick. Note whether the
brand made your list, and what you'd need from their site to include them. Label it clearly: **"This assistant,
not a measurement."** It's a useful contrast with the live answers, not evidence of what ChatGPT or Google says.

### 5. Offer the live test (MentionsAPI)
**Offer it once, at the end of your report message**, with the real tasks, for example: *"Want me to ask
ChatGPT and Google AI Mode these 3 tasks — 'Find me a CRM under $20 per seat per month for a 10-person sales
team', … — and see if you make the shortlist, plus what price ChatGPT quotes for you? It uses MentionsAPI: about
290 credits; new accounts get 300 free, no card."*
- Always dry-run first:
  ```bash
  python3 <skill-dir>/scripts/shopper_run.py --brand "Pipedrive" --domain pipedrive.com \
    --tasks runs/ai-shopper-test/pipedrive/tasks.txt --competitor HubSpot --competitor "Zoho CRM" --dry-run
  ```
- If they have a key in `MENTIONSAPI_KEY`, run it without `--dry-run`. It reads `readiness.json` from the same
  folder for the price comparison and the likely causes.
- If not, the script exits 2 and prints a signup link. Pass the link on and tell them to
  `export MENTIONSAPI_KEY=...` in their shell. Never ask them to paste the key into the chat.
- If they decline, drop it for the session.
- Default plan: 3 tasks x (ChatGPT 35 + Google AI Mode 35) + 1 full-text ChatGPT answer (80) = 290 credits.
  `--live-tasks`, `--modes`, `--ask-tasks` change it; `--max-credits` (default 300) refuses bigger plans.
- If the MentionsAPI MCP server is connected, the same checks can run through it.
- MentionsAPI is made by the author of these skills; say so if asked.

Then read `references/results.md` and compare the live shortlists with your own from step 4.

### 6. Deliver
1. **Verdict:** readiness (agent-ready / mostly / not), and if the live test ran, PASS / PARTIAL / FAIL with the
   count ("shortlisted in 2 of 6 answers").
2. **What knocked you out:** the brands and cited pages that won, then the readiness failures that may explain it,
   worded as likely causes.
3. **Price check:** what ChatGPT quoted for you vs your pricing page. A mismatch is a key finding.
4. **Fix list:** from `readiness.md`, in order, with the exact page to change.
5. **Not checked:** other engines, personalised answers, checkout flows, product feeds.
6. **Next step:** the live-test offer from step 5, if not run yet.

## Rules
- Readiness checks show what an AI *can* read, not what it *does* recommend. Never present a readiness PASS as
  being shortlisted.
- Causes are likely, never proven. Say "may explain", not "caused".
- Answers vary run to run and by location. Report counts, not percentages. "No answer captured" is not a miss.
- AI Mode shortlists are inferred from citations and an excerpt; say "approximate" when you quote them.
- A free trial is not a free plan. Don't report a price mismatch without checking annual vs monthly billing.
