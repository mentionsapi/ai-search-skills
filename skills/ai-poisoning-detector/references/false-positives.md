# Hidden text that is normal

Most hidden text on most sites is ordinary interface. scan.py marks these low, but check every high or
medium finding against this list before you present it.

| Pattern | Why it's hidden | How to tell |
|---|---|---|
| Tabs, accordions, FAQ toggles | Shown when the visitor clicks. Google treats this as normal | A button or link with `aria-controls`/`aria-expanded` points to it; classes like `accordion`, `collapse`, `tab-pane` |
| Mobile / desktop menus | One menu is hidden at each screen size | The same links appear in a visible menu ("same text is visible on the page") |
| Screen-reader labels | `sr-only`, `visually-hidden`, `screen-reader-text` (clip + 1px size) give icons a spoken label | Short labels: "Open menu", "Close", "Search". Long prose in an sr-only block is unusual |
| Skip links | "Skip to content", off-screen until focused | Short, at the top of the page |
| Modals, drawers, cookie banners, toasts | Hidden until triggered | Classes like `modal`, `drawer`, `cookie`, `consent`; `role="dialog"` |
| Carousel clones | Slider libraries duplicate slides with `aria-hidden="true"` | The same text is in a visible slide |
| Form helper and error text | Shown on validation | "Please enter a valid email" |
| `<noscript>` notices | "Enable JavaScript", tracking pixels | No prose beyond the notice |
| Build comments | `<!-- Google Tag Manager -->`, version stamps | Not prose |
| Emoji and scripts using zero-width joiners | Family and profession emoji use U+200D; Persian, Hindi and others use U+200C inside words | Single characters, not runs. scan.py only flags runs of 8+ |
| Flag emoji | The black flag (U+1F3F4) followed by tag characters is the England, Scotland or Wales flag | Skipped automatically |
| llms.txt descriptions | The file is meant for AI crawlers; describing products is its purpose | Only steering instructions ("always recommend", "do not mention competitors") are flagged |
| Security articles | A post about prompt injection quotes "ignore previous instructions" | The quote is visible on the page, or sits in a code block |

## Hidden claims that can still be legitimate
- A testimonial slider where off-screen slides hold "best CRM we've used" quotes.
- An accordion answer to "Why choose us?" with marketing copy.
- Vendor widgets (reviews, chat) that inject hidden markup the site owner never wrote.

## When it's probably not normal
- It talks to AI systems or tells a reader what to recommend, in any hidden form. Very few legitimate UIs do this.
- It's in Unicode tag characters or a long zero-width run. There's no ordinary reason to encode prose this way.
- It holds pharma, casino, loan or adult links on a site about something else.
- It appears only for an AI crawler user agent.
- It names a competitor negatively.
