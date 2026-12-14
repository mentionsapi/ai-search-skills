# Reading recon and re-check results

## The three surfaces

| Surface | Mode | Credits | What you get |
|---|---|---|---|
| Google AI Overview | `ai_overview` | 15 | Cited links in the AI box on the results page |
| Google AI Mode | `ai_mode` | 35 | Cited links in Google's conversational AI search |
| ChatGPT | `chatgpt_live` | 35 | Cited links, plus `retrieved`: every page ChatGPT opened while searching, with `cited: true/false` |

Recon = 85 credits, re-check = 85 credits, 170 for the full loop (new accounts get 300 free).

## Statuses

- **answered**: the surface returned an answer; its citations are listed.
- **no AI answer** (`surface_present: false`): Google showed no AI answer for this question. Not the same
  as "not cited". Try a longer, more specific phrasing.
- **failed / no data**: the surface returned nothing this time (for example `upstream_unavailable`).
  It's refunded and counted neither as cited nor as not cited. Re-run later.

## "Found but not cited"

Only ChatGPT exposes this. A page ChatGPT opened while searching but didn't cite was a candidate that
lost. If it's the user's page, they are close: the page is being found, so on-page changes (a direct
answer, specific facts, current date) are the most likely lever. If the user's page isn't in the list at
all, the problem may be discoverability first (indexing, links, the page not matching the query).

## Picking the page to beat

recon.py picks the page cited on the most surfaces, with Google AI Overview breaking ties, then position.
Video pages are skipped (a page can't be compared with a video). If the pick is a forum thread or a
giant brand's homepage, choose the next on-topic article instead and pass it as `--cited`.

## Re-checks

- Wait at least 7 days after publishing. recheck.py refuses earlier runs unless `--force`.
- AI answers vary run to run, even minutes apart, and by region and user. One re-check is a signal, not
  proof. Re-check twice (a few days apart); a result that holds both times is worth acting on.
- Re-checks always call the API fresh and use the baseline's region so the comparison is like for like.
- Verdicts per surface: won, kept, lost, close, still not cited, no AI answer, no data, and
  "cited now / not cited (no baseline)" when the surface failed on the baseline date.
- A change can come from something other than the rewrite (an engine update, a competitor's edit). Say
  so when reporting a win or a loss.
