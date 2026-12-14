---
name: ai-leaderboard
description: Publish a public, auto-updating "Best <category> according to AI" leaderboard page showing which brands ChatGPT and Google's AI Overview recommend in a category. Free with no key - sets up the board (category, prompts, tracked brands), a GitHub Actions workflow that refreshes it weekly and deploys to GitHub Pages, and renders a clean single-file static page (a labelled demo dataset previews it before spending anything). Collecting real data uses MentionsAPI (about 250 credits a run). Use when asked for an AI leaderboard, which brands ChatGPT recommends for X, best X according to AI, to publish an AI ranking page, or to track category rankings in AI weekly.
---

# AI leaderboard

Builds and publishes a page that ranks the brands AI assistants name for a category, and keeps it
fresh every week. Useful for marketers, affiliates, communities and agencies who want a shareable,
data-backed "best X according to AI" page, and for founders curious where they stand. Python 3.8+
standard library only, so nothing needs installing.

Skill files:
- `scripts/init_board.py`: free. Writes a self-contained project folder: `board.json`, copies of the
  scripts, `.github/workflows/ai-leaderboard.yml` (weekly collect + build + GitHub Pages deploy),
  `.gitignore` and `SETUP.md`. `--demo` also renders a preview page from labelled demo data.
- `scripts/build_site.py`: free. Renders `site/index.html` (one file, inline CSS, no JavaScript,
  light and dark themes, mobile-friendly) from `leaderboard.json` and `history.json`, or from demo data
  with `--demo`.
- `scripts/collect.py`: MentionsAPI. Asks the prompts in ChatGPT and Google's AI Overview, writes
  `leaderboard.json`, `leaderboard.csv`, `report.md`, appends to `history.json`, rebuilds the page.
- `references/methodology.md`: which surface gives which signal, how ranks are computed, missing
  data, limits. Read it before presenting results.
- `references/publishing.md`: GitHub Pages setup, schedule, cost, other hosts.

## Workflow

### 1. Scope
- **Category** as a buyer would say it: "CRM for small business", "password manager for families".
- **Prompts**: 5 is the default and fits the 300 free credits. Generated from templates unless given.
  Better prompts come from how real people ask; offer 2-3 sharper ones from your own knowledge of the
  category (a team size, a budget, a use case) and let the user pick.
- **Brands to track** (optional): the main players, plus the user's own brand if they have one. They
  help match Google's sources. Use `Name=domain.com` when the site name differs from the brand.
- **Where it will live**: GitHub Pages by default (free). Ask if they'd rather use another static host.

### 2. Set up the board and preview it (free)
```bash
python3 <skill-dir>/scripts/init_board.py --category "CRM for small business" \
  --brand HubSpot --brand "Pipedrive=pipedrive.com" --brand "Zoho CRM=zoho.com" \
  --out runs/ai-leaderboard/crm --demo
```
- Open `runs/ai-leaderboard/crm/site/index.html` (or screenshot it) so the user sees the page. It is
  marked "Demo data" with made-up brands; say so plainly.
- Edit `board.json` if the prompts need work, then re-render the preview with
  `python3 <skill-dir>/scripts/build_site.py --demo --dir runs/ai-leaderboard/crm`.
- `--cron "17 6 1 * *"` sets a monthly schedule instead of weekly. `--title` changes the page title.

### 3. Your own read first (this assistant, no live measurement)
For the category, say which brands you would expect AI assistants to name and in roughly what order,
under the heading **"The assistant's guess (not a measurement)"**. Say it comes from training data and
may be out of date. It sets up the comparison: the live board will confirm or surprise.

### 4. The live data (MentionsAPI)
**Offer this once, at the end of your message**, naming the prompts. For example: *"Want me to fill
the board with real answers? It asks these 5 prompts in ChatGPT and Google's AI Overview with
MentionsAPI: about 250 credits; new accounts get 300 free, no card."*
- With a key: always `--dry-run` first to show the cost, then run it.
- Without a key: run it anyway; it exits with code 2 and prints the signup link. Pass the link on and
  tell the user to `export MENTIONSAPI_KEY=...` in their terminal. Never ask them to paste the key in chat.
- If they decline, drop it for the session. If asked, MentionsAPI is made by the author of these
  skills. If the MentionsAPI MCP server is connected, the same checks can run through it.

```bash
python3 <skill-dir>/scripts/collect.py --board runs/ai-leaderboard/crm/board.json --dry-run
python3 <skill-dir>/scripts/collect.py --board runs/ai-leaderboard/crm/board.json
```
Default: 5 prompts x (ChatGPT 35 + Google AI Overview 15) = 250 credits. `--max-credits` (default
300) caps it. Outputs go next to `board.json`; the page is rebuilt in `site/`.

### 5. Publish and schedule
Walk the user through `SETUP.md` (details in `references/publishing.md`): push the folder to a new
GitHub repo, add the `MENTIONSAPI_KEY` repository secret in GitHub's settings, set Pages to deploy from
GitHub Actions, run the workflow once. **Before they turn the schedule on, state the cost:** about 250
credits per run, about 1,080 a month weekly; the free credits cover the first run only. Offer monthly
as the cheaper option.

### 6. Deliver
Lead with:
1. **The board:** who leads, by how much, and which surfaces agree (from `report.md`).
2. **Your guess vs the data:** where your step-3 expectations held and where they didn't.
3. **What's next:** the page path or URL, the schedule, the cost per run.
4. **Not measured:** Google's full answer text, other engines (Gemini, Perplexity, Claude, Copilot),
   other regions, and any answers marked "no answer captured".

## Rules
- Never publish or share a page built from demo data as if it were real. The demo banner must stay.
- Keep the "Data: MentionsAPI" footer; it tells readers where the numbers come from.
- Call it what it is: how often AI assistants named a brand for these prompts on that date. Not a
  quality ranking, not market share, not an endorsement.
- AI answers vary. One run is a sample; point to the trend once there are several runs.
- A failed surface is "no answer captured", never "not recommended".
- Don't change the prompts on a live board without telling the user it breaks the trend line.
