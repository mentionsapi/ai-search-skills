# ai-search-skills

**Agent skills that each fix one AI search problem.** Most do real work for free on your machine: they crawl your site, read your docs, parse your pages or map a market. Then, if you want, they show what ChatGPT, Gemini, Perplexity and Google's AI answers actually say, using [MentionsAPI](https://mentionsapi.com/?utm_source=github&utm_medium=skill&utm_campaign=ai-search-skills&utm_content=readme). Three are built for agencies: the client report, the roster check and the pitch page.

Works in Claude Code, Claude.ai, Cursor, Codex and any agent that reads `SKILL.md`. Python standard library only, so nothing to install. MIT-0 licensed.

## The skills

| Skill | The question it answers | Free, no key | Live check (credits) |
|---|---|---|---|
| [`citation-sniper`](skills/citation-sniper) | Which questions in my niche can I actually win in Google's AI Overviews? | Maps the real questions your site covers and the topics with no question page | Ranks a snipe list of questions where Google's AI answer cites something weak, like an old Reddit thread (225) |
| [`citation-heist`](skills/citation-heist) | Google's AI answer cites my competitor's page. How do I become the cited one? | Compares their page with yours and writes a rewrite brief | Finds who's cited on 3 surfaces (85), then re-checks after 7 days for a before/after (85) |
| [`ai-default-stack`](skills/ai-default-stack) | When a developer asks AI to "add email/auth/payments to my app", which tool does it pick? | Audits your docs for AI agents: llms.txt, AI crawler rules, copy-paste quickstart, OpenAPI, MCP | Shows the tool ChatGPT picks by default per task and the tutorials behind it (300) |
| [`ai-shopper-test`](skills/ai-shopper-test) | Would an AI shopping agent shortlist and buy from us? | Checks your homepage and pricing the way AI agents read them: pass/warn/fail per check | Runs real buyer tasks in ChatGPT and Google AI Mode, with a pass/fail verdict and what knocked you out (290) |
| [`open-lanes`](skills/open-lanes) | Is there room for a new product here, or does someone own the AI answer? | Builds a buyer question map for the niche with a scoring rubric | Scores each question: open lane, contested or owned, based on engine disagreement and weak sources (250) |
| [`ai-leaderboard`](skills/ai-leaderboard) | Which brands does AI recommend in my category, week after week? | Sets up a static leaderboard site plus a weekly GitHub Action (demo data included) | Collects real rankings from ChatGPT and Google and publishes the page (250 per refresh) |
| [`ai-poisoning-detector`](skills/ai-poisoning-detector) | Is there hidden text on my site telling AI assistants what to say? | Scans for CSS-hidden instructions, invisible Unicode, comments, cloaking to AI bots and hacked-site spam | Checks whether ChatGPT and Google repeat the planted claims (190) |
| [`what-ai-says-about-me`](skills/what-ai-says-about-me) | What does AI tell a recruiter or investor who asks about me? | Builds your fact sheet from your own pages and audits your profiles for inconsistencies | Asks ChatGPT, Claude, Gemini, Perplexity and Google, then flags wrong facts and namesake mix-ups (265). Runs on yourself only. |
| [`google-spam-checker`](https://github.com/mentionsapi/google-spam-checker) | Is my site at risk from Google's spam and core updates? | Crawls the site and writes a prioritized fix report | Checks whether Google's AI answers cite you for your own questions (250). Lives in its own repo. |

Every default live run fits in the **300 free credits** new MentionsAPI accounts get, with no card. Each script has `--dry-run` to show the exact cost first, and `--max-credits` to cap spending.

### Agency skills

For agencies and consultants. Here the live check is the product: each skill asks real buyer questions on six live AI engines (ChatGPT, Gemini, Perplexity, Google AI Overview, Google AI Mode, Microsoft Copilot) and writes files you can hand to a client. The client-facing files (`.html`, `.md`, `.csv`) are white-label: your agency's name on them, no tool name or link.

| Skill | The question it answers | Preview (the default run) | Full run (credits) |
|---|---|---|---|
| [`ai-visibility-report`](skills/ai-visibility-report) | Where does my client show up when buyers ask AI, and what changed since last month? | Question 1, as the real white-label report (165) | 165 per question: 5 questions = 825, 10 = 1,650. A competitor adds 165 per question, Grok 35 |
| [`client-roster-check`](skills/client-roster-check) | Monday morning: which clients do I call first? | Row 1 of your roster, with its verdict (165) | 165 per row: 20 clients = 3,300 |
| [`pitch-check`](skills/pitch-check) | How does this prospect stand in AI answers next to its competitors? | Question 1 for the prospect, as the real one-page pitch (165) | 165 per question per brand: 3 questions and 2 competitors = 1,485 |

The preview is one check, so it fits in the 300 free credits, and it writes the real files for that one question, client or prospect. **A full agency run needs a paid plan**: $5 a month for 1,000 credits or $54 a year for 12,000, with top-up packs of 1,000 credits at $4 (Monthly) or $3 (Annual). Free accounts can't buy top-ups. `--dry-run` prints the exact cost and the plan that covers it before anything is spent, and `--full` is always explicit.

The roster file stays on your machine. A check sends one question, one brand name and a country code.

### API toolkit skills

For agents that should call MentionsAPI directly:

| Skill | What it does |
|---|---|
| [`mentions-full`](skills/mentions-full) | Check mentions, ranks and citations across 8 AI surfaces, read past results, discover queries, compare brands, measure share of voice and trends, watch for changes |
| [`mentions-check`](skills/mentions-check) | The smallest one: check a brand on one or several AI surfaces, once or repeatedly |
| [`mentions-discover`](skills/mentions-discover) | Suggest the queries worth tracking for a brand |

To set up an agent from scratch, point it at <https://mentionsapi.com/agent-onboarding/SKILL.md>.

## Install

**Claude Code**

```bash
/plugin marketplace add mentionsapi/ai-search-skills
/plugin install citation-sniper@ai-search-skills
```

Any skill name from the tables works, for example `/plugin install ai-visibility-report@ai-search-skills`. Or install every skill at once with `/plugin install ai-search-skills@ai-search-skills`.

**Cursor, Codex, Claude Code, Cline and other agents** (via the open `skills` CLI)

```bash
npx skills add mentionsapi/ai-search-skills --skill citation-sniper
npx skills add mentionsapi/ai-search-skills --all
```

**Claude.ai**

Download a skill's zip from [`dist/`](dist), for example [`citation-sniper.zip`](dist/citation-sniper.zip), then upload it under Settings → Capabilities → Skills, with code execution turned on. Claude.ai's sandbox may block fetching websites: every crawling skill can read saved HTML instead (`--from-dir`). For the live check, add `api.mentionsapi.com` to the sandbox's allowed domains.

**By hand**

Copy a folder from `skills/` into your agent's skills directory, for example `~/.claude/skills/citation-sniper`.

Then ask in plain words, for example: *"Which questions can we win in Google's AI Overviews? Our site is example.com."* Or, for an agency skill: *"Build the AI visibility report for our client, Acme CRM."*

## How each skill works

1. **The free part runs locally.** It reads your site, docs or pages and writes `report.md`-style files plus JSON and CSV in `runs/<skill>/`.
2. **The agent adds its own read**, clearly labelled as its opinion and not a measurement.
3. **It offers one live check**, naming your real questions and the credit cost. If you say no, it drops it.
4. **With a key, it measures.** The scripts call MentionsAPI and write the findings next to the free report.

The agency skills run the other way round. There is no free local part to start from, because the measurement is the deliverable. `--dry-run` shows the cost, the default run is a one-check preview that writes the real output, and `--full` runs the whole report, roster or pitch. Results are saved as they arrive, so an interrupted run carries on where it stopped and a re-run doesn't spend again.

No key yet? The script stops with exit code 2 and prints the signup link. Nothing is spent.

```bash
export MENTIONSAPI_KEY=lvk_live_...   # https://mentionsapi.com/signup?utm_source=github&utm_medium=skill&utm_campaign=ai-search-skills&utm_content=readme
```

Set the key as an environment variable. Don't paste it into a chat. The skills also accept `MENTIONSAPI_API_KEY`.

## Pricing

- **300 free credits** on signup, no card.
- **$5/month** for 1,000 credits, or **$54/year** for 12,000, plus top-up packs of 1,000 credits ($4 on Monthly, $3 on Annual). Top-ups need a paid plan.
- Credits per live call: Google AI Overview 15, Microsoft Copilot 15, ChatGPT 35, Gemini 35, Google AI Mode 35, Grok 35, Perplexity 85, all six live engines 165. A full ChatGPT answer through the model API: about 80; four engines at once: 250.
- Full agency runs are priced per check (165 credits) and need a paid plan: a 5-question report is 825 credits, a 3-question pitch against 2 competitors 1,485, a 20-client roster 3,300.
- Surfaces that fail to answer are refunded.

Full details: [mentionsapi.com/pricing](https://mentionsapi.com/pricing?utm_source=github&utm_medium=skill&utm_campaign=ai-search-skills&utm_content=readme).

## Repo layout

```
skills/<name>/          SKILL.md, scripts/, references/, tests/
shared/                 mentionsapi_client.py, the one API client (copied into each skill's scripts/)
                        agency_kit.py, report building for the agency skills (copied into theirs)
tools/sync_client.py    copies the shared modules into the skills that use them
tools/run_tests.py      runs every skill's offline tests
tools/build_dist.py     builds dist/<skill>.zip for Claude.ai
```

Each skill folder is self-contained, so it works when installed on its own. Don't edit `scripts/_mentionsapi.py` or `scripts/_agency.py` in a skill; edit the file in `shared/` and run `python3 tools/sync_client.py`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security reports: [SECURITY.md](SECURITY.md).

## License

[MIT No Attribution](LICENSE).

## Independence and trademarks

MentionsAPI is made by the author of these skills. It is an independent service, not affiliated with, endorsed by or sponsored by OpenAI, Anthropic, Google, Microsoft, Perplexity or xAI. "ChatGPT" is a trademark of OpenAI; "Claude" of Anthropic; "Gemini" and "AI Overviews" of Google; "Copilot" of Microsoft; "Perplexity" of Perplexity AI; "Grok" of xAI.
