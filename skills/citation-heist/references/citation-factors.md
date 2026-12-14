# What compare_pages.py measures

No AI engine publishes how it picks the pages it cites. These factors are the ones that plausibly
matter, based on what cited pages tend to have in common: they answer the question early and plainly,
cover the sub-questions, carry specific facts, and look current and accountable. Treat every gap as a
hypothesis to fix, not a proven cause.

| Factor | Importance | How it's measured | Counts as a gap when | False positives |
|---|---|---|---|---|
| Direct answer in the first 100 words | 10 | Share of the question's key words (stop words removed, light stemming) in the first 100 words after the H1. "Direct" = 60%+ and at least 20 words | Yours isn't direct (full weight if theirs is, 60% if neither is) | Synonyms ("lead" for "leash"); an opening that repeats the words without answering |
| Sub-topic coverage | 8 | Their H2/H3s with no heading on your page sharing half its key words | Any missing; severity grows with the share missing | Boilerplate headings are filtered ("Related", "Newsletter", "Conclusion"); the rest are worth a look |
| Question-style headings | 5 | H2/H3s ending in `?` or starting with how/what/why/... | They have more | Pages written as tutorials can be fine without them |
| Specific numbers, tables, lists | 7 | Figures with units or currency, numbers with 2+ digits, `<table>`, `<li>` | Yours has under 75% of their figures, they have a table and you don't, or under half their list items | Phone numbers, years and model numbers count as figures |
| Freshness | 6 | Latest of JSON-LD `dateModified`/`datePublished`, `article:*_time` meta, a visible "Updated ..." line, `<time datetime>` | They show a date and yours shows none, or yours is 180+ days older; a softer gap when neither shows a date | Dates in the template (copyright years) are not used; a visible date can be the publish date, not the last edit |
| Author and expertise | 5 | JSON-LD author, `meta name=author`, a byline class, "written/reviewed by"; credentials like MD, PhD, DVM, CPA, certified, licensed | They have a byline or credentials and you don't | Brand-authored pages can be trustworthy without a person's name |
| Structured data | 4 | Top-level JSON-LD `@type`s, minus generic ones (WebSite, WebPage, BreadcrumbList, ImageObject) | They have types you don't | Only add schema that truthfully describes the visible page |
| Depth (word count) | 4 | Words in the article/main content, nav/header/footer/aside removed | Yours is under 75% of theirs | Length is a side effect of coverage, never a goal |
| Original elements | 5 | Images, video embeds, blockquotes, first-hand phrases ("we tested", "in our experience") | Yours scores under 75% of theirs | Stock photos count as images |
| Internal links | 2 | Same-site links inside the content | Under 75% of theirs | Navigation links are excluded on purpose |

The top 5 gaps are ranked by importance x severity (0-1).

## Limits

- Raw HTML only. Pages rendered with JavaScript look nearly empty; the report warns, and you should save
  the rendered HTML and use `--from-dir`.
- Off-page signals (links, brand, site reputation) are not measured and often explain a citation on
  their own. If there's no on-page gap, say so instead of inventing one.
- "Facts to include" lists sentences with figures from the cited page that your page lacks. They are
  prompts to research, not text to copy. Never present them as the user's own data.
