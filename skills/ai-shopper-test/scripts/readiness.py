#!/usr/bin/env python3
"""
readiness.py - could an AI shopping agent read your site well enough to shortlist you?

Free, no API key. Fetches your homepage and pricing page (and robots.txt and your sitemap) and checks
what an AI assistant needs to put you on a buyer's shortlist: prices it can read without JavaScript,
currency and billing unit, price in structured data, a free plan or trial, a clear "who it's for"
sentence, no contact-sales-only gate, AI agents allowed in robots.txt, no bot challenge on a plain
fetch, and comparison or alternatives pages.

Writes to --out:
  readiness.md    PASS / WARN / FAIL per check and a fix list
  readiness.json  the same, plus the prices read from your pricing page (shopper_run.py compares
                  them with the prices AI answers quote)
  tasks.txt       4 buyer tasks built from your category, audience and price point

Usage:
  python3 readiness.py --brand Pipedrive --site https://www.pipedrive.com
  python3 readiness.py --brand Acme --site acme.com --pricing-url https://acme.com/plans \\
      --category "help desk software" --audience "a 6-person support team"
  python3 readiness.py --brand Acme --site acme.com --from-dir saved/   # saved pages + _urls.json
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
import shop_parse as sp  # noqa: E402

SKILL = "ai-shopper-test"
PLAIN_UA = "ai-shopper-test/1.0 (+https://github.com/mentionsapi/ai-search-skills)"
CHALLENGE_RX = re.compile(r"cf-chl|challenge-platform|just a moment\.\.\.|attention required|checking your browser|"
                          r"_incapsula_|px-captcha|perimeterx|datadome|captcha-delivery|g-recaptcha|hcaptcha|"
                          r"access denied|request unsuccessful|are you a robot|verify you are human", re.I)
SHELL_RX = re.compile(r'<div[^>]+id=["\'](?:root|app|__next|__nuxt|svelte)["\'][^>]*>\s*</div>|\bng-app\b', re.I)
COMPARE_RX = re.compile(r"(?:^|[/_-])vs(?:[/_.-]|$)|-vs-|alternative|compare|comparison|versus", re.I)
PRICING_RX = re.compile(r"pricing|plans|prices|price", re.I)

CHECKS = [
    ("reachable", "Plain fetch is not blocked or challenged"),
    ("page_text", "Page text in raw HTML (not JavaScript-only)"),
    ("price_in_html", "Prices readable in the raw HTML"),
    ("currency", "Currency is clear"),
    ("billing_unit", "Billing unit stated (per seat / per month)"),
    ("price_schema", "Price in structured data (JSON-LD Offer)"),
    ("free_plan", "Free plan or trial stated"),
    ("audience", "Clear \"who it's for\" sentence"),
    ("sales_gate", "Not only \"contact sales\" with no price"),
    ("robots_ai", "AI search and shopping agents allowed in robots.txt"),
    ("comparison_pages", "Comparison or alternatives pages"),
]
LABEL = dict(CHECKS)
FIXES = {
    "reachable": "Let simple automated fetches through on the homepage and pricing page (relax the bot challenge or "
                 "allowlist verified AI agents). An agent that hits a challenge page can't read your prices.",
    "page_text": "Server-render the homepage and pricing page. In the raw HTML they have almost no text, and most AI "
                 "fetchers don't run JavaScript.",
    "price_in_html": "Put the plan prices in the HTML as plain text (not only in a JavaScript pricing widget or "
                     "toggle). Budget questions (\"under $50 per seat\") can only be matched to prices the AI can read.",
    "currency": "Show the currency next to each price (symbol or code), especially if you show several currencies.",
    "billing_unit": "State the unit next to each price: per seat or per account, per month or per year, and whether "
                    "the shown price is billed annually.",
    "price_schema": "Add JSON-LD (Product or SoftwareApplication with an Offer: price, priceCurrency) to the pricing "
                    "page so the prices are machine-readable.",
    "free_plan": "If you have a free plan or trial, say so in plain text on the pricing page and homepage (\"Free plan "
                 "for up to 3 users\", \"14-day free trial, no card\"). Buyers ask for it and AI answers repeat it.",
    "audience": "Add one plain sentence saying who it's for (\"CRM for small sales teams and agencies\"). AI answers "
                "match products to the buyer described in the question.",
    "sales_gate": "Publish at least a starting price (\"from $X per seat per month\"). With only \"contact sales\", "
                  "shopping answers with a budget have nothing to compare and pick vendors that list prices.",
    "robots_ai": "Allow AI search and user-triggered agents in robots.txt (OAI-SearchBot, ChatGPT-User, PerplexityBot, "
                 "Perplexity-User, Claude-SearchBot, Claude-User) and Googlebot/Bingbot, at least on the homepage and "
                 "pricing page.",
    "comparison_pages": "Publish honest comparison and alternatives pages (\"<you> vs <competitor>\", \"<competitor> "
                        "alternatives\"). Shopping answers often cite pages like these.",
}


# ─── fetching ─────────────────────────────────────────────────────────────────

def norm_url(url):
    p = urlsplit(url if "//" in url else "https://" + url)
    netloc = p.netloc.lower()
    netloc = netloc[4:] if netloc.startswith("www.") else netloc
    return urlunsplit(("https", netloc, p.path.rstrip("/") or "/", "", ""))


class Fetcher:
    """GET pages live (polite delay) or look them up in a --from-dir folder."""

    def __init__(self, from_dir=None, delay=0.3, timeout=20):
        self.from_dir, self.delay, self.timeout, self.count, self.saved = from_dir, delay, timeout, 0, {}
        if from_dir:
            with open(os.path.join(from_dir, "_urls.json"), encoding="utf-8") as f:
                for name, url in json.load(f).items():
                    self.saved[norm_url(url)] = (os.path.join(from_dir, name), url)

    def get(self, url, ua=None, max_bytes=3_000_000):
        if self.from_dir:
            hit = self.saved.get(norm_url(url))
            if not hit:
                return dict(status=None, url=url, final=url, text="", headers={}, error="not in saved files")
            with open(hit[0], encoding="utf-8", errors="replace") as f:
                return dict(status=200, url=url, final=hit[1], text=f.read(), headers={}, error=None)
        if self.count:
            time.sleep(self.delay)
        self.count += 1
        r = m.fetch(url, timeout=self.timeout, ua=ua, max_bytes=max_bytes)
        for _ in range(3):  # urllib before Python 3.11 doesn't follow 308 redirects
            loc = {k.lower(): v for k, v in (r["headers"] or {}).items()}.get("location")
            if r["status"] not in (301, 302, 303, 307, 308) or not loc:
                break
            r = m.fetch(urljoin(r["url"], loc), timeout=self.timeout, ua=ua, max_bytes=max_bytes)
        return dict(status=r["status"], url=url, final=r["url"], text=r["text"], headers=r["headers"],
                    error=r["error"])

    def saved_urls(self):
        return [u for _, u in self.saved.values()]


def page_links(html, base):
    out = []
    for href, inner in re.findall(r'(?is)<a\b[^>]*?href=["\']([^"\'#]+)[^"\']*["\'][^>]*>(.*?)</a>', html or ""):
        if not href.startswith(("mailto:", "javascript:", "tel:")):
            out.append((urljoin(base, href.strip()), m.strip_html(inner)[:80]))
    return out


def find_pricing_url(home_html, site):
    cands = []
    for url, text in page_links(home_html, site):
        if not m.same_site(url, site):
            continue
        path = urlsplit(url).path.lower()
        seg_hit = bool(re.search(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:pricing|plans|prices)(?:/|\.html?)?$", path))
        text_hit = bool(re.fullmatch(r"(?i)\s*(pricing|plans|plans (?:&|and) pricing|prices)\s*", text or ""))
        if seg_hit or text_hit:
            cands.append(((2 if seg_hit else 0) + (1 if text_hit else 0), -len(path), url))
    return sorted(cands, reverse=True)[0][2] if cands else None


# ─── checks ───────────────────────────────────────────────────────────────────

def blocked_response(r):
    if r["status"] is None:
        return None
    if r["status"] in (401, 403, 429, 503) or r["status"] == 0:
        return f"HTTP {r['status'] or 'error'}"
    head = (r["text"] or "")[:6000]
    if CHALLENGE_RX.search(head) and len(m.strip_html(head).split()) < 300:
        return "challenge page"
    return None


def words(html):
    return len(m.strip_html(html).split())


def is_shell(html):
    w = words(html)
    return w < 40 or (w < 120 and bool(SHELL_RX.search(html or "")))


def run_checks(ctx):
    res = {}

    def put(cid, status, detail):
        res[cid] = {"status": status, "detail": detail}

    home, pricing, plain = ctx["home"], ctx["pricing"], ctx["plain"]
    # reachable
    if ctx["from_dir"]:
        put("reachable", "unknown", "not checked in --from-dir mode")
    else:
        b_home, b_plain = blocked_response(home), [(u, blocked_response(r)) for u, r in plain]
        b_pricing = blocked_response(pricing) if pricing else None
        bad_plain = [(u, why) for u, why in b_plain if why]
        if b_home or b_pricing:
            where = " and ".join(n for n, b in (("homepage", b_home), ("pricing page", b_pricing)) if b)
            put("reachable", "fail", f"even a browser-like fetch of the {where} got {b_home or b_pricing} "
                                     "(a bot challenge; it could also be this network, so confirm from another one)")
        elif bad_plain:
            put("reachable", "fail", "a plain fetch got " + "; ".join(f"{why} on {u}" for u, why in bad_plain))
        else:
            put("reachable", "pass", "homepage and pricing page answer a plain fetch with 200")

    # page text
    shells = [n for n, r in (("homepage", home), ("pricing page", pricing)) if r and r["status"] == 200 and is_shell(r["text"])]
    if home["status"] != 200 and not (pricing and pricing["status"] == 200):
        put("page_text", "unknown", "pages could not be read")
    elif shells:
        put("page_text", "fail" if len(shells) == 2 or "pricing page" in shells else "warn",
            "almost no text in the raw HTML of the " + " and ".join(shells))
    else:
        put("page_text", "pass", f"homepage {words(home['text'])} words" +
            (f", pricing page {words(pricing['text'])} words" if pricing and pricing["status"] == 200 else ""))

    text_prices, js_prices = ctx["prices"], ctx["script_prices"]
    have_pricing = bool(pricing and pricing["status"] == 200)
    if pricing and not have_pricing and not text_prices:
        put("price_in_html", "unknown", f"the pricing page returned {pricing['status']} to this fetch, so prices "
                                        "couldn't be read. Save it from a browser and re-run with --from-dir.")
    elif not have_pricing:
        put("price_in_html", "fail" if not text_prices else "warn",
            "no pricing page found" + (f"; prices on the homepage: {fmt(text_prices)}" if text_prices else ""))
    elif text_prices:
        put("price_in_html", "pass", f"{len(text_prices)} price(s) in the HTML text: {fmt(text_prices)}")
    elif js_prices:
        put("price_in_html", "fail", f"prices appear only inside JavaScript ({fmt(js_prices)}), not in the page text")
    else:
        put("price_in_html", "fail", "no prices found in the pricing page HTML")

    if text_prices:
        curs = sorted({p["currency"] for p in text_prices})
        put("currency", "pass" if len(curs) == 1 else "warn",
            ", ".join(curs) + ("" if len(curs) == 1 else " (several currencies on one page; say which applies)"))
        seat = sum(p["seat"] for p in text_prices)
        per = sum(1 for p in text_prices if p["period"])
        if per or seat or ctx["unit_words"]:
            put("billing_unit", "pass", ", ".join(x for x in (f"{seat} price(s) per seat" if seat else "",
                                                             f"{per} with a period" if per else "",
                                                             "unit wording on the page" if ctx["unit_words"] and not (seat or per) else "") if x))
        else:
            put("billing_unit", "warn", "prices have no 'per seat' / 'per month' wording next to them")
    else:
        put("currency", "unknown", "no readable prices")
        put("billing_unit", "unknown", "no readable prices")

    types, sprices = ctx["schema_types"], ctx["schema_prices"]
    rel = [t for t in types if t in ("Product", "SoftwareApplication", "WebApplication", "Offer", "AggregateOffer",
                                      "Service", "MobileApplication")]
    if sprices:
        put("price_schema", "pass", f"JSON-LD {', '.join(rel) or 'Offer'} with price(s): " +
            ", ".join(f"{p['amount']:g} {p['currency']}".strip() for p in sprices[:5]))
    elif rel:
        put("price_schema", "warn", f"JSON-LD {', '.join(rel)} found but without a price")
    else:
        put("price_schema", "warn", "no Product / SoftwareApplication / Offer JSON-LD with a price")

    if ctx["free"]:
        put("free_plan", "pass", "; ".join(f'"{x}"' for x in ctx["free"][:3]))
    else:
        put("free_plan", "warn", "no free plan or free trial wording found (fine if you don't offer one)")

    if ctx["audience"][0]:
        put("audience", "pass", f'"{ctx["audience"][1]}"')
    else:
        put("audience", "warn", "no sentence saying who it's for was found on the homepage")

    gates = ctx["gates"]
    if gates and not text_prices:
        put("sales_gate", "fail", f"\"{gates[0]}\" and no readable price")
    elif gates:
        put("sales_gate", "pass", f"\"{gates[0]}\" appears, but prices are listed too")
    else:
        put("sales_gate", "pass", "no contact-sales gate")

    rows = ctx["robots_rows"]
    if all(r["status"] == "unknown" for r in rows):
        put("robots_ai", "unknown", "robots.txt not checked")
    else:
        ans = [r["token"] for r in rows if r["role"] == "answer" and r["status"] != "allowed"]
        trn = [r["token"] for r in rows if r["role"] == "training" and r["status"] != "allowed"]
        if ans:
            put("robots_ai", "fail", "blocked or partly blocked: " + ", ".join(ans))
        elif trn:
            put("robots_ai", "warn", "AI search agents allowed; training crawlers blocked: " + ", ".join(trn) +
                " (a policy choice; it doesn't stop live answers)")
        else:
            put("robots_ai", "pass", "AI search agents, Googlebot and Bingbot allowed")

    comps = ctx["comparison"]
    if comps:
        put("comparison_pages", "pass", f"{len(comps)} found, e.g. " + ", ".join(comps[:3]))
    else:
        put("comparison_pages", "warn", "none found in the homepage links" + (" or sitemap" if ctx["sitemap_checked"] else ""))
    return res


def fmt(price_list, n=6):
    seen, out = set(), []
    for p in price_list:
        key = (p["amount"], p["currency"])
        if key in seen:
            continue
        seen.add(key)
        sym = sp.SYMBOL.get(p["currency"], p["currency"] + " ")
        out.append(f"{sym}{p['amount']:g}" + (" /seat" if p["seat"] else "") +
                   (f" /{p['period']}" if p["period"] else ""))
    return ", ".join(out[:n]) + (" ..." if len(out) > n else "")


def fix_list(checks):
    order = {"fail": 0, "warn": 1}
    ids = [cid for cid, _ in CHECKS]
    bad = sorted((order[c["status"]], ids.index(cid), cid) for cid, c in checks.items() if c["status"] in order)
    return [(cid, checks[cid]["status"], FIXES[cid]) for _, _, cid in bad]


# ─── tasks ────────────────────────────────────────────────────────────────────

def make_tasks(category, persona, budget, symbol, unit, free):
    cat = category or "tool"
    need = "a free plan or free trial" if free else "simple, transparent pricing"
    if budget:
        money = f"under {symbol}{budget} {unit}"
        first = [f"Find me {sp.article(cat)}{cat} {money} for {persona}.",
                 f"What's the best {cat} for {persona}? We need {need} and want to stay {money}."]
    else:
        first = [f"Find me {'affordable' if not sp.article(cat) else 'an affordable'} {cat} for {persona}.",
                 f"What's the best {cat} for {persona}? We need {need}."]
    return first + [
        f"Compare the top 3 {cat} options for {persona} on price and features, and tell me which one to buy.",
        f"I need to buy {sp.article(cat)}{cat} this week for {persona}. Shortlist 3 options with their prices and pick one.",
    ]


# ─── gathering ────────────────────────────────────────────────────────────────

def gather(args, fetcher):
    site = args.site if "//" in args.site else "https://" + args.site
    p = urlsplit(site)
    root = f"{p.scheme}://{p.netloc}"
    home = fetcher.get(site)
    if fetcher.from_dir and home["status"] is None:
        home = fetcher.get(root + "/")
    pricing_url = args.pricing_url
    if not pricing_url and fetcher.from_dir:
        cands = [u for u in fetcher.saved_urls() if PRICING_RX.search(urlsplit(u).path)]
        pricing_url = sorted(cands, key=len)[0] if cands else None
    if not pricing_url and home["status"] == 200:
        pricing_url = find_pricing_url(home["text"], home.get("final") or site)
    pricing = fetcher.get(pricing_url) if pricing_url else None
    if not pricing_url and not fetcher.from_dir:
        for cand in (root + "/pricing", root + "/plans"):
            r = fetcher.get(cand)
            if r["status"] == 200 and not is_shell(r["text"]) or (r["status"] == 200 and PRICING_RX.search(r["final"])):
                pricing_url, pricing = cand, r
                break
    plain = []
    if not fetcher.from_dir:
        plain.append((site, fetcher.get(site, ua=PLAIN_UA, max_bytes=200000)))
        if pricing_url:
            plain.append((pricing_url, fetcher.get(pricing_url, ua=PLAIN_UA, max_bytes=200000)))

    robots = fetcher.get(root + "/robots.txt")
    paths = ["/"] + ([urlsplit(pricing_url).path or "/"] if pricing_url else [])
    robots_rows = robots_ai.audit(robots["status"], robots["text"], paths=tuple(dict.fromkeys(paths)))

    pages = [r for r in (home, pricing) if r and r["status"] == 200]
    price_src = pricing["text"] if pricing and pricing["status"] == 200 else home["text"] if home["status"] == 200 else ""
    price_text = m.strip_html(price_src)
    text_prices = sp.prices(price_text)
    # Prices inside <script> only count on the pricing page itself (homepage scripts are too noisy).
    script_prices = [] if text_prices or not (pricing and pricing["status"] == 200) else \
        sp.prices(sp.script_text(pricing["text"]))
    all_text = " ".join(m.strip_html(r["text"]) for r in pages)
    blocks = [b for r in pages for b in m.json_ld(r["text"])]
    schema_types, schema_prices = sp.schema_prices(blocks)
    free = list(dict.fromkeys(mt.group(0) for mt in sp.FREE_RX.finditer(all_text)))
    gates = list(dict.fromkeys(mt.group(0) for mt in sp.GATE_RX.finditer(price_text or all_text)))
    home_text = m.strip_html(home["text"]) if home["status"] == 200 else ""
    meta = re.search(r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)', home["text"] or "")
    meta_desc = meta.group(1) if meta else ""
    heads = ". ".join(t.rstrip(".") for _, t in m.html_headings(home["text"] or "", "12"))
    audience = sp.audience_sentence(" ".join([meta_desc + ".", heads + ".", home_text[:4000]]))

    comp_urls = [u for r in pages for u, t in page_links(r["text"], r.get("final") or site)
                 if m.same_site(u, site) and (COMPARE_RX.search(urlsplit(u).path) or COMPARE_RX.search(t or ""))]
    sitemap_checked = False
    if fetcher.from_dir:
        comp_urls += [u for u in fetcher.saved_urls() if COMPARE_RX.search(urlsplit(u).path)]
    elif not args.no_sitemap:
        sitemap_checked = True
        comp_urls += [u for u in m.sitemap_urls(root, limit=args.sitemap_limit) if COMPARE_RX.search(urlsplit(u).path)]
    comparison = list(dict.fromkeys(u.split("#")[0] for u in comp_urls))

    cat, cat_score = (args.category, None) if args.category else sp.detect_category(
        m.html_title(home["text"] or ""), meta_desc, heads, home_text, schema_types)
    persona = args.audience or sp.persona_for(audience[0])
    budget, symbol, unit = sp.budget_for(text_prices)
    if args.budget:
        budget = args.budget
    ctx = {"from_dir": bool(fetcher.from_dir), "home": home, "pricing": pricing, "plain": plain,
           "robots_rows": robots_rows, "prices": text_prices, "script_prices": script_prices,
           "unit_words": bool(sp.SEAT_RX.search(price_text) or sp.MONTH_RX.search(price_text)),
           "schema_types": schema_types, "schema_prices": schema_prices, "free": free, "gates": gates,
           "audience": audience, "comparison": comparison, "sitemap_checked": sitemap_checked}
    meta_out = {"site": site, "pricing_url": pricing_url, "home_status": home["status"],
                "pricing_status": pricing["status"] if pricing else None, "robots_status": robots["status"],
                "category": cat, "category_detected": not args.category, "category_score": cat_score,
                "audience_phrase": audience[0], "persona": persona, "budget": budget, "currency_symbol": symbol,
                "unit": unit}
    return ctx, meta_out


# ─── report ───────────────────────────────────────────────────────────────────

ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "unknown": "n/a"}


def write_report(args, ctx, meta, checks, tasks, out):
    counts = {s: sum(1 for c in checks.values() if c["status"] == s) for s in ("pass", "warn", "fail")}
    verdict = "Not agent-ready" if counts["fail"] else ("Mostly ready" if counts["warn"] else "Agent-ready")
    L = [f"# AI shopper readiness: {args.brand}", "",
         f"**{verdict}: {counts['pass']} PASS, {counts['warn']} WARN, {counts['fail']} FAIL.** "
         "This checks whether an AI assistant can read what it needs to shortlist you. It does not show whether it "
         "actually does; that is the live test below.", "",
         f"- Site: {meta['site']}", f"- Pricing page: {meta['pricing_url'] or 'not found'}",
         f"- Category: {meta['category'] or 'not detected (pass --category)'}"
         + (" (detected; check it)" if meta["category_detected"] and meta["category"] else ""),
         f"- Buyer used for tasks: {meta['persona']}",
         f"- Checked: {datetime.date.today().isoformat()}" + (" (from saved files)" if ctx["from_dir"] else ""), ""]
    L += ["## Checks", "", "| Check | Result | Detail |", "|---|---|---|"]
    for cid, label in CHECKS:
        c = checks.get(cid, {"status": "unknown", "detail": ""})
        L.append(f"| {label} | {ICON[c['status']]} | {c['detail'].replace('|', '/')[:240]} |")
    fixes = fix_list(checks)
    L += ["", "## Fix list", ""]
    L += ([f"{i}. **{LABEL[cid]}** ({st.upper()}). {fx}" for i, (cid, st, fx) in enumerate(fixes, 1)]
          or ["Nothing to fix in what was checked."])
    if checks.get("page_text", {}).get("status") in ("fail", "warn"):
        L += ["", "Some pages look client-side rendered. Price and audience checks may under-count. To see what a "
              "browser sees, save rendered HTML and re-run with `--from-dir`."]
    if ctx["prices"]:
        L += ["", "## Prices read from your pricing page", "", fmt(ctx["prices"], 12), "",
              "shopper_run.py compares these with the prices AI answers quote for you."]
    L += ["", "## AI agent access (robots.txt)", "", "| Agent | Owner | Role | Access |", "|---|---|---|---|"]
    L += [f"| {r['token']} | {r['owner']} | {r['role']} | {r['status']} |" for r in ctx["robots_rows"]]
    L += ["", "Google AI Overviews and AI Mode use Googlebot; Google-Extended only covers model training. "
          "This reads the rules; it doesn't test how your firewall treats each agent."]
    L += ["", "## Buyer tasks", "", "Written to `tasks.txt`. Edit them so they sound like your real buyers.", ""]
    L += [f"{i}. {t}" for i, t in enumerate(tasks, 1)]
    L += ["", "## Not checked", "",
          "- Whether AI assistants actually shortlist you (the live test).",
          "- Rendered JavaScript, logged-in pages, checkout flows and third-party review sites.",
          "- Product feeds and marketplace listings (Google Merchant Center, app marketplaces)."]
    n = min(3, len(tasks))
    credits = n * (m.COST["chatgpt_live"] + m.COST["ai_mode"]) + m.ASK_COST["one_web"]
    L += ["", "## Next step", "",
          f"`shopper_run.py` asks ChatGPT and Google AI Mode {n} of these tasks, plus one full-text ChatGPT answer "
          f"to see what price it quotes for {args.brand}, then gives a PASS / PARTIAL / FAIL verdict and what knocked "
          "you out.", "", m.offer_line(SKILL, n, credits)]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "readiness.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path, verdict


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brand", required=True, help="Brand or product name, e.g. Pipedrive")
    ap.add_argument("--site", required=True, help="Homepage URL, e.g. https://www.pipedrive.com")
    ap.add_argument("--pricing-url", help="Pricing page URL if it isn't linked from the homepage")
    ap.add_argument("--category", help="What buyers call it, e.g. CRM, 'help desk software' (default: detected)")
    ap.add_argument("--audience", help="Buyer for the tasks, e.g. 'a 10-person marketing agency' (default: detected)")
    ap.add_argument("--budget", type=int, help="Budget number for the tasks (default: from your cheapest paid plan)")
    ap.add_argument("--out", help="Output folder (default runs/ai-shopper-test/<brand>)")
    ap.add_argument("--from-dir", help="Folder of saved pages plus _urls.json (file name -> URL). No fetching.")
    ap.add_argument("--no-sitemap", action="store_true", help="Skip the sitemap scan for comparison pages")
    ap.add_argument("--sitemap-limit", type=int, default=1000, help="Sitemap URLs to scan (default 1000)")
    ap.add_argument("--delay", type=float, default=0.3)
    ap.add_argument("--timeout", type=int, default=20)
    args = ap.parse_args(argv)

    out = args.out or os.path.join("runs", SKILL, m.slugify(args.brand))
    os.makedirs(out, exist_ok=True)
    fetcher = Fetcher(args.from_dir, delay=args.delay, timeout=args.timeout)
    ctx, meta = gather(args, fetcher)
    if meta["home_status"] != 200:
        m.eprint(f"[{SKILL}] The homepage returned {meta['home_status']}. If fetching is blocked here, save the "
                 "homepage and pricing page and use --from-dir (see SKILL.md).")
    checks = run_checks(ctx)
    tasks = make_tasks(meta["category"], meta["persona"], meta["budget"], meta["currency_symbol"], meta["unit"],
                       bool(ctx["free"]))
    with open(os.path.join(out, "tasks.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(tasks) + "\n")
    path, verdict = write_report(args, ctx, meta, checks, tasks, out)
    m.save_json(os.path.join(out, "readiness.json"), {
        "skill": SKILL, "brand": args.brand, "verdict": verdict, **meta,
        "checks": {cid: dict(checks.get(cid, {"status": "unknown", "detail": ""}), label=LABEL[cid]) for cid, _ in CHECKS},
        "fixes": [{"id": c, "status": s, "fix": f} for c, s, f in fix_list(checks)],
        "pricing": {"prices": [{k: v for k, v in p.items() if k != "pos"} for p in ctx["prices"]],
                    "script_only_prices": [{k: v for k, v in p.items() if k != "pos"} for p in ctx["script_prices"]],
                    "free_plan_wording": ctx["free"], "sales_gate_wording": ctx["gates"],
                    "schema_prices": ctx["schema_prices"]},
        "comparison_pages": ctx["comparison"][:50], "robots": ctx["robots_rows"], "tasks": tasks})
    print(f"{verdict}. Report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
