# What docs_audit.py checks, and how to verify each result

Every check is a heuristic on raw HTML and plain-text files, fetched the way most AI fetchers fetch them
(no JavaScript). Open the URLs in the detail column before you put a FAIL in front of the user.

| Check id | Weight | PASS / WARN / FAIL rule | Common false results | How to verify |
|---|---|---|---|---|
| `llms_txt` | 12 | PASS: `/llms.txt` (site root, or the docs root such as `/docs/llms.txt`) returns 200, is text not HTML, ≥50 bytes. FAIL otherwise. | A site that serves its HTML 404 page with status 200 is caught (HTML is rejected). | Open `<site>/llms.txt`. It should be a Markdown list of docs links. |
| `llms_links` | 5 | Up to 8 links from llms.txt, spread evenly, fetched. PASS all 200; WARN ≥70%; FAIL below. | Links behind bot protection return 403 to scripts but work in a browser. | Open the broken ones in a browser. |
| `llms_full` | 5 | PASS: `/llms-full.txt` exists as text. WARN if missing. | Some platforms use another name (`/llms-ctx.txt`); not checked. | Open it; it should hold the docs text in one file. |
| `markdown_pages` | 4 | PASS: llms.txt links point to `.md` files, or `<quickstart>.md` returns Markdown. WARN otherwise. | Platforms that serve Markdown only with an `Accept: text/markdown` header. | Request a page with `.md` appended. |
| `robots_answer` | 15 | FAIL if robots.txt blocks (or partly blocks) any of OAI-SearchBot, ChatGPT-User, Claude-SearchBot, Claude-User, PerplexityBot, Perplexity-User, Googlebot, Bingbot on `/`, the docs folder or the docs page. | A rule meant for one folder (`/app/`) is fine and isn't flagged unless it covers the docs. | Read the quoted rule in the access table. |
| `robots_training` | 6 | WARN if GPTBot, ClaudeBot, Google-Extended, Applebot-Extended, CCBot or meta-externalagent are blocked. | A deliberate policy. Say so; don't call it an error. | — |
| `quickstart` | 15 | PASS: a docs page has an install command (npm/pnpm/yarn/bun, pip/uv/poetry, go get, cargo add, gem/bundle, composer, dotnet) and a code block, with the install in the first 3,000 characters (or first 40%) of the main content. WARN: code but far down, or code without an install command. FAIL: no code blocks on any page read. | REST-only APIs (curl, no SDK) get WARN; that's fair, but say a curl quickstart is fine if there's no SDK. Tabs that render code with JS. | Open the page named in the detail. |
| `signup_wall` | 10 | FAIL: a docs page redirects to a login URL, returns 401/403, or shows "request access" / "sign in to view" wording with no code. | 403 from bot protection, not a login wall: check in a browser. | Open the docs logged out, in a private window. |
| `js_only` | 10 | A page is JavaScript-only when its main text has <40 words, or <120 words with an empty app shell (`<div id="root"></div>`) and no code. FAIL when half or more of the pages are; WARN when some are. | Very short pages (a list of links). | View source: is the text in the HTML? |
| `frameworks` | 5 | Framework and language names in docs headings, nav links, URLs and llms.txt. PASS: 3+ stack groups (e.g. Next.js, Python, Go). WARN otherwise. | Mentions in a changelog. Products that aren't framework-specific. | Look for actual guides per framework. |
| `sdk_packages` | 5 | PASS: install commands name at least one package. | Global CLI installs (`npm i -g x-cli`) count too; the report lists them. | Check the package name is the one you want agents to write. |
| `openapi` | 4 | PASS: a link to `openapi*.json/yaml`, `swagger*.json/yaml`, `/openapi` or `/swagger` on a docs page or in llms.txt. | A spec that exists but isn't linked anywhere scores WARN. | Open the link. |
| `mcp` | 4 | PASS: "MCP server" / "Model Context Protocol" on a docs page or in llms.txt. | A page about MCP in general. | Read the sentence. |

## Score

Sum of weights: PASS earns the full weight, WARN half, FAIL zero. Checks that couldn't be run ("n/a") are left
out of the total, so a `--from-dir` run isn't penalised for what it can't test. The score is for prioritising and
comparing runs, not a benchmark.

## Which pages are read

The docs index, up to 2 quickstart-like pages, then one page per framework group in this order: Next.js,
Python, Node, React, Go, Ruby, PHP, Java, .NET, Rust, then the rest. Links come from the docs index and from
llms.txt (including a docs-level llms.txt it links to). `--max-pages` (default 10) caps it.

## Tasks

`tasks.txt` holds 5 prompts: one per covered stack for the top 3 stacks in the order above (Next.js first), then
generic ones ("best <category> for a small SaaS startup", "I'm vibe coding an MVP..."). Generic words at the end
of the category (API, service, library, SDK, platform, tool) are dropped inside framework tasks, so
"transactional email API" becomes "Add transactional email to my Next.js 15 app router project". Tasks never
name a product: they should read like a developer who hasn't decided yet.
