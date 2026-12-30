---
name: win-a-citation
description: Finds which pages Google's AI Overview, Google AI Mode and ChatGPT cite for one question, compares the strongest one with the user's page, and writes the changes that would make the user's page the better source. Use when a competitor's page is cited in an AI answer, when the user wants their page cited by ChatGPT or Google's AI answers, or asks why AI cites someone else.
---

# Win a citation

Uses the MentionsAPI connector for the live answers and your own web tools to read the pages. If the
connector's tools are missing, tell the user to connect MentionsAPI under Connectors (in Claude Code, `/mcp`), and stop.

## Steps

1. **Get three things:** the question as a customer would type it, the user's page that should be cited, and
   the brand name.
2. **State the cost and get a yes:** three checks, 85 credits in total.
3. **Record who is cited today.** Call `mentions_check` with the question, the brand, `domain` set to the
   user's site and `include: ["raw"]`, once for each mode: `ai_overview` (15), `ai_mode` (35),
   `chatgpt_live` (35). If a call returns `status: running`, collect it with `mentions_check_result`; don't
   run it again. This is the "before", so take it before the page changes.
4. **Choose the page to beat:** cited by the most engines, and the same kind of page as the user's. A forum
   thread or an outdated post is an easier target than an official reference. Say which you picked and why.
5. **Read both pages.** Note what the cited page has that the user's doesn't: a direct answer near the top,
   a subtopic, a number, a table, a date. Read the answer text too, to see which part of the page the engine
   used. If a page can't be read, ask the user to paste it.
6. **Write the changes**, ready to paste:
   - An opening paragraph of 40 to 60 words that answers the question in its first sentence.
   - Each missing section, with its heading.
   - Anything on the page that is out of date.
7. **Give the user:** who is cited now per engine, the page to beat, the two or three gaps that matter, the
   text, and a date at least a week after publishing to run the same three checks again (85 credits).

## Rules

- Never promise a citation. No engine publishes how it chooses sources, and links and reputation also count.
- Use only facts from the user's page, the user, or a source you name. Where a figure is needed and you
  don't have it, write `[ADD: your figure]`. Never copy the other page's wording.
- If the user's page is already as good, say so and don't invent gaps.
- An engine that failed, or has `surface_present: false`, is "no data", not "not cited".
- One re-check is a signal, not proof.
