---
name: client-report
description: Builds an AI visibility report for a client, showing where the brand is named in ChatGPT, Gemini, Perplexity, Google AI Overviews, Google AI Mode and Copilot for its buyers' questions, who is named instead, which pages are cited and what changed since last time. Use when an agency, consultant or in-house team asks for an AI visibility report, an AI search report for a client, or a monthly GEO or AEO report.
---

# Client report

A page the client can read before the monthly call. Uses the MentionsAPI connector. If its tools are
missing, tell the user to connect MentionsAPI under Connectors (in Claude Code, `/mcp`), and stop.

## Steps

1. **Collect:** the brand as buyers write it, the client's website, the country, and the agency name for the
   "Prepared by" line. Ask only for what is missing.
2. **Agree the questions.** Propose five in the buyer's words that don't name the brand ("best crm for a ten
   person sales team"). Wait for the user to confirm or edit them. The same questions every month are what
   make "what changed" mean something.
3. **State the cost and get a yes.** Each question is 165 credits: five are 825. Check `mentions_balance`
   (free). If the balance is short, or this is their first report, offer question 1 alone as a preview.
4. **Read the past.** For each question call `mentions_check_history` (free) with the brand and the question.
   Do this before the new checks, so the last entry really is the previous one.
5. **Run one `mentions_check` per question:** `mode: "all_live"`, `domain`, `region` and
   `include: ["sentiment"]`. If one returns `status: running`, collect it with `mentions_check_result`. Never
   start the same question twice. If credits run out, report on what finished.
6. **Build the report** as one self-contained page, or in the format the user asks for:
   - **Headline:** named in X of Y answers, and the change since last time.
   - **By engine:** questions named out of questions answered, and the usual position.
   - **By question:** one row each, one column per engine.
   - **Who is named instead,** counted over the answers that list brands.
   - **Pages cited most,** and how often the client's own site is one of them.
   - **What changed:** compare only a question and engine that answered both times, in the same mode and country.
   - **Where to act:** two or three points, labelled as the agency's view.
   - **Method:** the date, country, engines, one sample per question, and answers that couldn't be read.
7. **Tell the user** the headline, the credits used, and anything missing from the report.

## Rules

- Every number comes from a check. Leave a gap rather than fill it.
- An engine that failed, or has `surface_present: false` (it showed no AI answer), is "no answer". Keep it out of the totals.
- Give counts. Add a percentage only from 20 answers up.
- Being named is not being recommended, and neither measures traffic or sales.
- The report carries the agency's name. Don't add MentionsAPI branding or links to it.
- If the user hands you a client list, send only the brand, question, country and website a check needs.
