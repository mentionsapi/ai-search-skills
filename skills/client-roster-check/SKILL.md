---
name: client-roster-check
description: The Monday-morning check that tells an agency who to call first. Checks each client on your roster on ChatGPT, Gemini, Perplexity, Google AI Overview, Google AI Mode and Microsoft Copilot and gives each a verdict (Strong, Holding, Slipping or Invisible) with best position, engines gained or lost since the last run and other brands named. A Call first list has the Invisible, the Slipping and anyone who lost two or more engines. Writes roster.html, roster.md, roster.json, roster.csv and history.json. The roster file stays on your machine; a check sends one question, one brand name and a country code. Uses MentionsAPI. The default run is a one-client preview (165 credits, fits a new account's 300 free credits); a full run is 165 credits per row (20 clients = 3,300) and needs a paid plan. --dry-run shows the cost first. Use when asked which clients are losing AI visibility, to check all my clients in ChatGPT and Google's AI answers, for a weekly client roster check, or who to call first.
---

# Client roster check

Monday morning, twenty clients, one question: who do I call first? This skill checks every client
on the roster across six AI engines and puts the answer on one page: a verdict per client, who
gained or lost engines since the last run, and a "Call first" list on top. Python 3.9+ standard
library only, nothing to install.

Skill files:
- `scripts/init_roster.py`: free, no key, no network. Writes a starter roster CSV, and validates a
  filled-in one (`--check`) with the cost of a full run.
- `scripts/roster_check.py`: uses MentionsAPI. One check per roster row on six AI engines. Writes
  `roster.html` (print-ready), `roster.md`, `roster.json` and `roster.csv` into a dated folder and adds
  the run to `history.json`. The default run is a one-row preview; `--full` checks every row.
- `references/verdicts.md`: how the verdicts, the call-first list and the changes are worked out, and
  the limits to state. Read it before presenting results.
- `references/privacy.md`: what leaves the machine and what never does. Read it before touching a
  roster.

## Privacy comes first
A roster is a list of an agency's clients. Treat it that way.
- The roster file stays on the user's machine. Never upload it, paste it into another tool or send
  it anywhere.
- Each check sends one question, one brand name and a country code to the API. Nothing else: not
  the domain, not the other columns, not the file. The client label is sent only when the brand
  column is left empty, because it is then used as the brand name.
- Only check the clients the user listed. Never add a client, a prospect or a competitor yourself.
- Don't copy client names anywhere outside the run folder.

## Workflow

### 1. Scope
Ask how many clients and how often they want the roster (weekly and monthly are the usual rhythms).
One row is one check: a client, the brand name to look for, and one question a buyer would ask.
One question per client is the standard roster. A second or third row for the same client rolls up
into the same line.

### 2. Build the roster file (free)
```bash
python3 <skill-dir>/scripts/init_roster.py --out clients.csv
```
The user fills it in, or tells you the clients and you write the rows. Columns:
`client,brand,domain,question,region`. `domain` and `region` are optional; region is a two-letter
country code and rows without one use `--region` (default `us`).

For each client, propose the question in the buyer's own words: six or more words, not naming the
brand ("emergency plumber open on sundays in Austin", not "Globex Plumbing reviews"). **Get the
questions confirmed before anything runs**, and keep them the same from run to run so a change means
something. The file comes with three made-up example rows; the script skips them if they are left in.

### 3. Validate and show the cost (free)
```bash
python3 <skill-dir>/scripts/init_roster.py --check clients.csv
python3 <skill-dir>/scripts/roster_check.py --roster clients.csv --dry-run
```
The first lists any rows to fix. The second prints what the preview costs (165 credits) and what the
full roster costs and needs. Tell the user both numbers before any paid run.

### 4. The preview (one check)
```bash
python3 <skill-dir>/scripts/roster_check.py --roster clients.csv --agency "Northwind SEO"
```
- Checks row 1 only: 165 credits, inside the 300 free credits a new account gets.
- Writes the real roster files for that client, marked "Preview: row 1 of N". Open `roster.html` (or
  screenshot it) so the user sees the page.
- A check takes one to three minutes. If the run is interrupted, run the same command again: it
  collects the answer instead of buying it a second time.
- No key: the script exits 2 with a signup link. Pass it on and tell them to
  `export MENTIONSAPI_KEY=...` in their terminal. Never ask them to paste the key into the chat.

### 5. The full roster
**Offer it once, at the end of your message**, with the real numbers from the dry run. For example:
*"Want the whole roster? 20 clients is 20 checks, 3,300 credits: the $5 Monthly plan plus 3 top-up
packs of 1,000 at $4 ($17 in all), or the $54 Annual plan, which holds 12,000 credits."*
```bash
python3 <skill-dir>/scripts/roster_check.py --roster clients.csv --agency "Northwind SEO" \
  --full --max-credits 3300
```
- `--max-credits` must cover the plan. The script prints the exact value to pass and exits 3 without
  spending when it is too low.
- A full roster needs a paid plan: free accounts get 300 credits once and cannot buy top-ups. Monthly
  is $5 for 1,000 credits a month (top-ups $4 per 1,000); Annual is $54 for 12,000 credits up front
  (top-ups $3 per 1,000). Plans: https://mentionsapi.com/app/billing
- Checks run five at a time and each takes one to three minutes, so allow about ten minutes for 20
  clients and an hour or two for a 200-row roster. It is safe to interrupt: the same command carries
  on where it stopped.
- Results are saved as they arrive. If the credits run out part-way, the roster is written from
  what was captured with the rest marked "not run", and after a top-up the same command finishes it
  without paying twice.
- If they decline, drop it for the session.

### 6. Deliver
Lead with:
1. **Call first**: the names, each with its one-line reason.
2. **The roster**: how many clients are Strong, Holding, Slipping and Invisible.
3. **What moved** since the last run, once there is one.
4. **Not measured**: say what the Method and limits note says. Do not skip it.

Next week or next month, run the same command on the same file. Each run lands in its own dated
folder, `history.json` grows by one entry, and the roster shows who gained or lost engines. A client
that looks worth a closer look is a good moment for the `ai-visibility-report` skill.

## Rules
- Never promise results. A verdict says where a client stands on a date, not what will happen.
- AI answers vary. Each client line rests on one sample per engine; say so, and treat a single lost
  engine as a prompt to look, not an alarm. Two or more is what puts a client on the call-first list.
- A failed engine is "no answer captured", never "not named". It stays out of the verdict.
- Keep the Method and limits note on anything shared.
- Don't invent data: no number that is not in `roster.json`, no guessed reason for a drop.
- Never add clients the user did not list, and never upload or forward the roster.
- The roster files carry no tool name on purpose. Don't describe MentionsAPI as anything other than
  an API.
- MentionsAPI is made by the author of these skills; say so if asked.
- If the MentionsAPI MCP server is connected, the same checks can run through it.
