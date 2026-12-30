---
name: pitch-snapshot
description: Makes a one-page snapshot of how a prospect stands in AI answers next to its competitors, for the opening of a new-business pitch. Use when the user is preparing a pitch, a prospect teardown or a sales one-pager on AI search, or asks how one company compares with its rivals in ChatGPT and Google's AI answers.
---

# Pitch snapshot

The page that opens the pitch: one headline, one table, three things to say. Uses the MentionsAPI
connector. If its tools are missing, tell the user to connect MentionsAPI under Connectors (in Claude Code, `/mcp`), and stop.

## Steps

1. **Collect:** the prospect and its website, two or three competitors the prospect would recognise, the
   country it sells in, and the agency name. Propose competitors if the user has none, and get them confirmed.
2. **Agree up to three buyer questions** that name no brand ("who is the best roofer for storm damage in Tulsa").
3. **State the cost and get a yes.** Each question is 165 credits, so three are 495. Competitors add nothing,
   because everyone is read from the same answers. Offer one question first if the balance is short.
4. **Run one `mentions_check` per question** for the prospect: `mode: "all_live"`, `domain`, `region` and
   `include: ["raw", "sentiment"]`. If one returns `status: running`, collect it with `mentions_check_result`.
   Never start the same question twice.
5. **Count.** For the prospect, use `mentioned`. For each competitor, look for its name in the `raw` text of
   every answer. Watch for names that are also common words, and for short forms of the name.
6. **Make the page,** one printable side:
   - **Headline:** "Acme is named in 4 of 17 AI answers. Globex is named in 13."
   - **Table:** a row per company, a column per engine.
   - **Where the prospect is missing:** the question, and who is named there.
   - **Pages behind those answers:** the ones cited most, and whether the prospect's site is among them.
   - **A line on method:** the date, the country, one sample per question.
7. **Write three talking points** for the user, separate from the page: the gap, where it shows most, and
   where you would start.

## Rules

- Every number is on the page and comes from a check.
- An engine that failed, or has `surface_present: false` (it showed no AI answer), is out of the count for every company.
- If the prospect is ahead, say so. Don't look for an angle that makes it seem behind.
- Don't promise rankings or citations, and don't quote outside statistics without a source.
- The page carries the agency's name. Don't add MentionsAPI branding or links to it.
