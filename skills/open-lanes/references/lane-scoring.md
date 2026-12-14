# Lane scoring

How `map_problems.py` scores questions and how `lanes.py` scores lanes. Read this before you present
results, and quote the reasons, not just the number.

## Question specificity (map_problems.py, 0-10)

Specific questions separate engines best. Generic head terms ("best CRM") are usually owned by the
category leader; narrow, problem-led questions are where answers disagree.

| Signal | Points |
|---|---|
| 6-14 words | +3 (4-5 or 15-18 words: +1) |
| Names the audience ("freelancers", "designers") | +2 |
| Has a constraint ("free", "under $", "without", "per seat", "instead of", "in two currencies") | +2 |
| States a problem passed with `--problem` | +2 |
| Names a competitor | +1 |
| Generic modifier ("for beginners", "for a small team") | -1 |

`questions.txt` takes the best question from each intent in turn (best-for, alternatives-to,
how-to-solve, cheapest, vs, for-audience), so the live check covers different kinds of demand. The head
question ("best <category> for <audience>") always goes in first as a baseline: it shows what an owned
lane looks like in this market.

Templates can't know a market. Before the live check, rewrite weak questions and add the ones only a
practitioner would ask (a workflow, an integration, a compliance need, a price point).

## Lane score (lanes.py, 0-100, higher = more room)

| Signal | Max | How it's measured |
|---|---|---|
| Engines disagree | 35 | 35 x (1 - overlap). Overlap is the Jaccard index of the brand sets from ChatGPT and from Google's AI Overview sources, with fuzzy name matching ("Amazon SES" ~ aws.amazon.com). Google showing no AI answer gives the full 35. |
| No clear winner | 25 | ChatGPT's first-named tool vs the first brand in Google's sources. Same brand: 0 (that brand owns the lane). ChatGPT's leader appears in Google's sources but not first: 12. Absent: 25. No Google AI answer: 25. |
| Weak sources | 25 | 25 x share of weak sources among all cited URLs (both engines). Needs 3+ citations. |
| Thin answer | 15 | ChatGPT names no tool: 15. One or two tools: 8. Three or more: 0. |

Signals that can't be measured are left out and the score is scaled to the measurable points
(`measured_points`). Reasons: a surface failed (refunded, reported as "no answer captured"), ChatGPT
named nothing that could be compared, or Google's sources showed no recognisable brand.

Verdicts:
- **open lane**: 60+
- **contested**: 35-59
- **owned**: under 35 and one brand leads on both engines (the `owner`)
- **crowded**: under 35, several strong brands, no single owner
- **unclear**: fewer than 50 points measurable (usually one surface failed). Re-run that question.
- **no data**: nothing captured

The thresholds are judgement calls for ranking questions within one run, not a market-size estimate.

## Source classes

Every cited URL gets one class from its host, path and title:

| Class | Rule | Weak? |
|---|---|---|
| ugc | Reddit, Quora, YouTube, X, Facebook, LinkedIn, Medium, Substack, dev.to, Stack Overflow, Hacker News, Indie Hackers; any `forum.`, `community.`, `/forum/`, `/threads/` | yes |
| listicle_old | Title or path has best / top N / vs / alternatives / compared / review, and the newest year in it is 2+ years before today | yes |
| listicle | Same patterns, recent or no year | no |
| directory | G2, Capterra, GetApp, Software Advice, TrustRadius, Trustpilot, Product Hunt, AlternativeTo and similar | no |
| vendor | Root, pricing, features, product, docs, integrations pages (a locale prefix like `/en-us/` is ignored) | no |
| other | Everything else (guides, news, editorial) | no |

Why UGC and old listicles count as weak: when the engines lean on forum threads and stale "top 10"
posts, nobody has published a clear, current answer to that question. That is the gap a new product
(and a good page about it) can fill.

Known false positives:
- A vendor's own `/blog/best-x` post is classed as a listicle, not vendor.
- A brand whose name is a common word ("Wave", "Notion") can match citation titles by accident. Check
  the cited title before claiming the brand appears in Google's sources.
- `domain_key` strips get/try/use prefixes and app/hq/io suffixes (getharvest.com -> harvest,
  postmarkapp.com -> postmark). Unusual domains may not map to their brand.
- An unknown vendor's own site is listed under its domain name ("Brevo" from brevo.com).

## What the AI Overview signal can and can't see

MentionsAPI returns Google's AI Overview citations (URL and title) and a ~250-character excerpt
around the tracked brand. It does not return the whole AI Overview text. So "brands in Google's
sources" means brands in cited titles, cited vendor domains, Google's product cards and that excerpt.
A brand named only in the body of the AI Overview is missed. Say this when it matters (for example,
when Google's sources show no brands at all).

ChatGPT's `brand_entities` list is the cleanest signal: the tools it named, in answer order.

## Reading across runs

AI answers vary run to run, and Google shows an AI Overview for some queries only some of the time.
One run is a sample. Before telling someone to build for a lane, re-run the open questions (the cache
is keyed on the exact request, so use `--no-cache`) a week or more later, and check demand separately.
