# Security policy

## Reporting a vulnerability

Email **security@mentionsapi.com** with the subject line `SECURITY: ai-search-skills`. Please do not open public issues for security reports.

We will acknowledge receipt within 72 hours and aim to publish a fix or mitigation within 14 days for confirmed issues.

## Dependency surface

The handlers in this repository use only the Python standard library:

- `urllib.request`, `urllib.error` — HTTPS calls to `api.mentionsapi.com`
- `json` — request/response serialization
- `os` — reading the `MENTIONSAPI_KEY` environment variable

There are no third-party packages, no transitive dependencies, and no build step. The only network destination is `https://api.mentionsapi.com` — the base URL is **hardcoded**, so your `MENTIONSAPI_KEY` can never be transmitted to any other host.

## Credential handling

The skills read the API key from the `MENTIONSAPI_KEY` environment variable at call time. They do not cache the key, write it to disk, or log it. Failed requests return a structured error rather than raising, so the key cannot leak into a traceback.

## Client data in the agency skills

`ai-visibility-report`, `client-roster-check` and `pitch-check` work with client and prospect names, so they keep what leaves the machine to the minimum a check needs:

- A check sends one question, one brand name and a country code. Domains, agency names, client labels that differ from the brand, and any other roster column are used locally and never sent.
- A client roster is read from disk and stays there. No script uploads it.
- Results, reports and the list of check ids that lets an interrupted run resume are written under `runs/` (ignored by git). None of these files holds the API key.
- Reports are single HTML files with inline CSS, no JavaScript and no external requests. Text from the user and from AI answers is escaped, and only `http(s)` links are kept.

## Independence and trademarks

MentionsAPI is an independent service and is not affiliated with, endorsed by, or sponsored by OpenAI, Anthropic, Google, Microsoft, or Perplexity.
