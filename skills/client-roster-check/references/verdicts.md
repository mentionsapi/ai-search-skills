# Verdicts, the call-first list and changes

How each line of the roster is worked out, and what it can and cannot tell you.

## One client, six engines

Every roster row is one check: one question, asked once on six AI engines (ChatGPT, Gemini,
Perplexity, Google AI Overview, Google AI Mode, Microsoft Copilot). For each engine the answer is
one of:

| State | Meaning | Counts for the verdict |
|---|---|---|
| named (`#2`) | The answer mentioned the brand by name. The number is its position. | Yes |
| not named | The engine answered and did not mention the brand. | Yes |
| no AI answer shown | The engine gave no AI answer for that question. | No |
| no answer captured | The engine could not be read at that moment. | No |
| still running | The check had not finished. Re-run the command to collect it. | No |
| not run | The check never started (credits ran out, or the run was stopped). | No |

Only "named" and "not named" are answers. A missing answer is never treated as "not named".

## The verdict

The verdict counts the engines that answered.

| Verdict | With all six engines answering | In general |
|---|---|---|
| Strong | named on 5 or 6 | named on at least five in six of the engines that answered |
| Holding | named on 3 or 4 | named on at least half |
| Slipping | named on 1 or 2 | named on fewer than half, but at least one |
| Invisible | named on 0 | named on none |

When an engine gives no answer, the same proportions apply to the engines that did. Named on 4 of 5
is Holding; named on 5 of 5 is Strong. If fewer than three engines answered there is not enough to
go on and the client gets "No verdict".

"Named on" in the roster always shows both numbers ("3 of 6 engines", "0 of 5 engines"), so a
verdict that rests on fewer engines is visible.

## Several questions for one client

Rows that share a client name are rolled up into one line. An engine counts as naming the client
when it named the brand in at least half of that client's questions it answered. The engine grid
then shows the count ("1 of 2") instead of a position, and "Questions asked" lists every row.

## Best position

The best position any engine gave the brand across the client's questions, with the engine
("#1 on Google AI Mode"). Position is the brand's place in the order the answer presents brands;
1 is first. It shows order, not a recommendation.

## Others named

Other brands named in the client's ChatGPT answers, most-named first, up to three. ChatGPT is the
only engine that reports which brands an answer names, and it does not do so for every answer.

## Since last check

Each run is saved to `history.json` next to the dated run folders. The next run compares every
client with its own previous entry, engine by engine, and only on engines that answered both times.
So an engine that failed last week cannot show up as a gain this week, and an engine that fails
this week is not a loss.

- "Lost Gemini and Microsoft Copilot": those engines named the client last time and did not this time.
- "Gained ChatGPT": the reverse.
- "No change", "First check", or "Nothing to compare" (no engine answered both times).
- "(questions changed)" is added when the client's questions are not the ones asked last time. The
  comparison is then between different questions; read it with that in mind.

## Call first

A client is on the list when any of these holds:
- its verdict is Invisible;
- its verdict is Slipping;
- it lost two or more engines since its last check, whatever its verdict.

The order is Invisible first, then clients that lost two or more engines, then Slipping. Clients
with no verdict are listed underneath with the reason, and are not on the list.

## What it costs

| Run | Checks | Credits |
|---|---|---|
| Preview (the default) | 1 (row 1) | 165 |
| Full roster, 10 rows | 10 | 1,650 |
| Full roster, 20 rows | 20 | 3,300 |
| Full roster, 50 rows | 50 | 8,250 |

A check that some engines fail to answer is charged for the engines that answered. Results are
saved in the run folder, so running the same command again on the same day does not spend again. A
new dated folder is a new run and new checks. One run takes up to 200 rows.

## Limits to state when presenting results

- One sample per engine per question. AI answers change between days, places and people. A single
  lost engine can be noise; that is why the call-first list waits for two.
- One question stands in for the client. A client can be named for one question and absent for the
  next. Use more rows for clients that matter most, or the `ai-visibility-report` skill for a full
  picture of one client.
- Being named is not the same as being recommended, and neither measures clicks, traffic or sales.
- The full wording of each answer is not captured, and tone or sentiment is not measured.
- A verdict describes a date. It is not a forecast and promises nothing.
