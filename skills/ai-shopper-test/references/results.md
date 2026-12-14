# Reading shopper_run.py results

## Surfaces

| Surface | MentionsAPI call | Shortlist comes from | Mention result comes from |
|---|---|---|---|
| ChatGPT | `/v1/check` `chatgpt_live`, 35 credits | `brand_entities`: the brands it named, in answer order | Your position in that list, or the API's `mentioned` flag |
| Google AI Mode | `/v1/check` `ai_mode`, 35 credits | Approximate: brand names found in the ~250-character excerpt, in cited page titles, and vendor domains of cited pricing/product pages. AI Mode returns no brand list. | The API's `mentioned` flag and `rank` only (never the inferred list) |
| ChatGPT full answer | `/v1/ask` `openai` with web search, about 80 credits, first task only | Brand names in the full text, plus names in numbered/bold list items | Position in the text; also the prices quoted for you |

## Result per answer

- **shortlisted:** named as an option.
- **mentioned in passing:** named next to words like "integrates with", "alternative to", "switch from",
  "migrate", "compared to". Example from real data: an AI Mode answer named HubSpot only as an integration.
- **mentioned late (rank N):** named beyond rank 10 of the brands in the answer.
- **cited but not named:** your page was a source but your brand wasn't in the answer text the API scored.
- **not mentioned**, or **no answer captured** (the surface failed or showed no AI answer; refunded; never
  counted as a miss).

## Verdict

Over the answers captured (failed surfaces excluded): **PASS** shortlisted in more than half, **PARTIAL** at
least once, **FAIL** never, **INCONCLUSIVE** if nothing was captured.

## What knocked you out

- Brands: the first 3 names in each answer where you weren't shortlisted, counted.
- Pages: what those answers cited (your own pages excluded).
- Likely causes: readiness FAILs (and the WARNs that matter for shopping: comparison pages, audience sentence,
  structured price, free plan when the tasks ask for one). Always worded as possible causes, never proven ones.

## Price check

Prices are taken from the lines of the full answer that talk about you: from the line naming you until a heading
or list item names another brand. Amounts that just repeat the task's budget are ignored. Each quoted amount is
compared with the amounts read from your pricing page (`readiness.json`), within 1%. A quoted price not on your
page is a mismatch. Usual innocent causes: annual vs monthly billing, regional prices, a plan you retired. Stale
prices usually come from third-party review and pricing pages; the cited pages show which.
Free plan vs free trial are kept apart: "no free plan" doesn't conflict with a site that offers a free trial.

## How to talk about it

Small sample: say "2 of 6 answers", not "33%". Answers vary by run, location and account. ChatGPT and AI Mode
behave differently; report them separately where they disagree.
