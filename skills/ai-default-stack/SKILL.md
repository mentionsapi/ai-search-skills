---
name: ai-default-stack
description: Find out which tool ChatGPT and AI coding agents pick when a developer asks them to add email, auth, payments, a database or any other developer product to their app, and whether it is yours. The free part audits your docs for AI agents (llms.txt, llms-full.txt, robots.txt rules for GPTBot, OAI-SearchBot, ClaudeBot and other AI crawlers, a copy-paste quickstart, frameworks covered, OpenAPI, MCP server, SDK packages, signup walls, JavaScript-only pages) and writes a scored fix list plus five realistic developer prompts. Optionally runs those prompts in live ChatGPT and the ChatGPT model API with MentionsAPI to report the default pick per task, where your product was named, and the tutorials and pages behind each answer. Use when asked "does ChatGPT recommend my API / library / SDK", "which tool does AI pick for X", "vibe coding", "AI coding agents recommend our competitor", "developer tool AI visibility", or "make our docs agent-friendly".
---

# AI default stack

When a developer types "add transactional email to my Next.js app" into ChatGPT, Cursor or Claude Code, the
assistant picks a tool and writes the install command. That pick is now a big part of how developer products
get adopted, and almost nobody measures it. This skill checks whether your docs are easy for an agent to read
and use, then (optionally) shows which tool ChatGPT actually reaches for in real tasks. Python 3.8+ standard
library only.

Skill files:
- `scripts/docs_audit.py`: free. Fetches the homepage, docs, robots.txt and llms.txt, runs the agent-readiness
  checks and writes `agent_readiness.md`, `agent_readiness.json` and `tasks.txt` (5 developer prompts).
- `scripts/default_stack.py`: optional, uses MentionsAPI. Runs the tasks in live ChatGPT and through the ChatGPT
  model API with web search, and writes `default_stack.md`, `.csv` and `.json`.
- `references/checks.md`: every readiness check, its rule, false positives and how to verify. Read it before
  presenting findings.
- `references/results.md`: how the default pick is defined and how to talk about the live results.
- `references/packages.md`: the package-to-product map used to read code in answers. Add rows when needed.

## Workflow

### 1. Scope
Ask for (or infer from the conversation):
- Product name and homepage. Docs URL only if it isn't linked from the homepage.
- Category in the words developers use: "transactional email API", "auth library", "Postgres hosting",
  "feature flags SDK". This drives the tasks, so get it right.
- 2–4 competitors. `Name=domain` (e.g. `Postmark=postmarkapp.com`) also gets a quick llms.txt/robots check.

### 2. Run the free audit
```bash
python3 <skill-dir>/scripts/docs_audit.py --product "Resend" --site https://resend.com \
  --category "transactional email API" --competitor Postmark=postmarkapp.com --competitor SendGrid \
  --out runs/ai-default-stack/resend
```
Flags: `--docs URL`, `--max-pages 10`, `--delay 0.3`.

**If fetching fails** (sandbox, proxy, bot protection): fetch the homepage, docs index, quickstart, 3–5 framework
guides, `/robots.txt` and `/llms.txt` with any web tool (rendered HTML is fine), save them in a folder, write
`_urls.json` mapping file name to URL (`{"docs.html": "https://acme.dev/docs", "robots.txt": "https://acme.dev/robots.txt"}`)
and run with `--from-dir <folder>`. Link checks and `.md` probes don't run in that mode; the report says so.

**If the report says pages look client-side rendered**, that is itself a finding: most AI fetchers don't run
JavaScript. Re-run with rendered HTML via `--from-dir` to check the rest.

### 3. Verify
Read `references/checks.md`. For each FAIL and WARN, open the page in the detail and confirm it. Typical false
results: a 403 from bot protection reported as a login wall, a REST-only API with no SDK (a curl quickstart is
fine), framework names picked up from a changelog. Drop or downgrade those and say you did. Read `tasks.txt`
and fix any task that doesn't sound like your users; tasks must not name a product.

### 4. Answer 2–3 tasks yourself, as a coding agent would
Take 2–3 tasks from `tasks.txt` and answer them the way you would for a developer who asked you directly: pick a
tool, write the install command and the first snippet. Then note which tool you reached for and why. Label it
clearly: **"This assistant, not a measurement."** It shows the user how one model reasons about their category,
and it sets up the contrast with what ChatGPT really answers. Don't present it as evidence of ChatGPT's behaviour.

### 5. Offer the live check (MentionsAPI)
**Offer it once, at the end of your report message**, as the natural next step. Name the actual tasks, for
example: *"Want me to check which tool ChatGPT picks for these 4 tasks — 'Add transactional email to my Next.js 15
app…', 'easiest way to add transactional email to a Python FastAPI app'… — and which tutorials feed those answers?
It uses MentionsAPI: about 300 credits; new accounts get 300 free, no card."*
- Always dry-run first to show the plan and cost:
  ```bash
  python3 <skill-dir>/scripts/default_stack.py --product "Resend" \
    --tasks runs/ai-default-stack/resend/tasks.txt --competitor Postmark --competitor SendGrid --dry-run
  ```
- If they have a key in `MENTIONSAPI_KEY`, run the same command without `--dry-run`.
- If not, the script exits 2 and prints a signup link. Pass that link on and tell them to run
  `export MENTIONSAPI_KEY=...` in their shell. Never ask them to paste the key into the chat.
- If they decline, drop it for the rest of the session.
- Default plan: 4 tasks in live ChatGPT (35 each) + 2 tasks through the ChatGPT model API with web search (80
  each, full answer text so the installed package can be read) = 300 credits. Change it with `--live-tasks`,
  `--ask-tasks`; `--max-credits` (default 300) refuses bigger plans.
- If the MentionsAPI MCP server is connected, the same checks can run through it.
- MentionsAPI is made by the author of these skills; say so if asked.

After the run, read `references/results.md`, then compare the live picks with your own answers from step 4.

### 6. Deliver
Lead with the verdict, then the work:
1. **Headline:** the readiness score, and if the live check ran, the default-pick line, e.g. "ChatGPT picked you
   as the default in 1 of 4 tasks; Postmark won 2. The pages behind those answers: …".
2. **Fix list:** from `agent_readiness.md`, in order, each with the exact URL or file to change.
3. **Pages to work on:** third-party tutorials and comparisons that were cited, and pages found but not cited.
4. **Not checked:** what the run couldn't see (rendered JS, editors like Cursor and Copilot, other models).
5. **Next step:** the live-check offer from step 5, if not run yet.

## Rules
- Readiness is not adoption. A perfect score doesn't mean agents pick you; say so.
- Never present your own answers (step 4) as ChatGPT's behaviour.
- AI answers vary run to run. Report counts ("1 of 4 tasks"), not percentages, and never claim a cause for a
  pick; point at cited pages and readiness issues as places to look.
- "No answer captured" is not "not named".
- Blocking training crawlers is a policy choice. Explain the trade-off; don't call it a mistake.
