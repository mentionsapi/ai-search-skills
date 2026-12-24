# Reading the pitch

What each number on `pitch.html`, `pitch.md` and `pitch.json` means, what it does not, and how to
turn it into talking points.

## One answer

The page is built from answers. One answer is one engine's reply to one question, asked once for
one brand. Three questions on six engines is up to 18 answers per brand.

Each answer ends up in one of these states:

| State | Meaning | Counts in totals |
|---|---|---|
| named | The answer mentioned the brand by name. | Yes |
| not named | The engine answered and did not mention the brand. | Yes |
| no AI answer shown | The engine gave no AI answer for that question. | No |
| no answer captured | The engine could not be read at that moment. | No |
| still running | The check had not finished. Re-run the command to collect it. | No |
| not run | The check never started (credits ran out, or the run was stopped). | No |

Only "named" and "not named" are answers. A missing answer is never treated as "not named", so
"8 of 17" means 17 answers were captured for that brand, not 18.

## How the comparison is built

Each brand is checked in its own run of the same questions, on the same day, in the same region.
So the prospect's "4 of 18" and a competitor's "13 of 18" come from separate answers to the same
questions, not from one shared answer. That is the fair way to compare (each brand gets the same
chance to be named), and it is also why the two numbers can move a little if the checks are run
again.

## The sections

**Headline.** The prospect's count next to the strongest competitor's: "named in 4 of 18 AI
answers; Globex Roofing in 13". When the two brands have a different number of captured
answers, both are written out ("in 8 of 17"). Other competitors follow in the line underneath.

**Engine by engine.** One row per brand. "Named in" is the brand's total. Each engine cell is the
questions where that engine named the brand out of the questions it answered ("1/3").

**Question by question.** One row per question, one column per brand: the engines that named the
brand out of the engines that answered ("1 of 6").

**Where the prospect is missing.** For each question, the engines that answered and did not name
the prospect, and the brands ChatGPT named in that answer. ChatGPT is the only engine that reports
which brands an answer names, so "named there" covers it alone and can include brands that are
not on the competitor list.

**Pages behind those answers.** Whether the prospect's own site is cited (needs `--domain`), and
the pages cited most in the answers that leave the prospect out. A page counts once per answer.
These are the places where a mention can be earned or a fact corrected. Nothing on the page says an
engine will change its answer.

## What it costs

| Run | Checks | Credits |
|---|---|---|
| Preview (the default): question 1, prospect only | 1 | 165 |
| Full pitch, 3 questions, no competitor | 3 | 495 |
| Full pitch, 3 questions, 1 competitor | 6 | 990 |
| Full pitch, 3 questions, 2 competitors | 9 | 1,485 |
| Full pitch, 3 questions, 3 competitors | 12 | 1,980 |

The rule is 165 credits per question per brand. A check that some engines fail to answer is charged
for the engines that answered. Results are saved in the run folder, so a re-run on the same day does
not spend again. A new dated folder is a new pitch and new checks.

## Writing the three talking points

The page is the measured part. The talking points are the agency's reading of it, and they are
labelled that way ("Our read").

1. **The gap.** Start from the headline. "You are named in 4 of the 18 answers we captured. Globex
   is named in 13."
2. **Where it shows.** Pick the question with the widest gap. "For 'how much does a new roof cost in
   Tulsa', none of the six assistants named you. ChatGPT named Initech and Globex."
3. **Where to start.** Use the pages. "Those answers lean on a cost guide and a local roundup. Your
   own site is cited in 2 of 18 answers. That is where we would begin."

Rules for all three:
- Every number is on the page. If it is not in `pitch.json`, it does not go in a talking point.
- No outside figures unless the user supplies the source: no market size, no traffic estimate, no
  share of buyers who use AI.
- Say what the agency would work on. Never say what will happen, by when, or by how much.
- If the prospect is ahead of its competitors, say so. A pitch that starts from an honest number
  is easier to stand behind in the room.

## Limits to state when presenting

- One sample per engine per question, on one day. AI answers change between days, places and
  people. With three questions, one answer moving changes the count.
- Three questions are a sample of what buyers ask, chosen for the pitch. They are not the whole
  market.
- Being named is not the same as being recommended, and neither measures clicks, traffic or sales.
- The full wording of each answer is not captured, and tone or sentiment is not measured.
- The engines are asked in one region. Signed-in or personalised answers are not measured.
- The page describes a date. It is not a forecast and promises nothing.
