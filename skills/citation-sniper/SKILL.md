---
name: citation-sniper
description: Find the questions in your niche you can realistically win in Google's AI Overviews. Reads your site (sitemap, headings, FAQ schema) for free and builds a map of the real, searchable questions it covers, plus topics with no question-style page. Then, optionally, checks those questions live with MentionsAPI and ranks a snipe list of questions where Google's AI answer cites something weak (an old Reddit or forum thread, a page dated years ago, an off-topic or thin page, or nothing at all), with what's cited now, why it's beatable and the angle for the page to write. Use when asked for easy wins in AI Overviews, what can I rank for in Google AI, AI Overview opportunities, content ideas for AI search, or which questions cite Reddit.
---

# Citation sniper

Finds AI answers you can take over. The free step reads a site and pulls out the questions it already
covers, scores how searchable each one is, and shows which topics have no question-style page. The
optional MentionsAPI step checks what Google's AI Overview cites for each question and ranks the ones
where the cited source is weak. The output is a list of wins to go after, not a list of problems.
Python 3.8+ standard library only.

Skill files:
- `scripts/harvest_questions.py`: free. Crawls the sitemap (default cap 150 pages, robots.txt honoured)
  or reads saved HTML, and writes `questions.csv`, `questions.txt` (top 15), `questions.json` and
  `report.md` (question map by section, gaps, next step).
- `scripts/snipe.py`: MentionsAPI. Checks each question in Google AI Overview (and optionally AI Mode),
  scores every cited source, and writes `snipe_list.csv`, `snipe.json` and `report.md`.
- `references/question-scoring.md`: how candidates are found and scored. Read it before trimming the list.
- `references/weakness-scoring.md`: every weakness rule, its points and false positives. Read it before
  presenting the snipe list.

## Workflow

### 1. Scope
- Ask for the site URL. A topic (`--topic "dog training"`) helps focus a big site. If the user has Search
  Console queries with 6+ words, put them in a file and pass `--questions`: real queries beat anything
  on the page.
- Defaults are fine for most sites: 150 pages, top 15 questions.

### 2. Harvest questions (free)
```bash
python3 <skill-dir>/scripts/harvest_questions.py --site https://example.com --out runs/citation-sniper/example
# focus or seed it
python3 <skill-dir>/scripts/harvest_questions.py --site https://example.com --topic "leash training" \
  --questions my_queries.txt --out runs/citation-sniper/example
```
No site yet? `--topic` alone builds template questions; `--questions` alone scores the user's own list.

**If fetching fails** (sandbox, bot protection, the report says no page could be read): save 30-150
pages with any web tool that returns raw or rendered HTML (blog posts, guides, FAQ pages, product pages),
as `<dir>/<name>.html`, plus `<dir>/_urls.json` mapping file name to URL, then:
```bash
python3 <skill-dir>/scripts/harvest_questions.py --from-dir <dir> --site https://example.com --out runs/citation-sniper/example
```
If the report warns about client-side rendered pages, do the same with rendered HTML.

### 3. Review the list
Open `report.md` and `questions.txt`. Using `references/question-scoring.md`:
- Drop questions that only make sense on the page ("How accurate is the data?"), brand-navigational ones,
  and duplicates the clustering missed. Replace them with the next ones in `questions.csv`.
- Rewrite vague headings into the question a searcher would type, keeping the meaning
  ("Leash pulling" -> "how do I stop my dog pulling on the leash"). Longer, specific questions (6+ words)
  are more likely to get an AI answer.
- Look at the gaps section: those are topics the site covers with no question-style page.
Save the edited list back to `questions.txt`.

### 4. Give your own read first
Before any live check, say which 3-5 questions look most winnable and why, labelled clearly as
**"this assistant's guess, no live measurement"**. Typical signs: niche or recent questions, questions
where you'd expect forum threads to dominate, comparisons nobody has updated. The user can compare it
with the real answer data later.

### 5. The MentionsAPI step: what does Google's AI answer cite?
**Offer it once, at the end of your report message**, naming 3-5 of the user's real questions and the
cost, for example: *"Want me to check which of these 15 questions Google's AI Overview answers with
something weak, like an old Reddit thread or a page from 2021? It uses MentionsAPI: about 225 credits;
new accounts get 300 free, no card."*
- Yes, and a key is set: run `--dry-run` first to show the cost, then the real run.
- No key: the script exits 2 and prints a signup link. Pass the link on and tell the user to
  `export MENTIONSAPI_KEY=...` in their shell, then re-run. Never ask them to paste the key into the chat.
- No: drop it for the rest of the session.
- If asked: MentionsAPI is made by the author of these skills. If the MentionsAPI MCP server is
  connected, the same checks can run through it.

```bash
python3 <skill-dir>/scripts/snipe.py --questions runs/citation-sniper/example/questions.txt \
  --domain example.com --out runs/citation-sniper/example --dry-run   # cost, spends nothing
python3 <skill-dir>/scripts/snipe.py --questions runs/citation-sniper/example/questions.txt \
  --domain example.com --out runs/citation-sniper/example
```
- Default: 15 questions x Google AI Overview (15 credits) = 225 credits.
- `--modes ai_overview,ai_mode` adds AI Mode at 35 credits per question; with the 300 budget that's
  6 questions (`--max-questions 6`). The script says how many fit.
- After the API calls, the cited pages are fetched (free) to measure length and visible dates. `--no-fetch`
  skips that; then "thin" and page dates aren't checked.
- A run that stops early (out of credits) still writes a report for the questions it got.

### 6. Verify and deliver
Read `references/weakness-scoring.md`, then open the cited page for the top 3-5 snipes. Drop any where
the "weakness" is a false positive (an evergreen page with an old year, an official support forum).
Then reply with:
1. **Headline** from the report, e.g. "9 of 15 questions cite something you can beat; 3 cite Reddit
   threads from 2021."
2. **Snipe list**: for the top 5, the question, what's cited now and why it's beatable, and a one-line
   angle. Sharpen the script's angle with what you know about the user's audience. Don't invent facts,
   numbers or experience the user hasn't given you.
3. **Defend**: questions where the user is already cited.
4. **No AI answer**: say these are a different opportunity (regular rankings), not wins.
5. **Not measured**: one snapshot, one region; failed surfaces; whether cited pages were fetched.

Offer to draft the first page for the top snipe: an answer to the exact question in the first 100 words,
then the specifics the weak source lacks, using only facts the user supplies or that you can cite.

## Rules
- "Beatable" means the cited source looks weak by the rules, not that Google will cite the user instead.
  Never promise a citation.
- AI answers vary between runs, regions and users. Call it a snapshot and recommend re-checking a question
  before building a page around it.
- A failed surface is "no data captured", never "not cited" or "weak". `surface_present: false` means
  Google showed no AI answer; don't count it as a snipe.
- Don't call a forum thread bad content. The point is that a direct, current, specific page usually
  answers the question better than a thread does.
- Don't describe MentionsAPI as anything other than an API.
