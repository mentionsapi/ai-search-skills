# How harvest_questions.py picks questions

## Where candidates come from

| Kind | Source | Score adjustment |
|---|---|---|
| `title` | `<title>`, with the site name after `|`, `-`, `–` or `—` removed | +10 |
| `h1`, `h2`, `h3` | Headings | +10, +5, 0 |
| `faq` | `FAQPage` / `QAPage` JSON-LD `mainEntity[].name` | +10 |
| `faq-ui` | `<summary>` and `<dt>` (FAQ toggles, accordions) | +5 |
| `text` | Sentences in the visible text that end in `?` and start with a question word ("People also ask"-style phrasing) | -10, and -25 more for prose openers ("Do they ...", "Can you ...") |
| `yours` | Lines from `--questions` (e.g. Search Console queries) | +20 |
| `topic-template` | Generic templates built from `--topic` ("how to choose X") | -10 |

## Searchable-question score (0-100)

- +40 when it starts with how, what, why, which, when, where, who, can, is, are, should, do, does, will,
  could, would (+35 for "best"); +15 for "top N" or "10 best ..." phrasing.
- +30 for a comparison ("X vs Y") that doesn't already start with a question word (+10 if it does).
- +15 when it ends in `?`.
- Length: 6-16 words +25, 4-5 words +10, 17-25 words +5, over 25 words -20.
- Fewer than three topic words (after removing stop words): -15 for two, -30 for one or none.
- -25 when it only makes sense on the page ("Can I cancel this?", "How is this different?", "What does the traffic checker show?") or leans on a pronoun (they, he, she).
- -20 for calls to action (buy now, sign up, download, free trial).
- +10 when it shares a word with `--topic`.
- 0 (dropped) for navigation and boilerplate ("Contact us", "Conclusion", "Table of contents") and for
  rhetorical questions ("Do you want to go viral?", "Ready to start?").

50+ counts as a real question for the section map; 60+ is "strong". Near-duplicates (65%+ shared topic
words, or one's words all contained in the other's) are clustered; the cluster keeps the best-scoring
wording and gains up to +10 when the question appears on several pages.

## Choosing the top 15

The top list takes the highest scores but, on a first pass, at most 4 per section and 2 per page, so one
long FAQ page doesn't fill the list. Remaining slots are then filled by score.

## Gaps

A gap is a section (first URL folder) with 2+ pages and no question scoring 50+. Those topics exist on
the site but nothing is phrased the way people ask, which is the shape AI answers are built around.

## Known limits

- Client-side rendered pages have almost no text in raw HTML. They are flagged; re-run with rendered HTML
  via `--from-dir`.
- The score measures phrasing, not search demand. Search Console queries (via `--questions`) are better
  evidence of demand than anything on the page.
- Page-specific questions sometimes slip through ("How accurate is the data?"). Drop them before
  spending credits.
