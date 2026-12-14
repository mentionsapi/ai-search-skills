# Contributing

Issues and pull requests are welcome.

## Ground rules

- Skills must stay dependency-free: Python 3.8+ standard library only.
- Each skill solves one specific problem. The free part must be useful on its own, with no API key.
- The live MentionsAPI step is optional. Its default run must fit in 300 credits, and `--dry-run` must show the cost.
- Never ask users to paste an API key into a chat. Keys come from the `MENTIONSAPI_KEY` environment variable.
- Reports say what was and wasn't measured. AI answers vary between runs, so don't overclaim.

## Layout

```
skills/<name>/SKILL.md        what the agent reads: inputs, workflow, rules
skills/<name>/scripts/        the scripts; _mentionsapi.py is generated, don't edit it
skills/<name>/references/     short notes the agent reads while interpreting results
skills/<name>/tests/          offline tests with fixtures
shared/mentionsapi_client.py  the API client every skill uses
```

## Working on a skill

```bash
git clone https://github.com/mentionsapi/ai-search-skills.git
cd ai-search-skills
python3 tools/sync_client.py      # after editing shared/mentionsapi_client.py
python3 tools/run_tests.py        # every skill's offline tests (no network, no key)
python3 tools/build_manifests.py  # after adding a skill or changing a SKILL.md description
python3 tools/build_dist.py       # rebuild the Claude.ai zips in dist/
```

Tests must pass offline. Use saved HTML and trimmed API responses as fixtures.

## Security

See [SECURITY.md](SECURITY.md). Please don't open public issues for security reports.
