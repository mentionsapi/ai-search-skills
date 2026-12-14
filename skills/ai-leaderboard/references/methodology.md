# Methodology

What the leaderboard measures, how, and what not to claim. The page's own Methodology section says
the same in shorter form.

## One run

`collect.py` asks each prompt in `board.json` (default 5) once on two surfaces:

| Surface | Credits | Signal it gives |
|---|---|---|
| ChatGPT (live) | 35 | `brand_entities`: the brands ChatGPT named, in answer order. Order = position (1 = named first). This is the main ranking signal and the only source of average position. |
| Google AI Overview | 15 | Brands found in the titles and domains of the sources the AI Overview cites, including Google's product cards. Only names already known are matched: brands in `board.json` plus brands ChatGPT named anywhere in the same run. Appearances only, no position. |

Default cost: 5 x (35 + 15) = 250 credits per run.

## The numbers

- **Answer**: one prompt on one surface that returned an answer. 5 prompts x 2 surfaces = up to 10.
- **Share of answers**: answers that name the brand / answers captured this run.
- **Average position**: mean ChatGPT position over the answers where ChatGPT named the brand.
  Blank when only Google's sources showed it.
- **Rank**: share of answers (high first), then average position (low first), then name.
- **Seen on**: which surfaces showed the brand this run.
- **Trend** (once history.json has 2+ runs): share of answers over the last 12 runs.

Name variants are merged by a key that ignores case, punctuation and trailing generic words
("HubSpot CRM" = "HubSpot", "Monday.com" = "monday"). The display name comes from `board.json` when
the brand is tracked, otherwise from the first spelling seen. Distinct products of one company stay
separate ("Zoho CRM" and "Zoho Bigin").

Domain matching: a tracked brand with a `domain` matches that site and its subdomains. Otherwise the
cited site's name is compared with the brand key after stripping get/try/use prefixes and app/hq/io
suffixes (postmarkapp.com = Postmark, aws.amazon.com = Amazon SES).

## Missing data

- A surface that fails (`errors: {"ai_overview": {"error": "upstream_unavailable"}}`) is refunded by
  MentionsAPI, shown as "No answer captured this run", and left out of the denominator. It is never
  counted as "not recommended".
- `surface_present: false` means Google showed no AI Overview for that prompt. It is reported
  separately and is not an answer.
- If a run captures no answers at all, `collect.py` exits 1 and leaves the previous data and page in
  place, so the scheduled workflow never publishes an empty board.
- A run that stopped early (out of credits) still publishes what it captured; the history entry is
  marked `"partial": true`.

## Limits to state when presenting results

- AI answers vary run to run, by location, by account and over time. One run is a sample. The trend
  line is more reliable than any single week.
- Google's full AI Overview text is not captured. A brand named only in the body of an AI Overview,
  and not in its cited sources, is missed. Google's column therefore under-counts.
- Common-word brand names ("Wave", "Notion", "Close") can match citation titles by accident. If one
  looks too high on Google's side, open `leaderboard.json` and check the cited domains for that prompt.
- The board ranks how often AI assistants name a brand for these prompts. It is not a quality rating,
  a market-share figure or a recommendation.
- Five prompts are a narrow slice of a category. Changing the prompts changes the ranking; keep them
  stable once the page is public so the trend means something.

## Files

- `leaderboard.json`: this run. `brands[]` (rank, name, answers, answer_share, prompts, avg_position,
  surfaces), `prompts[]` with per-surface status, brands and cited domains, plus counts.
- `history.json`: one entry per run date: `{date, answers, partial, brands: {name: {share, rank,
  avg_position}}}`. A re-run on the same date replaces that date's entry.
- `leaderboard.csv`, `report.md`: the same table for spreadsheets and for the chat summary.
- `site/index.html`: the page, with copies of the two JSON files for download.
- `mentionsapi_raw.json`: raw responses of the last run (git-ignored in the generated project).
