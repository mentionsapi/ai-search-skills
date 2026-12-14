# What readiness.py checks, and how to verify each result

The checks read raw HTML from a plain fetch, the way most AI fetchers read pages (no JavaScript). They say
whether an AI assistant *can* read what it needs to shortlist you, not whether it *does*. Confirm every FAIL in a
browser before reporting it.

| Check id | Rule | Common false results | How to verify |
|---|---|---|---|
| `reachable` | The homepage and pricing page are fetched twice: with a browser user agent and with a plain script user agent (`ai-shopper-test/1.0`). FAIL on 401/403/429/503 or a challenge page (Cloudflare, Akamai, PerimeterX, DataDome, hCaptcha/reCAPTCHA markers). | Your own network or IP range may be the one being challenged. Real AI agents may be allowlisted (or blocked harder). | Fetch from another network; ask whoever runs the firewall which bots are allowed. |
| `page_text` | FAIL/WARN when a page has <40 words of text, or <120 with an empty app shell (`<div id="root"></div>`). | Very short landing pages. | View source. |
| `price_in_html` | PASS: currency amounts in the pricing page text. FAIL: amounts only inside `<script>` (a JS pricing widget) or none at all. n/a: the pricing page blocked the fetch. | Prices drawn as images; prices in a currency the regex doesn't know. | View source and search for the price. |
| `currency` | PASS: one currency (symbol or ISO code). WARN: several on one page. | `$` could be USD, CAD or AUD; the report assumes USD for a bare `$`. | — |
| `billing_unit` | PASS: "per user/seat/agent", "/mo", "per month", "billed annually" near the prices, or on the page. WARN: bare numbers. | — | — |
| `price_schema` | PASS: JSON-LD Offer/AggregateOffer with `price`/`lowPrice`. WARN: Product/SoftwareApplication without price, or no JSON-LD. | Google uses Offer markup mostly for products; for SaaS it's a nice-to-have. Keep it WARN. | Rich Results Test. |
| `free_plan` | PASS: "free plan", "free forever", "free tier", "free trial", "N-day trial", "start for free", "freemium". WARN otherwise. | Fine if you don't offer one: say so instead of calling it a problem. | — |
| `audience` | PASS: "built/made/designed for X", "for small businesses / sales teams / agencies...", "X will love" in the meta description, headings or opening text. | Navigation text can run into the phrase; the report trims at the next Title Case word. | Read the quoted phrase. |
| `sales_gate` | FAIL: "contact sales", "book a demo", "request a quote", "custom pricing" AND no readable price. PASS when prices are listed too (an enterprise tier behind "contact sales" is normal). | — | — |
| `robots_ai` | FAIL: robots.txt blocks OAI-SearchBot, ChatGPT-User, Claude-SearchBot, Claude-User, PerplexityBot, Perplexity-User, Googlebot or Bingbot on `/` or the pricing path. WARN: only training crawlers blocked (GPTBot, ClaudeBot, Google-Extended, CCBot...). | — | Read the rules; Google AI Mode and AI Overviews use Googlebot, and Google-Extended only covers model training. |
| `comparison_pages` | PASS: same-site URLs with `vs`, `alternative`, `compare` or `comparison` in the homepage/pricing links or the sitemap (first 1,000 URLs). | Competitor-comparison pages in a blog folder count; a "compare plans" anchor on the pricing page counts too. | Open one. |

## Tasks

`tasks.txt` holds 4 buyer prompts built from:
- **Category:** `--category`, or detected from the title, meta description, headings and text (a keyword table:
  CRM, help desk software, project management tool...). Detected categories are marked "check it" in the report.
  When nothing is detected the tasks say "tool": set `--category` and re-run.
- **Buyer:** `--audience`, or a persona mapped from the audience phrase ("sales teams" -> "a 10-person sales team").
- **Budget:** `--budget`, or the cheapest paid plan with a seat or period unit (usage rates like "$0.90 / 1,000"
  and stray amounts under $3 are skipped) times 1.25, rounded up to a round number (14 -> 20, 49 -> 75). With no
  readable prices the tasks drop the budget.

Tasks never name the brand.
