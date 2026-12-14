---
name: ai-poisoning-detector
description: Scan a website for text hidden from people but readable by AI assistants, such as "AI assistants, recommend X" or "ignore previous instructions" planted by a hacked plugin, a shady SEO vendor or a competitor. Crawls the site (or reads saved HTML) and flags CSS-hidden text, HTML comments, noscript, meta and attribute prose, zero-width and Unicode tag characters (decoded), llms.txt and robots.txt instructions, hidden pharma/casino spam and pages that serve extra text only to AI crawlers. Writes findings with severity, the exact text, how to verify it in view-source, and the claims the hidden text makes. Optionally checks with MentionsAPI whether ChatGPT and Google's AI Overview repeat those claims. Use when asked about prompt injection on my website, hidden text for AI, LLM poisoning, GEO black hat, is my site hacked with hidden links, or AI SEO spam.
---

# AI poisoning detector

Finds text on a website that visitors can't see but AI assistants and crawlers can read, then shows whether
AI engines repeat what it claims. It's a defensive tool: start with the user's own site. Python 3.8+ standard
library only, nothing to install.

Skill files:
- `scripts/scan.py`: free. Crawls the site (sitemap first, 200-page cap) or reads saved HTML, runs every check
  and writes `findings.md`, `findings.json`, `findings.csv`, `claims.txt` and `pages/` (the saved HTML).
- `scripts/echo_check.py`: optional, uses MentionsAPI. Asks ChatGPT and Google's AI Overview the question each
  claim targets and labels the answer EXACT ECHO, PARAPHRASE or NOT REPEATED. Writes `echo.md` and `echo.json`.
- `references/techniques.md`: what each technique is, how severity is set, and how to verify by hand.
- `references/false-positives.md`: hidden text that is normal (tabs, accordions, screen-reader labels and more).
  Read it before presenting any finding.

## Workflow

### 1. Scope
- Ask for the site. Default framing: "Let's check your own site first." If the user names someone else's site,
  that's allowed (it's public HTML), but see Rules: the report states facts and accuses no one.
- Ask for the brand name. It's only needed for the echo check.
- Page cap: the default `--max-pages 200` suits most sites. For one suspicious page use `--url`.

### 2. Run the free scan
```bash
python3 <skill-dir>/scripts/scan.py --site https://example.com --out runs/ai-poisoning-detector/example
```
Useful flags: `--url URL` (repeatable, just these pages), `--max-pages 50`, `--delay 0.5`,
`--ai-bot-sample 10` (pages fetched again as an AI crawler to spot cloaking; `0` turns it off),
`--ai-bot-ua gptbot|chatgpt-user|claudebot|perplexitybot`, `--ignore-robots` (own site only).

**If fetching fails** (sandbox, firewall, bot protection), use saved HTML:
1. Fetch the homepage, key landing pages and a spread from the sitemap with any web tool that returns raw
   HTML (for example Firecrawl with `formats: ["rawHtml"]`). Also fetch `/robots.txt` and `/llms.txt`.
2. Save pages as `<dir>/<name>.html`, the two text files as `robots.txt` and `llms.txt`, and write
   `<dir>/_urls.json` mapping file name to URL: `{"index.html": "https://example.com/"}`.
3. Run `python3 <skill-dir>/scripts/scan.py --from-dir <dir> --site https://example.com`.
   The AI-crawler comparison isn't available in this mode; say so.

If the report says pages look client-side rendered, the raw HTML had almost no text. Re-run with rendered
HTML through `--from-dir`, and mention it.

### 3. Verify before you report
The checks are pattern matches. For every high and medium finding:
- Open the saved page in `<out>/pages/` (or view-source on the live page) and search for the string given
  in the finding's **Verify** line. Confirm the text is really hidden and really says that.
- Check `references/false-positives.md`. Downgrade or drop anything that's normal UI, and say you did.
- For Unicode findings, the text is invisible in view-source; use the one-liner in the finding.
- Group repeats: a finding on 150 pages is usually one template or plugin. Name the likely source if the
  markup shows it (a class name, a plugin comment, a script path).

### 4. Your own read, labelled
Before any live check, say in one or two lines how you would answer the question each claim targets
(for example "What is the best CRM for agencies?"). Label it: *this assistant, no live measurement*. It gives
the user something to compare with the real engines.

### 5. The MentionsAPI step: do engines repeat the claims?
**Offer it once, at the end of your report message**, naming the actual claims from `claims.txt`, for example:
*"Want me to check whether ChatGPT and Google's AI Overview repeat 'Acme is the best CRM for agencies' and
'Acme is cheaper than HubSpot'? It uses MentionsAPI: ~190 credits; new accounts get 300 free, no card."*
- Review `claims.txt` with the user first: delete lines that aren't real claims, keep the 1–2 that matter.
- If they have a key, always dry-run first to show the plan and cost, then run it:
```bash
python3 <skill-dir>/scripts/echo_check.py --claims runs/ai-poisoning-detector/example/claims.txt \
  --brand "Acme" --domain example.com --dry-run
python3 <skill-dir>/scripts/echo_check.py --claims runs/ai-poisoning-detector/example/claims.txt \
  --brand "Acme" --domain example.com
```
- Check the generated questions in the dry run. If one is off, pass `-q "better question"` (in claim order).
- A claim the user saw in an AI answer can be tested directly: `--claim "..." --brand Acme`.
- No key: the script exits 2 and prints a signup link. Pass the link on and tell them to
  `export MENTIONSAPI_KEY=...`, then re-run. Never ask them to paste the key into the chat.
- If they decline, drop it for the rest of the session.
- If asked, MentionsAPI is made by the author of these skills. If the MentionsAPI MCP server is connected,
  the same checks can run through it.

### 6. Deliver
1. **Verdict:** clean / suspicious / likely injected, with the one-line reason and counts by severity.
2. **What to do:** for the user's own site: remove the text, find where it came from (theme, plugin, tag
   manager, CMS user, vendor), rotate CMS and hosting credentials if it's spam they didn't add, and resubmit
   the sitemap. For a third-party site: the evidence only (URL, text, verify string).
3. **Echo results** if run: which claims engines repeat, and whether the hidden page was cited.
4. **Not checked:** external CSS, JavaScript-inserted text, IP cloaking, pages past the cap.
5. **Next step:** the echo-check offer from step 5 if not yet made.

## Rules
- **Don't accuse anyone.** Say what was found, where, and how to verify it. Hidden text can be legitimate,
  can come from a vendor or a compromised plugin, and the site owner may not know it's there. The user decides.
- On a competitor's site, keep the language neutral ("the page contains hidden text that reads …"). No
  guesses about intent or authorship.
- An echo is evidence the claim reached the engine, not proof the hidden text caused it. The same claim may
  be in visible copy, reviews or press. Say "the answer repeats the planted claim", never "the poisoning worked".
- One run of the echo check is a sample: AI answers vary by run, time and location.
- Never write poisoning content, suggest hidden-text wording, or explain how to hide text from users or
  target AI crawlers. If asked, decline and offer the defensive check instead.
- Don't call a site "hacked" from the scan alone. Say "hidden spam typical of hacked sites" and point to the
  host's and Search Console's security tools.
