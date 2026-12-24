# Contributing

Issues and pull requests are welcome.

## Ground rules

- Skills must stay dependency-free: Python 3.9+ standard library only.
- Each skill solves one specific problem. The free part must be useful on its own, with no API key.
- The live MentionsAPI step is optional. Its default run must fit in 300 credits, and `--dry-run` must show the cost.
- Agency skills are a second class (`ai-visibility-report`, `client-roster-check`, `pitch-check`): the live check is the product. The default run is a one-check preview that fits the free credits and writes the real output files. `--full` is explicit, and `--dry-run` shows the cost and the plan that covers it.
- Files an agency hands to a client are white-label: no MentionsAPI name or link in the `.html`, `.md` or `.csv`, and a "Method and limits" note at the end. HTML is one self-contained file with no JavaScript and no external requests.
- A client list is private. A skill sends only what a check needs (the question, the brand name, the country code) and never uploads a roster.
- Never ask users to paste an API key into a chat. Keys come from the `MENTIONSAPI_KEY` environment variable.
- Reports say what was and wasn't measured. AI answers vary between runs, so don't overclaim. An engine that gave no answer is "no answer captured", never "not named", and stays out of the totals.

## Layout

```
skills/<name>/SKILL.md        what the agent reads: inputs, workflow, rules
skills/<name>/scripts/        the scripts; _mentionsapi.py and _agency.py are generated, don't edit them
skills/<name>/references/     short notes the agent reads while interpreting results
skills/<name>/tests/          offline tests with fixtures
shared/mentionsapi_client.py  the API client every skill uses
shared/agency_kit.py          answer states, tallies and the Markdown/HTML building the agency skills share
```

## Working on a skill

```bash
git clone https://github.com/mentionsapi/ai-search-skills.git
cd ai-search-skills
python3 tools/sync_client.py      # after editing anything in shared/
python3 tools/run_tests.py        # every skill's offline tests (no network, no key)
python3 tools/build_manifests.py  # after adding a skill or changing a SKILL.md description
python3 tools/build_dist.py       # rebuild the Claude.ai zips in dist/
```

Tests must pass offline. Use saved HTML and trimmed API responses as fixtures.

## Security

See [SECURITY.md](SECURITY.md). Please don't open public issues for security reports.
