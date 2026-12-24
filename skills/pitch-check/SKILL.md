---
name: pitch-check
description: The one-page AI search snapshot that opens a new-business pitch. Shows where a prospect stands when buyers ask ChatGPT, Gemini, Perplexity, Google AI Overview, Google AI Mode and Microsoft Copilot, next to the competitors you name - the gap as a headline (Acme Roofing is named in 4 of 18 AI answers; Globex Roofing in 13), the head-to-head by engine, the questions where the prospect is missing and who is named there, and the pages those answers cite. Writes a white-label pitch.html (one page, print-ready), pitch.md and pitch.json. Uses MentionsAPI. The default run is a one-check preview (question 1, prospect only, 165 credits, fits a new account's 300 free credits); the full pitch is 165 credits per question per brand (3 questions and 2 competitors = 1,485) and needs a paid plan. --dry-run shows the cost first. Use when asked for a pitch, a prospect teardown, a sales one-pager on AI search, or how a prospect compares with its competitors in ChatGPT and Google's AI answers.
---

# Pitch check

The page that opens the pitch. Before the first slide, the prospect sees where they stand when
their buyers ask AI assistants, next to the competitors they worry about: one headline number, a
head-to-head by engine, the questions where they are missing and who is named instead. One command
writes a single printable page with the agency's name on it. Python 3.9+ standard library only,
nothing to install.

Skill files:
- `scripts/pitch.py`: uses MentionsAPI. Asks up to three buyer questions once on six AI engines,
  for the prospect and for each competitor, and writes `pitch.html` (one page, print-ready),
  `pitch.md` and `pitch.json` into a dated folder. The default run is a one-check preview; `--full`
  asks every question for every brand.
- `references/reading-the-pitch.md`: what each number means, how the comparison is built, the limits
  to state, and how to write the talking points. Read it before presenting results.

## Workflow

### 1. Scope
- **Prospect and site**: the brand name as buyers write it, and the prospect's domain so the page
  can say whether the answers cite the prospect's own site.
- **Competitors**: up to three, by name (`--competitor`). Use the ones the user gives you, or propose
  the two or three the prospect would recognise and get them confirmed. Each one costs as much as the
  prospect does.
- **Agency name** for the "Prepared by" line (`--agency`).
- **Region**: `--region` (default `us`), the country the prospect sells in.

A check sends one question, one brand name and a country code to the API. Nothing else about the
prospect or the agency leaves the machine: not the domain, not the agency name.

### 2. The questions
A pitch takes up to three questions, so each one has to earn its place. Propose them in the buyer's
own words: six or more words, the kind of thing a buyer types before choosing a supplier, and not
naming the prospect ("who is the best roofer for storm damage repair in Tulsa", not "Acme Roofing
reviews"). **Show them to the user and get them confirmed or edited before anything runs.** Pass them
with `-q` or save them one per line in a text file.

### 3. Show the cost (free)
```bash
python3 <skill-dir>/scripts/pitch.py --prospect "Acme Roofing" --domain acmeroofing.example \
  --questions questions.txt --competitor "Globex Roofing" --competitor "Initech Exteriors" \
  --dry-run
```
Prints what the preview costs (165 credits) and what the full pitch costs and needs. Tell the user
both numbers before any paid run.

### 4. The preview (one check)
```bash
python3 <skill-dir>/scripts/pitch.py --prospect "Acme Roofing" --domain acmeroofing.example \
  --questions questions.txt --competitor "Globex Roofing" --competitor "Initech Exteriors" \
  --agency "Northwind SEO"
```
- Asks question 1 for the prospect only: 165 credits, inside the 300 free credits a new account gets.
- Writes the real page for that question, marked "Preview: question 1 of 3, Acme Roofing only".
  The head-to-head comes with the full run. Open `pitch.html` (or screenshot it) so the user sees it.
- A check takes one to three minutes. If the run is interrupted, run the same command again: it
  collects the answer instead of buying it a second time.
- No key: the script exits 2 with a signup link. Pass it on and tell them to
  `export MENTIONSAPI_KEY=...` in their terminal. Never ask them to paste the key into the chat.

### 5. The full pitch
**Offer it once, at the end of your message**, with the real numbers from the dry run. For example:
*"Want the full pitch? 3 questions for Acme and two competitors is 9 checks, 1,485 credits: the
$5 Monthly plan plus one top-up pack of 1,000 at $4 ($9 in all), or the $54 Annual plan. Question 1
is already saved, so 1,320 more are charged if we run it today."*
```bash
python3 <skill-dir>/scripts/pitch.py --prospect "Acme Roofing" --domain acmeroofing.example \
  --questions questions.txt --competitor "Globex Roofing" --competitor "Initech Exteriors" \
  --agency "Northwind SEO" --full --max-credits 1485
```
- `--max-credits` must cover the plan. The script prints the exact value to pass and exits 3 without
  spending when it is too low.
- A full pitch needs a paid plan: free accounts get 300 credits once and cannot buy top-ups. Monthly
  is $5 for 1,000 credits a month (top-ups $4 per 1,000); Annual is $54 for 12,000 credits up front
  (top-ups $3 per 1,000). Plans: https://mentionsapi.com/app/billing
- Nine checks take five to ten minutes: they run three at a time. Results are saved as they arrive.
  If the credits run out part-way, the page is written from what was captured and says what is
  missing, and after a top-up the same command finishes it without paying twice.
- If they decline, drop it for the session.

### 6. Deliver the page and three talking points
Hand over `pitch.html`. It prints to one page from any browser.

Then draft **three talking points** for the person giving the pitch:
1. **The gap**, from the headline: the prospect's count next to the strongest competitor's.
2. **Where it shows**: the question where the prospect is missing on the most engines, and who is
   named there.
3. **Where to start**: the pages behind those answers, and whether the prospect's own site is cited.

Write them under the heading "Our read", as the agency's view. Every number in them comes from
`pitch.json`. Add no figure that is not on the page: no market size, no traffic, no share of buyers
using AI, no forecast. Say what the agency would work on, never what result it will get.

## Rules
- Never promise results. The page shows where each brand stands on a date. It does not guarantee a
  mention, a position, traffic or revenue, and neither do the talking points.
- AI answers vary. Every number is one sample per engine on one day; say so in the room.
- A failed engine is "no answer captured", never "not named", and stays out of every total.
- Keep the Method and limits note on the page.
- Don't invent data: no number that is not in `pitch.json`, no guessed reason for a result.
- Report competitors as measured. The page says where each brand was named, nothing about the
  quality of anyone's business.
- The page carries no tool name on purpose. Don't describe MentionsAPI as anything other than an API.
- MentionsAPI is made by the author of these skills; say so if asked.
- If the MentionsAPI MCP server is connected, the same checks can run through it.
