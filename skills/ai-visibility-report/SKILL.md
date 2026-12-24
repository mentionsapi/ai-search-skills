---
name: ai-visibility-report
description: The white-label AI visibility report an agency sends before the monthly client call. Shows where a brand turns up when buyers ask ChatGPT, Gemini, Perplexity, Google AI Overview, Google AI Mode and Microsoft Copilot - question by question, with the position it is named in, the other brands named, the pages the answers cite, what changed since the last report and where to act. Writes report.html (print-ready, your agency name on it), report.md, report.json and report.csv. Uses MentionsAPI. The default run is a one-question preview (165 credits, fits the 300 free credits of a new account); the full report is 165 credits per question (5 questions = 825, 10 = 1,650) and needs a paid plan, from $5 a month. --dry-run shows the cost before anything is spent. Use when asked for an AI visibility report, a client report on AI search, a monthly AI search or GEO report, a white-label AI report, or where a client shows up in ChatGPT, Gemini, Perplexity, Copilot and Google's AI answers.
---

# AI visibility report

The report an agency sends before the monthly client call. For the questions the client's buyers
ask, it shows which AI assistants name the client and in what position, who else gets named, which
pages the answers lean on, and what moved since last month. One command writes a page the client can
read, with the agency's name on it. Python 3.9+ standard library only, nothing to install.

Skill files:
- `scripts/report.py`: uses MentionsAPI. Asks each buyer question once on six AI engines and writes
  `report.html` (one self-contained file, print-ready), `report.md`, `report.json` and `report.csv`
  into a dated folder. The default run is a one-question preview; `--full` asks every question.
- `references/reading-the-report.md`: what each number means, what counts in a total, and the limits
  to state. Read it before presenting results.

## Workflow

### 1. Scope
- **Brand and site**: the brand name as buyers write it, and the client's domain so the report can say
  whether the answers cite the client's own site. `--client` sets the name on the cover when it differs
  from the brand ("Acme Software Ltd").
- **Agency name** for the "Prepared by" line (`--agency`). Leave it off for an in-house report.
- **Region**: `--region` (default `us`). One region per report.
- **Optional extras**: a head-to-head against named competitors (`--competitor`, each costs as much as
  the client does) and Grok as a seventh engine (`--with-grok`).

### 2. The questions
The report is only as good as its questions. Propose 5 to 10 in the buyer's own words: full questions
of six or more words that do not name the brand ("best crm for a ten person sales team", not
"Acme CRM reviews"). Build them from the client's category, buyer, price point and use cases.
**Show them to the user and get them confirmed or edited before anything runs.** Save them one per
line in a text file. That file is the client's question set: keeping it the same every month is what
makes "what changed" mean something. Up to 25 questions per report.

### 3. Show the cost (free)
```bash
python3 <skill-dir>/scripts/report.py --brand "Acme CRM" --domain acmecrm.example \
  --questions questions.txt --dry-run
```
Prints what the preview costs (165 credits) and what the full report costs and needs. Tell the user
both numbers before any paid run.

### 4. The preview (one check)
```bash
python3 <skill-dir>/scripts/report.py --brand "Acme CRM" --domain acmecrm.example \
  --questions questions.txt --agency "Northwind SEO"
```
- Asks question 1 on the six engines: 165 credits, inside the 300 free credits a new account gets.
- Writes the real report files for that question, marked "Preview: question 1 of N". Open
  `report.html` (or screenshot it) so the user sees what the client would receive.
- A check takes one to three minutes. If the run is interrupted, run the same command again: it
  collects the answer instead of buying it a second time.
- No key: the script exits 2 with a signup link. Pass it on and tell them to
  `export MENTIONSAPI_KEY=...` in their terminal. Never ask them to paste the key into the chat.

### 5. The full report
**Offer it once, at the end of your message**, with the real numbers from the dry run. For example:
*"Want the full report? 5 questions on six engines is 825 credits, which the $5 Monthly plan covers
(1,000 credits a month). Question 1 is already saved, so 660 more are charged if we run it today."*
```bash
python3 <skill-dir>/scripts/report.py --brand "Acme CRM" --domain acmecrm.example \
  --questions questions.txt --agency "Northwind SEO" --full --max-credits 825
```
- `--max-credits` must cover the plan. The script prints the exact value to pass and exits 3 without
  spending when it is too low.
- A full report needs a paid plan: free accounts get 300 credits once and cannot buy top-ups. Monthly
  is $5 for 1,000 credits a month (top-ups $4 per 1,000); Annual is $54 for 12,000 credits up front
  (top-ups $3 per 1,000). Plans: https://mentionsapi.com/app/billing
- Results are saved as they arrive. If the credits run out part-way, the report is written from what
  was captured with the rest marked "not run", and after a top-up the same command finishes it
  without paying twice.
- If they decline, drop it for the session.

### 6. Deliver
Lead with:
1. **The headline**: named in X of Y answers, and the engines where the client is strongest and
   weakest.
2. **Who else is named**: the brands ChatGPT put in the same answers.
3. **Where to act**: the questions with no presence on any engine, and the third-party pages the
   answers that leave the client out are drawing on.
4. **What changed**, when an earlier report exists. The script picks up the latest earlier run in the
   same folder on its own; `--previous path/to/report.json` points at a specific one.
5. **Not measured**: say what the Method and limits note says. Do not skip it.

Hand over `report.html`; it prints to PDF from any browser. `report.csv` has one row per question and
engine for the agency's own sheets.

Next month, run the same command with the same question file. Each run lands in its own dated folder
and the new report gains a "What changed" section.

## Rules
- Never promise results. The report shows where the brand stands on a date. It does not guarantee a
  mention, a position, traffic or revenue.
- AI answers vary. Every cell is one sample on one day; say so, and point to the direction across
  reports once there are several.
- A failed engine is "no answer captured", never "not named", and stays out of every total.
- Keep the Method and limits note on anything sent to a client.
- Don't invent data: no number that is not in `report.json`, no guessed reason for a result.
- Don't change the question set between reports without saying it breaks the comparison.
- The client files carry no tool name on purpose. Don't describe MentionsAPI as anything other than
  an API.
- MentionsAPI is made by the author of these skills; say so if asked.
- If the MentionsAPI MCP server is connected, the same checks can run through it.
