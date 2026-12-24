# Reading the report

What each number in `report.html`, `report.md`, `report.json` and `report.csv` means, and what it
does not.

## One answer

A report is built from answers. One answer is one engine's reply to one question, asked once.
Five questions on six engines is up to 30 answers.

Each answer ends up in one of these states:

| State | Meaning | Counts in totals |
|---|---|---|
| named (`#2`) | The answer mentioned the brand by name. The number is its position. | Yes |
| not named | The engine answered and did not mention the brand. | Yes |
| no AI answer shown | The engine gave no AI answer for that question (common for Google AI Overview). | No, reported separately |
| no answer captured | The engine could not be read at that moment. | No |
| still running | The check had not finished when the report was written. Re-run the command to collect it. | No |
| not run | The check never started (credits ran out, or the run was stopped). | No |

Only "named" and "not named" are answers. Everything else is missing data. A missing answer is never
treated as "not named", so a total such as "12 of 27" means 27 answers were captured, not 30.

## Position

Position is the brand's place in the order the answer presents brands: 1 is first. It shows order,
not a recommendation, and an answer can name a brand first and still prefer another.

"Typical position" in the engine table is the median position over the answers from that engine that
named the brand. It is blank when the engine never named it.

## The sections

**Headline.** Named in X of Y answers, across every engine that answered. A percentage is added only
from 20 answers up; below that the counts are the honest form.

**Engine by engine.** For each engine: the questions where it named the brand out of the questions
it answered, the typical position, and what is missing.

**Question by question.** One row per question, one column per engine, and "Named on" for that
question. The excerpts under the table are a short piece of text around the brand name, from the
answer that placed it highest. The engines do not return the full answer text.

**Other brands named.** Brands the answers named other than the client. Only ChatGPT reports which
brands an answer names, so this list covers that one engine and is counted over its answers
("3 of 5"). It does not list brands for every answer, so an empty list is not proof that no other
brand was mentioned.

**Sources the answers cite.** Whether the client's own site is cited (needs `--domain`), the other
sites cited most, and the most-cited pages on them. A site or page counts once per answer, however
many times that answer links to it.

**Head to head** (with `--competitor`). The client and each competitor on the same questions. Each
brand is checked in its own run, so two brands' numbers come from separate answers to the same
question, not from one shared answer. Each cell is the questions where that engine named the brand
out of the questions it answered.

**What changed.** Compares with an earlier `report.json` for the same brand. Only answers that both
reports captured are compared (same question, same engine, answered both times), so an engine that
failed last month cannot look like a gain this month. "Now named" and "No longer named" list the
answers that flipped.

**Where to act.** Questions where no engine that answered named the brand, and the pages cited in
the answers that left the brand out. Those pages are where a mention can be earned or a fact
corrected. Nothing in the report guarantees that an engine will change its answer.

## What it costs

| Run | Checks | Credits |
|---|---|---|
| Preview (the default) | 1 | 165 |
| Full report, 5 questions | 5 | 825 |
| Full report, 10 questions | 10 | 1,650 |
| `--with-grok` | +1 per question | +35 per question |
| `--competitor NAME` | +1 per question, per competitor | +165 per question, per competitor |

A check that some engines fail to answer is charged for the engines that answered. Results are
saved in the run folder, so a re-run on the same day does not spend again. A new dated folder is a
new report and new checks.

## Limits to state when presenting results

- One sample per engine per question. AI answers change between days, places and people. Treat one
  report as a snapshot and read the direction across several.
- The engines are asked in one region (`--region`, default US). Signed-in or personalised answers
  are not measured and can differ.
- The full wording of each answer is not captured, and tone or sentiment is not measured.
- Being named is not the same as being recommended, and neither is a measure of clicks, traffic or
  sales.
- "Other brands named" covers ChatGPT only.
- Small numbers: with 5 questions, one answer moving is a visible change. Say the counts.
