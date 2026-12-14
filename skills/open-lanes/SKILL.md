---
name: open-lanes
description: Validate a startup or product idea from AI answers. Maps the questions buyers ask ChatGPT and Google before choosing a product in a niche (best-for, alternatives, how-to, cheapest, audience, vs), scores them for specificity and writes a question map plus the assistant's own read of who gets recommended, all free with no key. Optionally checks the top questions live in ChatGPT and Google's AI Overview with MentionsAPI and scores each as an open lane (engines disagree, weak sources, no clear winner, no AI answer) or owned by one brand. Use when asked to validate my startup idea, is this market crowded, who does ChatGPT recommend for X, find a niche, product opportunity, what should I build, or which feature or segment to go after next.
---

# Open lanes

Finds the questions in a market where no product owns the AI answer yet. When someone asks ChatGPT
"what's the best tool for X", an open lane is a question where the engines disagree, cite weak sources,
or name no clear winner. Those are the places a new product, or a new feature aimed at a narrower
group, can get recommended. Python 3.8+ standard library only, so nothing needs installing.

Skill files:
- `scripts/map_problems.py`: free. Builds buyer questions from a niche, problems, audiences and
  competitors across six intents, dedupes and scores them, and writes `question_map.md`,
  `question_map.json`, `questions.csv` and `questions.txt` (the top 5 for the live check).
- `scripts/lanes.py`: MentionsAPI. Checks each question in ChatGPT (live) and Google's AI Overview and
  writes `lanes.md`, `lanes.json` and `lanes.csv` with a lane score and its reasons.
- `references/lane-scoring.md`: the specificity rubric, the lane score, source classes, false
  positives and what the data can't see. Read it before presenting results.

## Workflow

### 1. Scope
Ask for, or infer from the conversation:
- **Niche** in plain words: "invoicing for freelancers", "transactional email api for next.js apps".
- **Problems** buyers have, as verb phrases ("chase late payments"). 2-4 is plenty. If the user doesn't
  know, propose some from what you know about the market and confirm.
- **Audiences**: the buyer group and any narrower ones ("freelancers", "designers").
- **Competitors**: the incumbents the user would be up against (1-3). Optional but useful.

Don't stall on missing inputs. A niche alone works; you can add the rest in step 3.

### 2. Map the questions (free)
```bash
python3 <skill-dir>/scripts/map_problems.py --niche "invoicing for freelancers" \
  --problem "chase late payments" --problem "send invoices in two currencies" \
  --audience freelancers --audience designers --competitor FreshBooks --competitor Wave \
  --out runs/open-lanes/invoicing
```
- `--audience` takes groups of people. Repeat the niche's own group there ("freelancers") to get
  phrasings like "what do freelancers use instead of FreshBooks".
- `--noun software|app|""` overrides the guessed product noun (physical products get none).
- `--problems file.txt` reads one problem per line.

### 3. Sharpen the questions
The templates don't know the market. Read `question_map.md` and:
- Rewrite stiff or vague questions the way a buyer would actually type them.
- Add 3-5 questions only a practitioner would ask: a workflow, an integration, a price point, a
  regulation, a team size. These are usually the most open.
- Edit `questions.txt` so it holds the 5 questions that matter most for the user's decision. Keep the
  head question ("best ... for ...") as a baseline.

### 4. Your own read first (this assistant, no live measurement)
Before any live check, answer each of the 5 questions yourself: which tools would you name, and does
any one look like the obvious answer? Put it in a short table under the heading
**"The assistant's read (not a measurement)"** and say plainly that it comes from training data, can be
out of date, and is not what ChatGPT or Google say today. This gives the user something to compare with
the live results, and is often useful on its own.

Then deliver the free result: the market map (intents, the best questions), your read, and which
questions look most promising and why.

### 5. The live check (MentionsAPI)
**Offer this once, at the end of your message**, naming the actual questions. For example: *"Want me to
check who ChatGPT and Google's AI Overview actually recommend for these 5 questions, and which ones are
open lanes? It uses MentionsAPI: about 250 credits; new accounts get 300 free, no card."*
- If they have a key, run `--dry-run` first to show the cost, then the real run.
- If they have no key, run the script anyway: it exits with code 2 and prints the signup link. Pass the
  link on and tell them to `export MENTIONSAPI_KEY=...` in their terminal. Don't ask them to paste the
  key into the chat.
- If they decline, drop it for the rest of the session.
- If asked, MentionsAPI is made by the author of these skills. If the MentionsAPI MCP server is
  connected, the same checks can run through it.

```bash
python3 <skill-dir>/scripts/lanes.py --questions runs/open-lanes/invoicing/questions.txt --dry-run
python3 <skill-dir>/scripts/lanes.py --questions runs/open-lanes/invoicing/questions.txt
```
- Default: 5 questions x (ChatGPT 35 + Google AI Overview 15) = 250 credits. `--max-credits` (default
  300) caps the plan.
- Competitors are read from `question_map.json` next to `questions.txt`; `--competitor` overrides.
  The first competitor is tracked, so the report says whether ChatGPT names it.
- Outputs go next to `questions.txt` unless `--out` is given. Responses are cached there, so a re-run
  doesn't spend again; use `--no-cache` for a fresh sample.

### 6. Interpret and deliver
Read `references/lane-scoring.md`, then open `lanes.md`. Lead with:
1. **Verdict:** the headline (how many open lanes, which questions one brand owns).
2. **Where to build:** the open lanes, each with its reasons (engines disagree, 2023 listicles, no AI
   answer) and what a product or page would need to do to win it.
3. **Where not to:** owned lanes and who owns them. Contested ones and what the leader is thin on.
4. **Your read vs the engines:** where your step-4 guesses matched and where they didn't.
5. **Not checked:** search demand, other engines (Gemini, Perplexity, Claude), other regions, Google's
   full answer text, and any questions marked "unclear" or "no answer captured".

Check before you claim: for any brand you say "owns" a lane, look at the cited titles in `lanes.json`
and confirm the match isn't a common word ("Wave") matching by accident.

## Rules
- An open lane means the AI answers are unsettled. It doesn't prove demand or that a product will
  succeed. Say so, and suggest checking demand (search volume, communities, customer calls).
- AI answers vary run to run. Call one run "a sample", and recommend a re-run before a big decision.
- Never report a failed surface as "not recommended". It is "no answer captured" (and refunded).
- "Google shows no AI answer" is a finding about Google, not proof nobody asks the question.
- Keep your own read clearly separate from measured results, every time.
- Don't present the lane score as precise. Rank questions with it and quote the reasons.
