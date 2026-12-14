# GENERATED from shared/mentionsapi_client.py by tools/sync_client.py. Do not edit.
"""MentionsAPI client shared by every skill in mentionsapi/ai-search-skills.

Source of truth: shared/mentionsapi_client.py. `python3 tools/sync_client.py` copies it into each
skill as scripts/_mentionsapi.py so every skill folder stays self-contained (Claude.ai zips and
single-skill installs can't import from outside their folder). Don't edit the copies.

Python 3.9+ standard library only.

What it does:
- Reads MENTIONSAPI_KEY (MENTIONSAPI_API_KEY also accepted). With no key, exits with code 2 and
  prints a signup link tagged with the skill's name. It never asks for the key interactively.
- Prices every planned call before anything is spent (`--dry-run`) and refuses to start a plan
  that exceeds `--max-credits` (default 300, the free signup grant).
- Caches responses on disk (.mentionsapi-cache/ next to the output) so a re-run doesn't spend again.
- Stops cleanly on 401 (bad key) and 402 (out of credits); retries 429 and network errors.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

CLIENT_VERSION = "1.0.0"
REPO = "https://github.com/mentionsapi/ai-search-skills"
API = os.environ.get("MENTIONSAPI_BASE", "https://api.mentionsapi.com").rstrip("/")
FREE_CREDITS = 300

# Credits per fresh /v1/check call. Keep in step with https://mentionsapi.com/pricing.
COST = {
    "ai_overview": 15,
    "bing_copilot": 15,
    "chatgpt_live": 35,
    "gemini_live": 35,
    "ai_mode": 35,
    "perplexity_live": 85,
    "all_live": 165,
    "quick": 150,
}

LABEL = {
    "ai_overview": "Google AI Overview",
    "ai_mode": "Google AI Mode",
    "bing_copilot": "Bing Copilot",
    "chatgpt_live": "ChatGPT",
    "gemini_live": "Gemini",
    "perplexity_live": "Perplexity",
    "all_live": "All live engines",
    "quick": "Model APIs (ChatGPT, Claude, Gemini, Perplexity)",
}

# /v1/ask (model APIs with web search; returns the FULL answer text, which /v1/check does not).
# Budgeted at the observed price; the API reports the exact charge in usage.cost_cents.
ASK_COST = {"one_web": 80, "multi_web": 250, "one_noweb": 15, "multi_noweb": 75}
ASK_PROVIDERS = ("openai", "anthropic", "gemini", "perplexity")
ASK_SLOT = {"openai": "chatgpt", "anthropic": "claude", "gemini": "gemini", "perplexity": "perplexity"}

# Provider slot names in the response -> readable label.
SLOT_LABEL = {
    "chatgpt": "ChatGPT",
    "claude": "Claude",
    "gemini": "Gemini",
    "perplexity": "Perplexity",
    "ai_overview": "Google AI Overview",
    "ai_mode": "Google AI Mode",
    "bing_copilot": "Bing Copilot",
}


class StopRun(Exception):
    """Raised when the run can't continue (bad key, out of credits). Message is user-facing."""


# ─── helpers ──────────────────────────────────────────────────────────────────

def signup_url(skill, content="exit2"):
    return ("https://mentionsapi.com/signup?utm_source=github&utm_medium=skill"
            f"&utm_campaign={skill}&utm_content={content}")


def site_url(skill, content="report"):
    return ("https://mentionsapi.com/?utm_source=github&utm_medium=skill"
            f"&utm_campaign={skill}&utm_content={content}")


def host(url):
    """Hostname without scheme, port or leading www."""
    if not url:
        return ""
    u = url if "//" in url else "//" + url
    h = urlsplit(u).netloc.lower().split("@")[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def same_site(url_or_host, domain):
    """True when url_or_host belongs to domain or one of its subdomains."""
    h, d = host(url_or_host), host(domain)
    return bool(h and d) and (h == d or h.endswith("." + d))


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def mentions(text, name):
    """Whole-word, case-insensitive match of a brand or product name in text."""
    if not text or not name:
        return False
    return re.search(r"(?<![\w-])" + re.escape(name.strip()) + r"(?![\w-])", text, re.I) is not None


def eprint(*a):
    print(*a, file=sys.stderr)


# ─── key handling ─────────────────────────────────────────────────────────────

def get_key():
    return (os.environ.get("MENTIONSAPI_KEY") or os.environ.get("MENTIONSAPI_API_KEY") or "").strip()


def require_key(skill, why="This step"):
    """Return the API key, or exit 2 with the signup instructions."""
    key = get_key()
    if key:
        return key
    eprint(
        "MENTIONSAPI_KEY is not set.\n"
        f"{why} uses MentionsAPI to see what ChatGPT, Gemini and Google's AI answers actually say.\n"
        "New accounts get 300 free credits, no card.\n"
        f"  1. Sign up: {signup_url(skill)}\n"
        "  2. export MENTIONSAPI_KEY=lvk_live_...\n"
        "  3. Re-run this command (add --dry-run first to see the cost).\n"
        "Set the key as an environment variable. Don't paste it into a chat."
    )
    sys.exit(2)


# ─── CLI wiring ───────────────────────────────────────────────────────────────

def add_api_args(ap, default_region="us"):
    g = ap.add_argument_group("MentionsAPI")
    g.add_argument("--dry-run", action="store_true", help="Show the planned calls and credit cost; spend nothing")
    g.add_argument("--max-credits", type=int, default=FREE_CREDITS,
                   help=f"Refuse to start if the plan costs more than this (default {FREE_CREDITS})")
    g.add_argument("--region", default=default_region, help="Country for live surfaces (default us)")
    g.add_argument("--no-cache", action="store_true", help="Ignore cached responses and call the API again")
    return ap


# ─── planning ─────────────────────────────────────────────────────────────────

def make_call(query, brand, mode, tag=None, include=("citations", "fan_out")):
    """A /v1/check call: one live AI surface. `brand` drives mentioned/rank; pass the brand you
    care about (for brand-less research pass a phrase that won't appear by accident).
    Note: /v1/check returns a ~250-char `context` excerpt, not the full answer. Use make_ask
    when you need the whole answer text."""
    if mode not in COST:
        raise ValueError(f"Unknown mode {mode!r}. Valid: {', '.join(COST)}")
    return {"endpoint": "check", "query": query.strip()[:480],
            "brand": (brand or "").strip()[:100] or "no-brand-tracked",
            "mode": mode, "tag": tag, "include": list(include)}


def make_ask(prompt, providers=("openai",), web_search=True, track_brands=(), tag=None):
    """A /v1/ask call: model APIs (ChatGPT/Claude/Gemini/Perplexity) with the FULL answer text."""
    providers = [p for p in providers if p in ASK_PROVIDERS] or ["openai"]
    return {"endpoint": "ask", "query": prompt.strip()[:10000], "providers": providers,
            "web_search": bool(web_search), "track_brands": [b for b in track_brands if b][:10],
            "mode": "ask", "tag": tag}


def call_cost(c):
    if c.get("endpoint") == "ask":
        key = ("multi" if len(c["providers"]) > 1 else "one") + ("_web" if c["web_search"] else "_noweb")
        return ASK_COST[key]
    return COST[c["mode"]]


def call_label(c):
    if c.get("endpoint") == "ask":
        names = ", ".join(SLOT_LABEL[ASK_SLOT[p]] for p in c["providers"])
        return f"{names} (full answer)"
    return LABEL.get(c["mode"], c["mode"])


def plan_cost(calls):
    return sum(call_cost(c) for c in calls)


def print_plan(calls, skill, max_credits):
    total = plan_cost(calls)
    eprint(f"[{skill}] {len(calls)} MentionsAPI call(s), ~{total} credits "
           f"(budget {max_credits}; new accounts get {FREE_CREDITS} free):")
    for c in calls:
        eprint(f"  - {call_label(c):<30} {call_cost(c):>4}  {c['query'][:80]}")
    return total


# ─── HTTP ─────────────────────────────────────────────────────────────────────

def _cache_path(cache_dir, payload):
    h = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
    return os.path.join(cache_dir, h + ".json")


def _err_fields(data):
    e = data.get("error") if isinstance(data, dict) else None
    if isinstance(e, dict):
        return e.get("code") or "", e.get("message") or "", e
    return (e or data.get("code") or ""), data.get("message") or "", data


def check(key, call, region="us", skill="ai-search-skills", cache_dir=None, use_cache=True, timeout=150):
    """POST /v1/check (or /v1/ask for make_ask calls). Returns the parsed response dict.

    Raises StopRun on 401/402. Other failures come back as {"_error": "..."}.
    /v1/ask responses are normalised so slots() works the same for both endpoints.
    """
    if call.get("endpoint") == "ask":
        endpoint = "/v1/ask"
        payload = {"prompt": call["query"], "providers": call["providers"],
                   "web_search": call["web_search"], "country": region[:2].upper()}
        if call.get("track_brands"):
            payload["track_brands"] = call["track_brands"]
    else:
        endpoint = "/v1/check"
        payload = {"query": call["query"], "brand": call["brand"], "mode": call["mode"],
                   "region": region, "include": call.get("include") or ["citations"]}
    path = _cache_path(cache_dir, payload) if cache_dir else None
    if path and use_cache and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["_from_local_cache"] = True
        return _normalise(call, data)

    body = json.dumps(payload).encode()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": f"{skill}/{CLIENT_VERSION} (+{REPO})",
        "X-MentionsAPI-Client": f"skill/{skill}",
    }
    last = None
    for attempt in range(3):
        req = urllib.request.Request(API + endpoint, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode() or "{}")
            if path:
                os.makedirs(cache_dir, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
            return _normalise(call, data)
        except urllib.error.HTTPError as e:
            try:
                data = json.loads(e.read().decode() or "{}")
            except Exception:
                data = {}
            code, msg, fields = _err_fields(data)
            if e.code == 401:
                raise StopRun("MentionsAPI rejected the key (401). Check MENTIONSAPI_KEY "
                              "(it starts with lvk_live_).")
            if e.code == 402:
                raise StopRun(
                    f"Out of MentionsAPI credits ({fields.get('balance_cents', '?')} left, "
                    f"{fields.get('required_cents', '?')} needed). Top up or subscribe at "
                    "https://mentionsapi.com/app/billing. Results so far were saved.")
            if e.code == 429 and attempt < 2:
                time.sleep(min(int(e.headers.get("Retry-After") or 5), 60))
                continue
            return {"_error": f"HTTP {e.code} {code} {msg}".strip()}
        except Exception as e:  # network or timeout
            last = f"{type(e).__name__}: {e}"
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
    return {"_error": last or "request failed"}


def _normalise(call, data):
    """Give /v1/ask responses the /v1/check shape: providers{slot: {...}} plus raw full text."""
    if call.get("endpoint") != "ask" or not isinstance(data.get("providers"), list):
        return data
    ranks = {}
    for m in data.get("brand_mentions") or []:
        if isinstance(m, dict):
            ranks.setdefault(m.get("provider"), m)
    provs = {}
    for p in data["providers"]:
        if not isinstance(p, dict):
            continue
        pid = p.get("provider")
        bm = ranks.get(pid) or {}
        provs[ASK_SLOT.get(pid, pid)] = {
            "mentioned": bool(bm), "rank": bm.get("rank"), "context": bm.get("context", ""),
            "sentiment": bm.get("sentiment"), "citations": p.get("citations") or [],
            "retrieved": p.get("retrieved") or [], "fan_out": [], "raw": p.get("content", ""),
            "model": p.get("model"),
        }
    out = dict(data)
    out["providers"] = provs
    out["cost_cents"] = (data.get("usage") or {}).get("cost_cents", 0)
    out["mode"] = "ask"
    return out


def run_plan(calls, args, skill, out_dir):
    """Price the plan, honour --dry-run / --max-credits, then run it.

    Returns a list of (call, response) pairs; response may contain "_error".
    Returns None after a dry run. Exits 2 when there is no key.
    """
    total = print_plan(calls, skill, args.max_credits)
    if args.dry_run:
        eprint(f"[{skill}] Dry run: nothing spent.")
        return None
    if total > args.max_credits:
        eprint(f"[{skill}] The plan costs ~{total} credits, over --max-credits {args.max_credits}. "
               "Trim it or raise --max-credits.")
        sys.exit(3)
    key = require_key(skill)
    cache_dir = os.path.join(out_dir, ".mentionsapi-cache")
    results, spent = [], 0
    for i, c in enumerate(calls, 1):
        eprint(f"[{skill}] {i}/{len(calls)} {call_label(c)}: {c['query'][:70]}")
        try:
            data = check(key, c, region=args.region, skill=skill, cache_dir=cache_dir,
                         use_cache=not args.no_cache)
        except StopRun as e:
            eprint(f"[{skill}] {e}")
            break
        if not data.get("_from_local_cache"):
            spent += int(data.get("cost_cents") or 0)
        results.append((c, data))
    eprint(f"[{skill}] Done. Credits charged this run: {spent}.")
    save_json(os.path.join(out_dir, "mentionsapi_raw.json"),
              [{"call": c, "response": d} for c, d in results])
    return results


# ─── response helpers ─────────────────────────────────────────────────────────

def slots(data):
    """Yield (slot_name, slot_dict) for every surface that answered."""
    for name, prov in (data.get("providers") or {}).items():
        if isinstance(prov, dict):
            yield name, prov


def slot_errors(data):
    return {k: (v.get("error") if isinstance(v, dict) else str(v)) for k, v in (data.get("errors") or {}).items()}


def citations(slot):
    """Citations with a real URL. Google's own shopping/search links are dropped."""
    out = []
    for c in slot.get("citations") or []:
        if not isinstance(c, dict) or not c.get("url"):
            continue
        h = host(c["url"])
        if h.endswith("google.com") and "/search" in c["url"]:
            continue
        out.append(c)
    return out


def retrieved(slot):
    return [r for r in (slot.get("retrieved") or []) if isinstance(r, dict) and r.get("url")]


def answer_text(slot):
    """Full answer for /v1/ask slots; the ~250-char excerpt around the brand for /v1/check slots."""
    return slot.get("raw") or slot.get("context") or ""


def entity_names(slot):
    return [e.get("name", "") for e in (slot.get("brand_entities") or []) if isinstance(e, dict) and e.get("name")]


# ─── light web fetching (for the free, local parts of skills) ────────────────

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow 307/308 too (urllib only does that from Python 3.11)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if code in (307, 308) and req.get_method() in ("GET", "HEAD"):
            return urllib.request.Request(newurl, headers=dict(req.header_items()), method=req.get_method())
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


_OPENER = urllib.request.build_opener(_Redirects)


def fetch(url, timeout=20, ua=None, max_bytes=3_000_000):
    """GET a URL. Returns dict(status, url, headers, text, error). Never raises."""
    req = urllib.request.Request(url, headers={"User-Agent": ua or BROWSER_UA,
                                               "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                                               "Accept-Language": "en-US,en;q=0.8"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            raw = r.read(max_bytes)
            charset = r.headers.get_content_charset() or "utf-8"
            return {"status": r.status, "url": r.geturl(), "headers": dict(r.headers),
                    "text": raw.decode(charset, "replace"), "error": None}
    except urllib.error.HTTPError as e:
        try:
            text = e.read(max_bytes).decode("utf-8", "replace")
        except Exception:
            text = ""
        return {"status": e.code, "url": url, "headers": dict(e.headers or {}), "text": text,
                "error": f"HTTP {e.code}"}
    except Exception as e:
        return {"status": 0, "url": url, "headers": {}, "text": "", "error": f"{type(e).__name__}: {e}"}


def sitemap_urls(site, limit=500, timeout=20):
    """URLs from robots.txt sitemaps and /sitemap.xml (follows sitemap indexes)."""
    base = site if "//" in site else "https://" + site
    root = "{0.scheme}://{0.netloc}".format(urlsplit(base))
    todo, seen, urls = [], set(), []
    robots = fetch(root + "/robots.txt", timeout=timeout)
    if robots["status"] == 200:
        todo += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots["text"])
    todo += [root + "/sitemap.xml", root + "/sitemap_index.xml"]
    while todo and len(urls) < limit:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        r = fetch(sm, timeout=timeout)
        if r["status"] != 200:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r["text"], re.I)
        if "<sitemapindex" in r["text"][:2000].lower():
            todo += locs
        else:
            urls += [u for u in locs if u not in urls]
    return urls[:limit]


def strip_html(html):
    """Visible-ish text of an HTML document (scripts, styles and tags removed)."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", html or "")
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


def html_title(html):
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html or "")
    return strip_html(m.group(1)) if m else ""


def html_headings(html, levels="123"):
    out = []
    for lvl, inner in re.findall(r"(?is)<h([%s])[^>]*>(.*?)</h\1>" % levels, html or ""):
        t = strip_html(inner)
        if t:
            out.append((int(lvl), t))
    return out


def json_ld(html):
    """Parsed JSON-LD blocks (a list; unparseable blocks are skipped)."""
    out = []
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or ""):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        if isinstance(data, dict) and "@graph" in data:
            out += [d for d in data["@graph"] if isinstance(d, dict)]
        elif isinstance(data, list):
            out += [d for d in data if isinstance(d, dict)]
        elif isinstance(data, dict):
            out.append(data)
    return out


def slugify(text, n=60):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:n] or "run"


# ─── output ───────────────────────────────────────────────────────────────────

def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def footer(skill):
    return (f"\n---\n_Made with [{skill}]({REPO}/tree/main/skills/{skill}), a free open-source agent skill. "
            f"Live AI answers from [MentionsAPI]({site_url(skill)}). Not affiliated with OpenAI, Google, "
            "Microsoft or Perplexity._\n")


def offer_line(skill, n_calls, credits):
    """One sentence the agent can use to offer the MentionsAPI step."""
    return (f"Next step: check {n_calls} of these live on ChatGPT and Google's AI answers with MentionsAPI "
            f"(~{credits} credits; new accounts get {FREE_CREDITS} free, no card): {signup_url(skill, 'report')}")
