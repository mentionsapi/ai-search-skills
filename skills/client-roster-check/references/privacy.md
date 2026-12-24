# Privacy: what leaves the machine

A roster file is a list of an agency's clients. It is the agency's own business who is on it.

## What stays local

- **The roster file.** `init_roster.py` and `roster_check.py` read it from disk. Neither uploads it,
  and nothing in this skill sends it to any service.
- **The domain** and any other column you add. Domains are only used on your machine. Extra
  columns are ignored and never read into a check.
- **The client label** (the `client` column), whenever the row has its own brand name. A row with
  an empty brand column uses the client name as the brand name, so in that case the name is sent
  as the brand.
- **The results.** `roster.html`, `roster.md`, `roster.json`, `roster.csv`, `history.json` and the
  saved answers are written under the output folder (`runs/client-roster-check/...` by default) and
  nowhere else.
- **The agency name** from `--agency`. It is printed on the roster files only.

## What a check sends

One request per roster row to `https://api.mentionsapi.com`, containing:

- the **question** from that row;
- the **brand name** from that row (the name looked for in the answers; the client name when the
  brand column is empty);
- the **country code** to ask from (the row's region, or `--region`);
- the fixed settings of the check (which engines, which fields to return).

That is all. Like any API call, each request also carries the API key from the `MENTIONSAPI_KEY`
environment variable, the name and version of this skill, and a request id (a one-way hash) that
lets a re-run join the check it already started instead of buying a new one. To see what would be
asked before anything is sent, run with `--dry-run`: it lists every planned check with its brand
and question and sends nothing.

## Rules for the assistant

- Never upload the roster, paste it into another tool, attach it to a message or put it in a
  shared or public place.
- Never add a client, a prospect or a competitor the user did not list.
- Don't look clients up on the web to "enrich" the roster. Work from the rows as given.
- Don't repeat the client list outside the run folder: not in commit messages, issue trackers,
  shared notes or public pages.
- If the user asks to check brands that are not their clients (prospects, competitors), that is
  their call to make. Use the `pitch-check` skill for a prospect.
- Never ask for the API key in chat. It belongs in the `MENTIONSAPI_KEY` environment variable.

## If the roster is in a repository

`runs/` is ignored by git in this repository. Keep the roster file out of version control too,
unless the repository is private and the user wants it there.
