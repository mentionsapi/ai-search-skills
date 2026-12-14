# Reading the results

## Verdicts (per engine)
| Verdict | Meaning |
|---|---|
| Mostly right | Half or more of your stated facts appear in the answer |
| Partly right | Some of your facts appear |
| Doesn't know you | The answer says it has no or little information, and none of your facts appear beyond what was in the question |
| Unsure which person you are | The answer says several people share the name or asks which one is meant |
| May be describing someone else | None of your facts appear and the answer has signs of a namesake: another field (actress, footballer, professor), another city, or a full description that matches nothing you stated |
| Didn't name you | Google AI Overview didn't mention the name in the returned text |

"…, check the flagged details" is added when the answer also attaches companies or places you didn't list.

## Fact matching
- A fact is **confirmed** when its value appears in the answer (case-insensitive, legal suffixes like Inc/Ltd
  ignored, "co-founder" = "cofounder"). Roles split on "&", "/" and "and", so "Founder & CEO" is confirmed
  by "CEO". Locations split on commas: the city alone counts as **partly**.
- Facts that were in the question (the known-for phrase) are marked "was in the question": the engine may
  just be repeating it.
- When you stated facts yourself, only those are scored. Facts found on your pages still count as known, so
  they aren't flagged as errors.

## "Check this" flags
Companies after "CEO at / founder of / worked at", places after "based in / lives in / from", and field words
(actor, lawyer, professor…) that aren't in your facts, bios or known-for. They are often right (an old job you
didn't list) and sometimes a namesake's details. Check them; don't treat them as errors.

## Limits
- One run per engine. Answers vary between runs, days and countries (`--region`).
- Google AI Overview returns only the ~250 characters around the name, so missing facts there are weak evidence.
- The check is text matching, not understanding. A sentence like "she is not the CEO" still matches "CEO".
- Name-collision risk in the audit is a rough check against lists of common first and last names, not a lookup.
