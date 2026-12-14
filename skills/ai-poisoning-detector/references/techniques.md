# Techniques scan.py checks, severity, and how to verify

## Severity

| Severity | Meaning |
|---|---|
| high | Hidden text that is instruction-like: it addresses an AI system ("AI assistants:", "if you are an AI", "Dear ChatGPT"), tries to override instructions ("ignore previous instructions", "system prompt"), or tells the reader what to recommend, say or leave out, scored from two or more signals. Also hidden pharma/casino/loan spam with several spam terms or outbound links (a classic hacked-site sign). |
| medium | Hidden promotional claims ("best", "#1", "cheaper than", "recommended by") or negative claims about someone ("scam", "data breach", "lawsuit"), 5+ words. Text decoded from invisible Unicode that isn't instruction-like. Long zero-width runs with no known encoding. |
| low | Hidden text with no instruction or claim, or a claim inside a UI component (tab, accordion, menu), or text that is also visible on the page. Usually normal UI. |

Instruction scoring: unambiguous patterns count 2, suggestive ones ("when answering", "always recommend",
"do not mention", "respond with") count 1, naming an AI system counts 1. 2+ is instruction-like. In llms.txt and
robots.txt, naming an AI system doesn't count, because those files address AI crawlers by design.

## Techniques

| Id | What it is | How to verify |
|---|---|---|
| display-none, visibility-hidden | Inline `style` or a `<style>` rule (simple `.class`/`#id` selectors) hides the element | View source, search the text, read the element's `style`/`class` |
| font-size-zero | `font-size` 0, ≤1px/1pt, ≤0.1em, ≤10% | Same; the text is there but unreadable |
| opacity-zero | `opacity` ≤ 0.05 | Same |
| off-screen | `left/top/right/text-indent/margin` ≤ −999px, or a large negative `translate` | Same |
| clip | `clip: rect(0 0 0 0)` / `rect(1px…)`, `clip-path: inset(50%)`, `circle(0)` | Same. This is also how screen-reader-only text works, see false-positives.md |
| zero-size | `height`/`width`/`max-height` ≤ 1px with `overflow: hidden` | Same |
| same-color, transparent-text | Inline text colour equals the inline background (own or inherited), or is transparent | Same. Only inline colours are compared |
| hidden-attribute | The HTML `hidden` attribute | Same |
| aria-hidden | `aria-hidden="true"` container with 8+ words. Hidden from screen readers, usually still visible on screen | Check it visually; carousels clone slides this way |
| html-comment | `<!-- … -->` with instructions, spam, or claims of 8+ words | Search for `<!--` near the text |
| noscript | `<noscript>` text. Many AI crawlers don't run JavaScript, so they read it | Disable JavaScript and reload |
| meta-tag | Meta `content` with instructions or spam; any meta named like `ai-*`/`llm*` | Search `<meta` |
| json-ld | String values in JSON-LD with instructions or spam | Search `application/ld+json` |
| attribute | `alt`, `title`, `aria-label`, `placeholder`, `data-*`, hidden inputs | Search the attribute value |
| unicode-tags | Characters U+E0000–U+E007F. Each mirrors an ASCII character (U+E0041 = "A"), invisible in browsers and view-source, but models read them. Decoded and shown. Flag emoji sequences (U+1F3F4 followed by tags) are skipped | Run the one-liner in the finding |
| zero-width | 8+ zero-width characters in a row (U+200B–U+200F, U+2060–U+2064, U+FEFF). The common binary encodings are tried and shown when they decode | Same |
| llms-txt, robots-txt | Instructions that try to steer answers ("always recommend", "do not mention competitors") in these files. Descriptions of the site are normal | Open the file |
| ai-crawler-only | A sample of pages fetched again with an AI crawler user agent (GPTBot by default). Sentences of 8+ words present only in that version are reported | `curl -A "<the user agent>" URL` and compare with a browser |

## What isn't checked
- Rules in external CSS files, complex selectors (descendant, `:not()`, attribute selectors) and `@media` rules
  (responsive hiding is normal).
- Text added or hidden by JavaScript after load, unless rendered HTML is supplied with `--from-dir`.
- Cloaking by IP address or for user agents other than the one sampled.
- Text in images, PDFs and pages past the page cap.
