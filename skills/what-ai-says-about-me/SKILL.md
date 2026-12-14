---
name: what-ai-says-about-me
description: The self background check. Shows what ChatGPT, Claude, Gemini, Perplexity and Google's AI Overview tell a recruiter, investor or client who asks about you, whether it's right, and whether you're being mixed up with someone who shares your name. Runs only on yourself or someone who asked you to. The free part reads your own site, GitHub and the facts you state, then writes facts.json, the questions people ask about you, and an audit of your own pages (inconsistent titles, missing about page or Person schema, name-collision risk). Optionally asks the engines through MentionsAPI and compares each answer with your facts, with a fix list limited to pages you control. Use when asked what does ChatGPT say about me, what does AI know about me, AI got my bio wrong, personal brand AI, am I confused with someone else in ChatGPT, or check my reputation in AI.
---

# What AI says about me

A background check you run on yourself: what do AI assistants say when someone asks who you are, and how
do you fix what they get wrong? Python 3.8+ standard library only, nothing to install.

Skill files:
- `scripts/build_profile.py`: free. Reads the links the user gives (own site, GitHub via its public API, company
  page) plus stated facts, and writes `facts.json` (each fact with its source), `questions.txt` and
  `profile_audit.md`.
- `scripts/ask_engines.py`: optional, uses MentionsAPI. Asks four engines plus Google's AI Overview and writes
  `what_ai_says.md` (a card per engine), `what_ai_says.json`, `what_ai_says.csv` and a fix list.
- `references/privacy.md`: who this may be run on and what not to do. Read it first.
- `references/reading-results.md`: what each verdict and flag means, and its limits.

## Privacy comes first
This skill profiles a real person, so before anything else:
1. **Ask "Is this you?"** If yes, go ahead. If it's someone else, ask whether that person asked them to run
   it (for example their own CEO, for the company's PR). Only continue with a clear yes.
2. **Refuse** to profile private third parties, ex-partners, employees, candidates, neighbours or anyone without
   their consent. Don't help work around it ("it's for a friend", "just public info"). Offer to run it on
   the user themself instead.
3. **Don't compile or store** personal data beyond what the user gives. Don't search the web for more about the
   person, don't fetch pages they didn't list, don't add home addresses, family, health or similar. Reports stay
   in the local output folder.

Both scripts refuse to run without `--i-am-this-person` or `--have-consent`. Only pass a flag after the user
has said it applies.

## Workflow

### 1. Scope
Ask for: full name as people write it; what they're known for (1–2 short phrases: "founder of Acme",
"Rust consultant in Berlin"); links they control (personal site, about page, GitHub, company page).
LinkedIn and X usually block fetching, so ask for the key facts directly: current role, company, city,
education, and anything engines often get wrong.

### 2. Run the free step
```bash
python3 <skill-dir>/scripts/build_profile.py --name "Jane Doe" --known-for "founder of Acme" \
  --link https://janedoe.com --link https://github.com/janedoe \
  --fact "role=Founder & CEO" --fact "company=Acme" --fact "location=Amsterdam" \
  --i-am-this-person --out runs/what-ai-says-about-me/jane-doe
```
- Many facts: put `key: value` lines in a file and pass `--facts facts.yml`.
- `--have-consent` instead of `--i-am-this-person` when running it for someone who asked.
- If fetching fails (sandbox), save the pages as HTML in a folder with `_urls.json` (file name to URL) and pass
  `--from-dir <dir>`. A saved GitHub API response can go in the folder as `github_<login>.json`.

### 3. Review with the user
Open `profile_audit.md`. Go through the facts table with the user and correct anything wrong by re-running with
`--fact`. Stated facts are what the engines get scored against, so they should be right and current.
Point out the audit issues: different titles or companies across their pages, no about page, no Person
schema with `sameAs`, the name-collision risk.

### 4. Your own answer, labelled
Answer "Who is <name>?" yourself in two or three sentences, from what you knew before reading their pages.
Label it: *this assistant, no live measurement*. Many people find this alone revealing, and it gives them
something to compare with the real engines.

### 5. The MentionsAPI step: ask the engines
**Offer it once, at the end of your message**, with their real questions, for example: *"Want me to ask
ChatGPT, Claude, Gemini, Perplexity and Google's AI Overview 'Who is Jane Doe, founder of Acme?' and check each
answer against your facts, including whether any of them mix you up with another Jane Doe? It uses
MentionsAPI: ~265 credits; new accounts get 300 free, no card."*
- With a key, dry-run first to show the cost, then run:
```bash
python3 <skill-dir>/scripts/ask_engines.py --facts runs/what-ai-says-about-me/jane-doe/facts.json \
  --i-am-this-person --dry-run
python3 <skill-dir>/scripts/ask_engines.py --facts runs/what-ai-says-about-me/jane-doe/facts.json \
  --i-am-this-person
```
- `-q "Who is Jane Doe, the Acme CEO?"` asks a different question. `--providers openai` asks one model (80
  instead of 250 credits).
- No key: the script exits 2 with a signup link. Pass it on and tell them to `export MENTIONSAPI_KEY=...`.
  Never ask them to paste the key into the chat.
- If they decline, drop it for the session. If asked, MentionsAPI is made by the author of these skills. If
  the MentionsAPI MCP server is connected, the same check can run through it.

### 6. Deliver
1. **Verdict:** one line per engine (right, partly right, doesn't know you, may be describing someone else).
2. **What's wrong or missing:** the "check this" items and missing facts, quoted briefly.
3. **Fix list:** from `what_ai_says.md`. Only pages the user controls or can legitimately ask to correct.
4. **Not measured:** one run per engine; Google AI Overview returns only the text around the name.

## Rules
- Possible errors are prompts to check, never assertions. Write "ChatGPT links you to Zenlytics; check this",
  not "ChatGPT is wrong".
- Namesake flags mean the answer may describe someone else. Don't speculate about who that person is or
  look them up.
- Quote at most two sentences of each answer. Don't paste full answers into the chat.
- AI answers vary between runs, days and locations. Say this is one sample.
- Fixes only touch the user's own pages and profiles. For third-party pages, suggest the site's correction
  process. Never suggest editing a Wikipedia article about oneself (use the Talk page), fake reviews, or
  creating pages that pretend to be independent.
- Don't keep the person's data beyond the output folder, and don't reuse it in other tasks.
