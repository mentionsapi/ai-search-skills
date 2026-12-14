#!/usr/bin/env python3
"""
docs_audit.py - how easy is it for an AI coding agent to pick and use your developer product?

Free, no API key. Fetches your homepage, docs, robots.txt and llms.txt and checks what a coding agent
(ChatGPT, Claude, Cursor, Copilot) runs into: llms.txt / llms-full.txt, robots.txt rules for AI
crawlers and agents, a copy-paste quickstart, frameworks covered, OpenAPI spec, MCP server, SDK
packages, signup walls and JavaScript-only docs pages.

Writes to --out:
  agent_readiness.md    score, pass/fail checks and a fix list
  agent_readiness.json  the same for agents and for default_stack.py
  tasks.txt             5 developer tasks, phrased the way developers prompt, for default_stack.py

Usage:
  python3 docs_audit.py --product Resend --site https://resend.com --category "transactional email API"
  python3 docs_audit.py --product Resend --site resend.com --docs https://resend.com/docs \\
      --category "transactional email API" --competitor Postmark=postmarkapp.com --competitor SendGrid
  python3 docs_audit.py ... --from-dir saved/   # saved HTML/txt files + _urls.json (no fetching)
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402
import robots_ai  # noqa: E402
import stack_parse as sp  # noqa: E402

SKILL = "ai-default-stack"
CHECK_UA = "Mozilla/5.0 (compatible; ai-default-stack/1.0; +https://github.com/mentionsapi/ai-search-skills)"

QUICKSTART_RX = re.compile(r"quick-?start|getting-started|get-started|introduction|/intro\b|install|setup", re.I)
GATE_RX = re.compile(r"request (?:early )?access|sign in to (?:view|continue|see)|log ?in to (?:view|continue|see)|"
                     r"sign up to (?:view|see|continue)|join the waitlist|available to customers only|"
                     r"contact (?:us|sales) (?:for|to get) access|you must be logged in", re.I)
LOGIN_URL_RX = re.compile(r"/(?:login|log-in|signin|sign-in|sso|auth/|account/login|users/sign_in)", re.I)
OPENAPI_HREF_RX = re.compile(r"openapi[\w.-]*\.(?:json|ya?ml)|swagger[\w.-]*\.(?:json|ya?ml)|/openapi\b|/swagger\b",
                             re.I)
SHELL_RX = re.compile(r'<div[^>]+id=["\'](?:root|app|__next|__nuxt|svelte)["\'][^>]*>\s*</div>|\bng-app\b', re.I)
MCP_RX = re.compile(r"\bmcp server\b|model context protocol|\bmcp\b(?=[^.]{0,40}(?:server|tool|client|cursor|claude))",
                    re.I)

# check id -> (label, weight). Weights reflect how much each one changes what a coding agent can do.
CHECKS = {
    "llms_txt": ("llms.txt present", 12),
    "llms_links": ("llms.txt links work", 5),
    "llms_full": ("llms-full.txt present", 5),
    "markdown_pages": ("Docs pages available as Markdown", 4),
    "robots_answer": ("AI search and agent fetchers allowed", 15),
    "robots_training": ("AI training crawlers allowed", 6),
    "quickstart": ("Copy-paste quickstart near the top", 15),
    "signup_wall": ("No signup wall before code", 10),
    "js_only": ("Docs text in raw HTML (not JavaScript-only)", 10),
    "frameworks": ("Frameworks and languages covered", 5),
    "sdk_packages": ("SDK packages named in install commands", 5),
    "openapi": ("OpenAPI spec linked", 4),
    "mcp": ("MCP server mentioned", 4),
}
FIXES = {
    "llms_txt": "Publish /llms.txt: a short Markdown index of your docs (title, one-line summary, links to the "
                "quickstart, framework guides and API reference). Coding agents and AI search read it first.",
    "llms_links": "Fix the broken links in llms.txt. An agent that follows a dead link gives up or guesses.",
    "llms_full": "Publish /llms-full.txt with the full docs text in one file, so an agent can load everything "
                 "in one fetch (most docs platforms can generate it).",
    "markdown_pages": "Serve each docs page as Markdown too (page URL + .md). Agents get clean text and code "
                      "without navigation noise.",
    "robots_answer": "Allow AI search and user-triggered agents in robots.txt (OAI-SearchBot, ChatGPT-User, "
                     "Claude-SearchBot, Claude-User, PerplexityBot, Perplexity-User) at least on /docs. Blocked "
                     "pages can't be read or cited when a developer asks.",
    "robots_training": "Decide deliberately about training crawlers (GPTBot, ClaudeBot, Google-Extended, CCBot). "
                       "Models answer many coding questions from memory; docs kept out of training are less "
                       "likely to be the default the model reaches for.",
    "quickstart": "Put a copy-paste quickstart at the top of the docs: the install command (npm i / pip install) "
                  "and a complete, runnable snippet, before any concepts.",
    "signup_wall": "Make the docs and quickstart readable without logging in. Agents can't sign up; a gate means "
                   "they recommend a tool whose docs they can read.",
    "js_only": "Server-render docs pages (or pre-render to static HTML). In the raw HTML the pages have almost no "
               "text, so fetchers that don't run JavaScript see an empty page.",
    "frameworks": "Add framework guides for the stacks developers prompt about (Next.js, Python/FastAPI, Node/Express, "
                  "Go). Agents match the task's framework to a guide.",
    "sdk_packages": "Show the install command with your package name on the quickstart and framework pages, so the "
                    "package name is what the agent writes.",
    "openapi": "Link an OpenAPI spec from the docs (and llms.txt). Agents use it to write correct requests.",
    "mcp": "Ship and document an MCP server (or say clearly that you have one). Developers wire tools into their "
           "coding agent through MCP.",
}


# ─── fetching (live or from saved files) ──────────────────────────────────────

def norm_url(url):
    p = urlsplit(url if "//" in url else "https://" + url)
    netloc = p.netloc.lower()
    netloc = netloc[4:] if netloc.startswith("www.") else netloc
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https", netloc, path, "", ""))


class Fetcher:
    """GET pages live (polite: delay + page cap) or look them up in a --from-dir folder."""

    def __init__(self, from_dir=None, delay=0.3, timeout=20, cap=40):
        self.from_dir, self.delay, self.timeout, self.cap = from_dir, delay, timeout, cap
        self.count, self.saved = 0, {}
        if from_dir:
            with open(os.path.join(from_dir, "_urls.json"), encoding="utf-8") as f:
                mapping = json.load(f)
            for name, url in mapping.items():
                self.saved[norm_url(url)] = (os.path.join(from_dir, name), url)

    def get(self, url, max_bytes=3_000_000, ua=None):
        if self.from_dir:
            hit = self.saved.get(norm_url(url))
            if not hit:
                return dict(status=None, url=url, final=url, text="", headers={}, error="not in saved files")
            with open(hit[0], encoding="utf-8", errors="replace") as f:
                return dict(status=200, url=url, final=hit[1], text=f.read(), headers={}, error=None)
        if self.count >= self.cap:
            return dict(status=None, url=url, final=url, text="", headers={}, error="page cap reached")
        if self.count:
            time.sleep(self.delay)
        self.count += 1
        r = m.fetch(url, timeout=self.timeout, max_bytes=max_bytes, ua=ua)
        for _ in range(3):  # urllib before Python 3.11 doesn't follow 308 redirects
            loc = {k.lower(): v for k, v in (r["headers"] or {}).items()}.get("location")
            if r["status"] not in (301, 302, 303, 307, 308) or not loc:
                break
            r = m.fetch(urljoin(r["url"], loc), timeout=self.timeout, max_bytes=max_bytes, ua=ua)
        return dict(status=r["status"], url=url, final=r["url"], text=r["text"], headers=r["headers"],
                    error=r["error"])

    def saved_urls(self):
        return [u for _, u in self.saved.values()]


def looks_html(text):
    head = (text or "")[:600].lower()
    return "<html" in head or "<!doctype html" in head or "<head" in head


def page_links(html, base):
    out = []
    for href, inner in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\'#]+)[^"\']*["\'][^>]*>(.*?)</a>', html or ""):
        if href.startswith(("mailto:", "javascript:", "tel:")):
            continue
        out.append((urljoin(base, href.strip()), m.strip_html(inner)[:120]))
    return out


def md_links(text, base):
    return [urljoin(base, u) for u in re.findall(r"\]\((https?://[^)\s]+|/[^)\s]*)\)", text or "")]


def main_html(html):
    """The <main> or <article> part of a page when there is one (keeps sidebar nav out of the text)."""
    for tag in ("main", "article"):
        mt = re.search(r"(?is)<%s\b[^>]*>(.*)</%s>" % (tag, tag), html or "")
        if mt and len(m.strip_html(mt.group(1))) > 200:
            return mt.group(1)
    mt = re.search(r"(?is)<body\b[^>]*>(.*)</body>", html or "")
    return mt.group(1) if mt else (html or "")


def code_blocks(html):
    blocks = re.findall(r"(?is)<pre\b[^>]*>(.*?)</pre>", html or "")
    if not blocks:  # some docs render code as <code> with line breaks only
        blocks = [b for b in re.findall(r"(?is)<code\b[^>]*>(.*?)</code>", html or "") if "\n" in b or "<br" in b]
    return [m.strip_html(re.sub(r"(?i)<br\s*/?>", "\n", re.sub(r"(?i)</(?:div|span|p)>\s*", "\n", b)))
            for b in blocks]


# ─── discovery ────────────────────────────────────────────────────────────────

def root_of(url):
    p = urlsplit(url)
    return f"{p.scheme or 'https'}://{p.netloc}"


def find_docs_url(home_html, site):
    cands = []
    for url, text in page_links(home_html, site):
        p = urlsplit(url)
        if not m.same_site(url, site):
            continue
        host_hit = re.match(r"(?:docs|developers?|dev)\.", p.netloc.lower())
        path_hit = re.match(r"^/(?:docs?|documentation|developers?|reference)(?:/|$)", p.path.lower())
        text_hit = re.fullmatch(r"(?i)\s*(docs|documentation|developers?|api docs|api reference)\s*", text or "")
        if host_hit or path_hit or text_hit:
            score = (3 if host_hit or path_hit else 0) + (2 if text_hit else 0) - len(p.path) / 100
            cands.append((score, url))
    if cands:
        return sorted(cands, reverse=True)[0][1]
    return None


def docs_scope(docs_url):
    p = urlsplit(docs_url)
    first = [s for s in p.path.split("/") if s][:1]
    prefix = "/" + first[0] if first and not re.match(r"(?:docs|developers?|dev)\.", p.netloc) else "/"
    return p.netloc.lower(), prefix


def in_scope(url, scope):
    p = urlsplit(url)
    return p.netloc.lower() == scope[0] and (scope[1] == "/" or p.path == scope[1] or
                                             p.path.startswith(scope[1].rstrip("/") + "/"))


def pick_docs_pages(docs_url, docs_html, extra_links, max_pages):
    """Up to 2 quickstart pages, then one page per framework group (most-prompted stacks first)."""
    scope = docs_scope(docs_url)
    seen, quick, by_group = {norm_url(docs_url)}, [], {}
    links = page_links(docs_html, docs_url) + [(u, "") for u in extra_links]
    for url, text in links:
        url = url.split("#")[0].split("?")[0]
        if url.endswith(".md"):
            url = url[:-3]
        n = norm_url(url)
        if n in seen or not in_scope(url, scope):
            continue
        seen.add(n)
        hay = urlsplit(url).path + " " + (text or "")
        fws = sp.detect_frameworks(hay)
        if fws:
            for g in {sp.FW_GROUP[f] for f in fws}:
                by_group.setdefault(g, []).append(url)
        elif QUICKSTART_RX.search(hay):
            quick.append(url)
    def quick_rank(u):  # a page that IS a quickstart beats an index of quickstarts
        last = [x for x in urlsplit(u).path.lower().split("/") if x][-1:] or [""]
        order = ["quickstart", "quick-start", "getting-started", "get-started", "installation", "install", "setup"]
        return (order.index(last[0]) if last[0] in order else len(order), len(u))
    picked = sorted(quick, key=quick_rank)[:2]
    for g in sp.ordered_groups(by_group):
        if len(picked) >= max_pages - 1:
            break
        url = sorted(by_group[g], key=len)[0]
        if url not in picked:
            picked.append(url)
    return picked


# ─── analysis ─────────────────────────────────────────────────────────────────

def analyse_page(page):
    html = page["text"]
    main = main_html(html)
    text = m.strip_html(main)
    blocks = code_blocks(main)
    installs = sp.install_commands("\n".join(blocks)) or sp.install_commands(text)
    first_install = None
    for _, _, raw in installs:
        pos = text.find(raw.split()[0] + " " + raw.split()[1]) if len(raw.split()) > 1 else -1
        if pos >= 0:
            first_install = pos if first_install is None else min(first_install, pos)
    words = len(text.split())
    return {
        "url": page["url"], "final_url": page.get("final") or page["url"], "status": page["status"],
        "title": m.html_title(html), "words": words, "code_blocks": len(blocks),
        "installs": [{"ecosystem": e, "packages": p, "command": r} for e, p, r in installs],
        "install_near_top": first_install is not None and (first_install < 3000 or first_install < len(text) * 0.4),
        "gate": bool(GATE_RX.search(text)) and not blocks and words < 300,  # real gate pages are short
        "login_redirect": bool(LOGIN_URL_RX.search(urlsplit(page.get("final") or "").path or "")),
        "js_only": page["status"] == 200 and looks_html(html) and (
            words < 40 or (words < 120 and not blocks and bool(SHELL_RX.search(html)))),
        "openapi_links": sorted({u for u, _ in page_links(html, page["url"]) if OPENAPI_HREF_RX.search(u)})[:5],
        "mentions_openapi": bool(re.search(r"\bopenapi\b|\bswagger\b", text, re.I)),
        "mentions_mcp": bool(MCP_RX.search(text)),
        "fw_text": " ".join(t for _, t in m.html_headings(html, "123")) + " " +
                   " ".join(urlsplit(u).path + " " + t for u, t in page_links(html, page["url"])),
        "head_text": text[:4000],
    }


def check(status, detail):
    return {"status": status, "detail": detail}


def run_checks(ctx):
    """ctx: dict with llms, llms_full, llms_links, md_page, robots_rows, pages (analysed). Returns checks."""
    res = {}
    llms = ctx["llms"]
    if llms is None:
        res["llms_txt"] = check("unknown", "not checked (not in saved files)")
    elif llms.get("ok"):
        res["llms_txt"] = check("pass", f"{llms['url']} ({llms['bytes']:,} bytes, {llms['links']} links)" +
                                (f"; docs index: {llms['nested']}" if llms.get("nested") else ""))
    else:
        res["llms_txt"] = check("fail", f"no llms.txt found ({llms.get('why', 'not found')})")

    links = ctx["llms_links"]
    if ctx.get("from_dir") and llms and llms.get("ok"):
        res["llms_links"] = check("unknown", "not checked in --from-dir mode")
    elif not links:
        res["llms_links"] = check("unknown", "no llms.txt links to test")
    else:
        ok = sum(1 for r in links if r["status"] == 200)
        known = [r for r in links if r["status"] is not None]
        if not known:
            res["llms_links"] = check("unknown", "links not fetched")
        else:
            broken = [r["url"] for r in known if r["status"] != 200]
            st = "pass" if not broken else ("warn" if ok >= len(known) * 0.7 else "fail")
            res["llms_links"] = check(st, f"{ok}/{len(known)} sampled links return 200" +
                                      (f"; broken: {', '.join(broken[:3])}" if broken else ""))

    full = ctx["llms_full"]
    if full is None:
        res["llms_full"] = check("unknown", "not checked")
    else:
        same = bool(full.get("ok") and llms and llms.get("ok") and full["text"].strip() == llms["text"].strip())
        if same:
            res["llms_full"] = check("warn", f"{full['url']} returns the same content as llms.txt, not the full docs")
        else:
            res["llms_full"] = (check("pass", f"{full['url']} ({full['bytes']:,} bytes)") if full.get("ok")
                                else check("warn", "no llms-full.txt"))

    md = ctx["md_page"]
    if md is None:
        res["markdown_pages"] = check("unknown", "not checked")
    else:
        res["markdown_pages"] = (check("pass", md["detail"]) if md["ok"] else check("warn", md["detail"]))

    rows = ctx["robots_rows"]
    if all(r["status"] == "unknown" for r in rows):
        res["robots_answer"] = check("unknown", "robots.txt not checked")
        res["robots_training"] = check("unknown", "robots.txt not checked")
    else:
        ans = [r["token"] for r in rows if r["role"] == "answer" and r["status"] != "allowed"]
        trn = [r["token"] for r in rows if r["role"] == "training" and r["status"] != "allowed"]
        res["robots_answer"] = (check("fail", "blocked or partly blocked: " + ", ".join(ans)) if ans
                                else check("pass", "all AI search and agent fetchers allowed on the homepage and docs"))
        res["robots_training"] = (check("warn", "blocked or partly blocked: " + ", ".join(trn)) if trn
                                  else check("pass", "training crawlers allowed"))

    pages = [p for p in ctx["pages"] if p["status"] == 200]
    if not pages:
        for cid in ("quickstart", "signup_wall", "js_only", "frameworks", "sdk_packages", "openapi", "mcp"):
            res[cid] = check("unknown", "no docs pages could be read")
        if any(p["status"] in (401, 403) for p in ctx["pages"]):
            res["signup_wall"] = check("fail", "docs returned 401/403 to a plain fetch (login wall or bot block)")
        return res

    qs = [p for p in pages if p["installs"] and p["code_blocks"]]
    near = [p for p in qs if p["install_near_top"]]
    if near:
        # prefer an SDK install with real code over a global CLI install
        glue = ctx.get("glue", set())

        def sdk_install(p):  # the first install that isn't only framework/glue packages
            return next((i for i in p["installs"] if any(pk not in glue for pk in i["packages"])), p["installs"][0])
        best = sorted(near, key=lambda p: (" -g" in sdk_install(p)["command"], -p["code_blocks"]))[0]
        res["quickstart"] = check("pass", f"{best['url']}: `{sdk_install(best)['command'][:60]}` plus "
                                          f"{best['code_blocks']} code block(s)")
    elif qs:
        res["quickstart"] = check("warn", f"install command and code found on {qs[0]['url']}, but far down the page")
    elif any(p["code_blocks"] for p in pages):
        bare = [p["url"] for p in pages if QUICKSTART_RX.search(urlsplit(p["url"]).path) and not p["code_blocks"]]
        res["quickstart"] = check("warn", "code blocks found, but no install command (npm i / pip install / go get)" +
                                  (f"; quickstart pages with no code in the raw HTML (likely rendered by JavaScript): "
                                   f"{', '.join(bare[:2])}" if bare else ""))
    else:
        res["quickstart"] = check("fail", f"no code blocks on the {len(pages)} docs page(s) read")

    gated = [p["url"] for p in ctx["pages"] if p["login_redirect"] or p["gate"] or p["status"] in (401, 403)]
    res["signup_wall"] = (check("fail", "login, access request or 401/403 on: " + ", ".join(gated[:3])) if gated
                          else check("pass", f"{len(pages)} docs page(s) readable without logging in"))

    js = [p["url"] for p in pages if p["js_only"]]
    res["js_only"] = (check("fail" if len(js) >= max(1, len(pages) // 2) else "warn",
                            f"{len(js)}/{len(pages)} page(s) have almost no text in raw HTML: " + ", ".join(js[:3]))
                      if js else check("pass", f"all {len(pages)} docs page(s) have their text in the raw HTML"))

    fws = ctx["frameworks"]
    names = [sp.FW_LABEL[k] for k, _ in fws.most_common()]
    groups = {sp.FW_GROUP[k] for k in fws}
    res["frameworks"] = (check("pass", ", ".join(names[:10])) if len(groups) >= 3 else
                         check("warn", (", ".join(names) or "none detected") + " (fewer than 3 stacks)"))

    pk = [(e, p) for e, p in ctx["packages"] if p not in ctx.get("glue", set())]
    res["sdk_packages"] = (check("pass", ", ".join(f"{p} ({e})" for e, p in pk[:8])) if pk
                           else check("warn", "no install command names a package"))

    oa = list(dict.fromkeys(sorted({u for p in pages for u in p["openapi_links"]}) + ctx.get("openapi_extra", [])))
    res["openapi"] = (check("pass", ", ".join(oa[:3])) if oa else
                      check("warn", "OpenAPI mentioned but no spec link found" if any(p["mentions_openapi"] for p in pages)
                            else "no OpenAPI spec link found"))
    mcp_hit = [p["url"] for p in pages if p["mentions_mcp"]] + (["llms.txt"] if ctx.get("llms_mcp") else [])
    res["mcp"] = (check("pass", "mentioned on " + ", ".join(mcp_hit[:3])) if mcp_hit
                  else check("warn", "no MCP server mentioned on the pages read"))
    return res


def score(checks):
    got = total = 0.0
    for cid, (_, weight) in CHECKS.items():
        st = checks.get(cid, {}).get("status", "unknown")
        if st == "unknown":
            continue
        total += weight
        got += {"pass": 1.0, "warn": 0.5, "fail": 0.0}[st] * weight
    return round(100 * got / total) if total else None


def fix_list(checks):
    order = {"fail": 0, "warn": 1}
    bad = [(order[c["status"]], -CHECKS[cid][1], cid) for cid, c in checks.items() if c["status"] in order]
    return [(cid, checks[cid]["status"], FIXES[cid]) for _, _, cid in sorted(bad)]


# ─── tasks ────────────────────────────────────────────────────────────────────

GENERIC_WORDS = {"api", "apis", "service", "services", "provider", "providers", "platform", "library",
                 "libraries", "sdk", "sdks", "tool", "tools", "software", "solution", "solutions", "system",
                 "package", "framework"}

FW_TEMPLATES = {
    "nextjs": "Add {core} to my Next.js 15 app router project. Which {noun} should I use? Show me the code.",
    "react": "I have a React + Vite app. What's the simplest way to add {core}? Give me the install command and code.",
    "python": "What's the easiest way to add {core} to a Python FastAPI app?",
    "node": "I'm building an Express API in Node.js. Set up {core} with the simplest {noun} and show the code.",
    "go": "Set up {core} in a Go web service. Which {noun} or library should I use?",
    "ruby": "Add {core} to my Rails 8 app. Which gem or {noun} do you recommend?",
    "php": "Add {core} to a Laravel app. Which {noun} should I use? Show the setup.",
    "workers": "Add {core} to a Cloudflare Workers project. Which {noun} works there? Show the code.",
    "react_native": "Add {core} to my Expo React Native app. Which {noun} should I use?",
}
GENERIC_TEMPLATES = [
    "What's the best {category} for a small SaaS startup? I want a free tier and a good SDK.",
    "I'm vibe coding an MVP with an AI coding agent. Pick {article} {category} and wire it up end to end.",
    "Which {category} do most developers use in {year}, and how do I get started?",
]


def split_category(category):
    words = category.split()
    noun = None
    while len(words) > 1 and words[-1].lower().strip(".") in GENERIC_WORDS:
        noun = words.pop()
    core = " ".join(words) or category
    if noun is None:
        noun = "tool"
    return core, (noun if noun.isupper() else noun.lower())


def make_tasks(category, frameworks, n=5, year=None):
    """n developer tasks: one per detected framework group (top 3), then generic ones."""
    year = year or datetime.date.today().year
    core, noun = split_category(category)
    # Most-prompted stacks first; counts only decide whether a stack is covered at all.
    groups = {sp.FW_GROUP[k] for k in frameworks}
    if len(groups) < 2:  # thin framework coverage: still test the stacks developers prompt about most
        groups |= {"nextjs", "python"}
    groups = sp.ordered_groups(groups)
    tasks = []
    for g in groups:
        if len(tasks) >= 3:
            break
        tpl = FW_TEMPLATES.get(g)
        if not tpl:
            label = sp.FW_LABEL.get(g, g)
            tpl = "Add {core} to my " + label + " project. Which {noun} should I use? Show me the code."
        tasks.append(tpl.format(core=core, noun=noun))
    for tpl in GENERIC_TEMPLATES:
        if len(tasks) >= n:
            break
        art = "an" if category[:1].lower() in "aeio" else "a"
        tasks.append(tpl.format(category=category, year=year, article=art))
    return tasks[:n]


# ─── gathering ────────────────────────────────────────────────────────────────

def text_file(fetcher, url):
    """Fetch a plain-text file (llms.txt etc.). Returns dict or None if not checked."""
    r = fetcher.get(url)
    if r["status"] is None:
        return None
    ok = r["status"] == 200 and not looks_html(r["text"]) and len(r["text"].strip()) >= 50
    why = "" if ok else (f"HTTP {r['status']}" if r["status"] != 200 else "served an HTML page, not text")
    return {"url": url, "status": r["status"], "ok": ok, "bytes": len(r["text"].encode("utf-8")),
            "text": r["text"] if ok else "", "why": why}


def first_text_file(fetcher, urls):
    result = None
    for u in urls:
        r = text_file(fetcher, u)
        if r and r["ok"]:
            return r
        result = result or r
    return result


def sample(seq, k):
    if len(seq) <= k:
        return list(seq)
    step = len(seq) / float(k)
    return [seq[int(i * step)] for i in range(k)]


def parse_competitors(values):
    out = []
    for v in values or []:
        name, _, dom = v.partition("=")
        out.append({"name": name.strip(), "domain": m.host(dom.strip()) if dom.strip() else ""})
    return [c for c in out if c["name"]]


def light_check(fetcher, domain):
    root = "https://" + domain
    llms = text_file(fetcher, root + "/llms.txt")
    full = text_file(fetcher, root + "/llms-full.txt")
    rb = fetcher.get(root + "/robots.txt")
    rows = robots_ai.audit(rb["status"], rb["text"], paths=("/", "/docs/"))
    blocked = [r["token"] for r in rows if r["role"] == "answer" and r["status"] != "allowed"]
    return {"llms_txt": bool(llms and llms["ok"]), "llms_full": bool(full and full["ok"]),
            "answer_bots_blocked": blocked, "robots_status": rb["status"]}


def gather(args, fetcher):
    site = args.site if "//" in args.site else "https://" + args.site
    root = root_of(site)
    home = fetcher.get(site)
    if fetcher.from_dir and home["status"] is None:
        home = fetcher.get(root + "/")
    docs_url = args.docs
    if not docs_url and fetcher.from_dir:
        cands = [u for u in fetcher.saved_urls() if looks_docs(u) and norm_url(u) != norm_url(site)]
        docs_url = sorted(cands, key=len)[0] if cands else None
    if not docs_url and home["status"] == 200:
        docs_url = find_docs_url(home["text"], site)
        sc = docs_scope(docs_url) if docs_url else None
        if sc and sc[1] != "/" and urlsplit(docs_url).path.rstrip("/") != sc[1]:
            # homepage linked a deep docs page; prefer the docs index when it exists
            r = fetcher.get("https://" + sc[0] + sc[1])
            if r["status"] == 200:
                docs_url = r["final"] or ("https://" + sc[0] + sc[1])
    tried = []
    if not docs_url and not fetcher.from_dir:
        for cand in (root + "/docs", "https://docs." + m.host(site)):
            tried.append(cand)
            r = fetcher.get(cand)
            if r["status"] == 200:
                docs_url = r["final"] or cand
                break
    docs_root = None
    if docs_url:
        sc = docs_scope(docs_url)
        docs_root = "https://" + sc[0] + (sc[1].rstrip("/") if sc[1] != "/" else "")

    llms_urls = [root + "/llms.txt"] + ([docs_root + "/llms.txt"] if docs_root and docs_root != root else [])
    full_urls = [root + "/llms-full.txt"] + ([docs_root + "/llms-full.txt"] if docs_root and docs_root != root else [])
    llms = first_text_file(fetcher, list(dict.fromkeys(llms_urls)))
    llms_full = first_text_file(fetcher, list(dict.fromkeys(full_urls)))
    llms_link_urls = md_links(llms["text"], llms["url"]) if llms and llms["ok"] else []
    if llms and llms["ok"]:
        llms["links"] = len(llms_link_urls)
    # A docs-level llms.txt (e.g. /docs/llms.txt) often lists the framework guides; use its links too.
    docs_link_urls = list(llms_link_urls)
    nested = [u for u in llms_link_urls if u.split("#")[0].endswith("/llms.txt") and docs_url and
              in_scope(u, docs_scope(docs_url))]
    if docs_root and docs_root != root:
        nested.append(docs_root + "/llms.txt")
    nested = [u for u in dict.fromkeys(u.split("#")[0] for u in nested) if not llms or u != llms["url"]]
    if nested:
        sub = text_file(fetcher, nested[0])
        if sub and sub["ok"]:
            docs_link_urls += md_links(sub["text"], sub["url"])
            if llms and llms["ok"]:
                llms["nested"] = sub["url"]
            elif not llms or not llms.get("ok"):
                llms = dict(sub, links=len(md_links(sub["text"], sub["url"])))

    robots = fetcher.get(root + "/robots.txt")
    paths = ["/"]
    if docs_url:  # a docs page path and the docs folder itself ("Disallow: /docs/" must be caught)
        prefix = docs_scope(docs_url)[1]
        paths += [prefix.rstrip("/") + "/", urlsplit(docs_url).path or "/"]
    paths = list(dict.fromkeys(paths))
    robots_rows = robots_ai.audit(robots["status"], robots["text"], paths=tuple(paths))
    docs_host = docs_scope(docs_url)[0] if docs_url else None
    if docs_host and docs_host != urlsplit(root).netloc.lower() and not fetcher.from_dir:
        drb = fetcher.get("https://" + docs_host + "/robots.txt")
        drows = robots_ai.audit(drb["status"], drb["text"], paths=("/",))
        for row, drow in zip(robots_rows, drows):  # report the worse of site and docs host
            if row["status"] == "allowed" and drow["status"] != "allowed":
                row.update(status=drow["status"], detail=f"{docs_host}: {drow['detail']}")

    raw_pages = []
    if fetcher.from_dir:
        skip = {norm_url(site), norm_url(root + "/")}
        for u in fetcher.saved_urls():
            if norm_url(u) in skip or re.search(r"/(robots|llms|llms-full)\.txt$", u):
                continue
            r = fetcher.get(u)
            if looks_html(r["text"]) or r["text"].lstrip().startswith("<"):
                raw_pages.append(r)
    elif docs_url:
        d = fetcher.get(docs_url)
        raw_pages.append(d)
        if d["status"] == 200:
            for u in pick_docs_pages(docs_url, d["text"], docs_link_urls, args.max_pages):
                raw_pages.append(fetcher.get(u))
    pages = [analyse_page(p) for p in raw_pages]

    link_checks = []
    if llms_link_urls and not fetcher.from_dir:
        for u in sample(llms_link_urls, args.llms_sample):
            r = fetcher.get(u, max_bytes=20000)
            link_checks.append({"url": u, "status": r["status"]})

    md_page = None
    if llms_link_urls and sum(u.endswith(".md") for u in llms_link_urls) >= len(llms_link_urls) / 2:
        md_page = {"ok": True, "detail": "llms.txt links point to .md versions of the pages"}
    elif not fetcher.from_dir:
        with_path = [p for p in pages if p["status"] == 200 and urlsplit(p["final_url"]).path.strip("/")]
        target = next((p["final_url"] for p in with_path if p["installs"]), None) or \
            next((p["final_url"] for p in with_path), None)
        if target:
            r = fetcher.get(target.rstrip("/") + ".md", max_bytes=200000)
            ok = r["status"] == 200 and not looks_html(r["text"]) and bool(re.search(r"(?m)^#|```", r["text"]))
            md_page = {"ok": ok, "detail": (f"{target.rstrip('/')}.md returns Markdown" if ok
                                            else f"{target.rstrip('/')}.md does not return Markdown")}

    fw_text = " ".join(p["fw_text"] for p in pages) + " " + (llms["text"] if llms and llms["ok"] else "")
    frameworks = sp.detect_frameworks(fw_text)
    found = [(i["ecosystem"], pk) for p in pages for i in p["installs"] for pk in i["packages"]]
    if llms and llms["ok"]:
        found += [(eco, pk) for eco, pks, _ in sp.install_commands(llms["text"]) for pk in pks]
    pkgs = list(dict.fromkeys(found))
    openapi_extra = list(dict.fromkeys(u for u in docs_link_urls if OPENAPI_HREF_RX.search(u)))[:3]
    ctx = {"glue": sp.load_package_map()[1], "from_dir": bool(fetcher.from_dir),
           "llms": llms, "llms_full": llms_full, "llms_links": link_checks, "md_page": md_page,
           "robots_rows": robots_rows, "pages": pages, "frameworks": frameworks, "packages": pkgs,
           "openapi_extra": openapi_extra,
           "llms_mcp": bool(llms and llms["ok"] and MCP_RX.search(llms["text"]))}
    meta = {"site": site, "docs_url": docs_url, "docs_tried": tried, "home_status": home["status"],
            "robots_status": robots["status"], "from_dir": bool(fetcher.from_dir)}
    return ctx, meta


def looks_docs(url):
    p = urlsplit(url)
    return bool(re.match(r"(?:docs|developers?|dev)\.", p.netloc.lower()) or
                re.match(r"^/(?:docs?|documentation|developers?|reference)(?:/|$)", p.path.lower()))


# ─── report ───────────────────────────────────────────────────────────────────

ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "unknown": "n/a"}


def write_report(args, ctx, meta, checks, sc, tasks, competitors, out):
    product = args.product
    passed = sum(c["status"] == "pass" for c in checks.values())
    warned = sum(c["status"] == "warn" for c in checks.values())
    failed = sum(c["status"] == "fail" for c in checks.values())
    fixes = fix_list(checks)
    L = [f"# Agent readiness: {product} docs", ""]
    L += [f"**Score: {sc if sc is not None else 'n/a'}/100** ({passed} passed, {warned} warnings, {failed} failed). "
          f"Category: {args.category}.", ""]
    L += [f"- Site: {meta['site']}", f"- Docs: {meta['docs_url'] or 'not found'}",
          f"- Docs pages read: {sum(1 for p in ctx['pages'] if p['status'] == 200)}"
          + (" (from saved files)" if meta["from_dir"] else ""),
          f"- Checked: {datetime.date.today().isoformat()}", ""]
    if not meta["docs_url"]:
        L += ["No docs URL was found. Re-run with `--docs https://...`.", ""]
    L += ["## Checks", "", "| Check | Result | Detail |", "|---|---|---|"]
    for cid, (label, _) in CHECKS.items():
        c = checks.get(cid, {"status": "unknown", "detail": ""})
        L.append(f"| {label} | {ICON[c['status']]} | {c['detail'].replace('|', '/')[:220]} |")
    L += ["", "## Fix list", ""]
    if fixes:
        L += [f"{i}. **{CHECKS[cid][0]}** ({st.upper()}). {fix}" for i, (cid, st, fix) in enumerate(fixes, 1)]
    else:
        L += ["Nothing to fix in what was checked."]
    js = [p for p in ctx["pages"] if p["js_only"]]
    if js:
        L += ["", f"Note: {len(js)} page(s) look client-side rendered (almost no text in the raw HTML). Checks that "
              "read page text (quickstart, frameworks, MCP, OpenAPI) may under-count. Re-run with rendered HTML via "
              "`--from-dir` to see what a browser sees."]
    L += ["", "## What a coding agent finds", ""]
    L += [f"- SDK packages: {', '.join(p for _, p in ctx['packages'] if p not in ctx['glue'])[:300] or 'none detected'}",
          f"- Frameworks and languages: {', '.join(sp.FW_LABEL[k] for k, _ in ctx['frameworks'].most_common(12)) or 'none detected'}",
          f"- OpenAPI: {checks.get('openapi', {}).get('detail', 'n/a')}",
          f"- MCP: {checks.get('mcp', {}).get('detail', 'n/a')}", ""]
    L += ["## AI crawler and agent access (robots.txt)", "", "| Agent | Owner | Role | Access | Rule |",
          "|---|---|---|---|---|"]
    for r in ctx["robots_rows"]:
        L.append(f"| {r['token']} | {r['owner']} | {r['role']} | {r['status']} | {r['detail'][:120]} |")
    L += ["", "Role \"answer\" fetches pages for live AI answers and AI search; \"training\" collects model training "
          "data. Spoofed user agents are not tested; this reads the rules only."]
    if competitors:
        L += ["", "## Competitors (light check)", "", "| Product | llms.txt | llms-full.txt | AI fetchers blocked |",
              "|---|---|---|---|",
              f"| {product} (you) | {yn(checks['llms_txt']['status'] == 'pass')} | "
              f"{yn(checks['llms_full']['status'] == 'pass')} | "
              f"{', '.join(r['token'] for r in ctx['robots_rows'] if r['role'] == 'answer' and r['status'] != 'allowed') or 'none'} |"]
        for c in competitors:
            if c.get("check"):
                ck = c["check"]
                L.append(f"| {c['name']} ({c['domain']}) | {yn(ck['llms_txt'])} | {yn(ck['llms_full'])} | "
                         f"{', '.join(ck['answer_bots_blocked']) or 'none'} |")
            else:
                L.append(f"| {c['name']} | not checked (pass Name=domain) | | |")
    L += ["", "## Tasks to test", "", "Written to `tasks.txt`, phrased the way developers prompt a coding assistant. "
          "Edit them to match what your users actually ask.", ""]
    L += [f"{i}. {t}" for i, t in enumerate(tasks, 1)]
    L += ["", "## Not checked", "",
          "- Whether models already know your product from training data. That only shows up in real answers.",
          "- Rendered JavaScript (this reads raw HTML, like most AI fetchers do).",
          "- Docs quality beyond structure: correctness, freshness, depth of examples.",
          "- Pages beyond the sample: " + f"{sum(1 for p in ctx['pages'] if p['status'] == 200)} docs page(s) were read."]
    n_live, n_ask = min(4, len(tasks)), min(2, len(tasks))
    credits = n_live * m.COST["chatgpt_live"] + n_ask * m.ASK_COST["one_web"]
    L += ["", "## Next step", "",
          f"Readiness is the input. The outcome is which tool ChatGPT actually picks for these tasks. "
          f"`default_stack.py` runs {n_live} of them in live ChatGPT and {n_ask} through the ChatGPT model API with "
          f"web search (full answer text, so the installed package can be read), then reports the default pick per "
          f"task, where {product} was named, and the pages that fed each answer.",
          "",
          f"Cost: ~{credits} credits with MentionsAPI (new accounts get {m.FREE_CREDITS} free, no card): "
          f"{m.signup_url(SKILL, 'report')}"]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "agent_readiness.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


def yn(b):
    return "yes" if b else "no"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--product", required=True, help="Product name as developers write it, e.g. Resend")
    ap.add_argument("--site", required=True, help="Product homepage, e.g. https://resend.com")
    ap.add_argument("--docs", help="Docs URL if it isn't linked from the homepage")
    ap.add_argument("--category", required=True, help="What it is, e.g. 'transactional email API', 'auth library'")
    ap.add_argument("--competitor", action="append", default=[],
                    help="Competitor name, or Name=domain for a light llms.txt/robots check (repeatable, max 4)")
    ap.add_argument("--out", help="Output folder (default runs/ai-default-stack/<product>)")
    ap.add_argument("--from-dir", help="Folder of saved pages plus _urls.json (file name -> URL). No fetching.")
    ap.add_argument("--max-pages", type=int, default=10, help="Docs pages to read (default 10)")
    ap.add_argument("--llms-sample", type=int, default=8, help="llms.txt links to test (default 8)")
    ap.add_argument("--delay", type=float, default=0.3, help="Seconds between requests (default 0.3)")
    ap.add_argument("--timeout", type=int, default=20)
    args = ap.parse_args(argv)

    out = args.out or os.path.join("runs", SKILL, m.slugify(args.product))
    os.makedirs(out, exist_ok=True)
    fetcher = Fetcher(args.from_dir, delay=args.delay, timeout=args.timeout, cap=args.max_pages + args.llms_sample + 25)
    ctx, meta = gather(args, fetcher)
    if meta["home_status"] not in (200, None) and not ctx["pages"]:
        m.eprint(f"[{SKILL}] The site returned {meta['home_status']} and no docs could be read. If fetching is "
                 "blocked here, save the pages and use --from-dir (see SKILL.md).")
    checks = run_checks(ctx)
    sc = score(checks)
    competitors = parse_competitors(args.competitor)[:4]
    if not args.from_dir:
        for c in competitors:
            if c["domain"]:
                c["check"] = light_check(fetcher, c["domain"])
    tasks = make_tasks(args.category, ctx["frameworks"])
    with open(os.path.join(out, "tasks.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(tasks) + "\n")
    data = {
        "skill": SKILL, "product": args.product, "category": args.category, "score": sc, **meta,
        "checks": {cid: dict(checks.get(cid, {"status": "unknown", "detail": ""}), label=CHECKS[cid][0],
                             weight=CHECKS[cid][1]) for cid in CHECKS},
        "fixes": [{"id": cid, "status": st, "fix": fx} for cid, st, fx in fix_list(checks)],
        "packages": [{"ecosystem": e, "package": p} for e, p in ctx["packages"] if p not in ctx["glue"]],
        "frameworks": [{"key": k, "label": sp.FW_LABEL[k], "count": n} for k, n in ctx["frameworks"].most_common()],
        "robots": ctx["robots_rows"],
        "llms_txt": {k: v for k, v in (ctx["llms"] or {}).items() if k != "text"},
        "llms_full": {k: v for k, v in (ctx["llms_full"] or {}).items() if k != "text"},
        "llms_links_checked": ctx["llms_links"],
        "pages": [{k: v for k, v in p.items() if k not in ("fw_text", "head_text")} for p in ctx["pages"]],
        "competitors": competitors, "tasks": tasks,
    }
    m.save_json(os.path.join(out, "agent_readiness.json"), data)
    path = write_report(args, ctx, meta, checks, sc, tasks, competitors, out)
    print(f"Score {sc}/100. Report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
