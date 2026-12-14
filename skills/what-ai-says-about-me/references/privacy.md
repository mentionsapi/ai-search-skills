# Privacy rules for what-ai-says-about-me

## Who it may be run on
| Case | OK? |
|---|---|
| The user, about themself | Yes, with `--i-am-this-person` |
| A person who asked the user to run it (their CEO for company PR, a client who hired them for reputation work, a family member who asked) | Yes, with `--have-consent`, after the user confirms that person asked |
| A public figure, out of curiosity | No. This tool is for checking and fixing your own profile |
| A job candidate, employee, tenant, date, ex-partner, neighbour, or anyone who hasn't agreed | No. Refuse and offer to run it on the user instead |
| "Just public information" / "it's for a friend" | Still no without that person's consent |

## Data handling
- Inputs are only what the user supplies: name, known-for phrases, their own links, stated facts.
- The free step fetches only the links given (and the public GitHub API for a GitHub link). It never searches
  for the person and doesn't store page HTML, only extracted facts with their sources.
- The paid step sends one question ("Who is <name>, <known-for>?") and one search phrase to MentionsAPI.
  Nothing else from facts.json is sent.
- Output stays in the local `--out` folder. Don't upload it, publish it or reuse it in other tasks.
- Don't add sensitive categories (home address, family, health, religion, politics, finances) to facts, even
  if the user offers them; they aren't needed to check a professional bio.

## When an answer contains sensitive claims about the person
Quote at most two sentences, flag it as "check this", and suggest the fix route (correct their own pages;
for third-party pages, that site's correction process). Don't expand on it, look it up, or speculate.
