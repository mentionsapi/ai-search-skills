#!/usr/bin/env python3
"""
harvest_questions.py - find the real, searchable questions a site already covers (free, no API key).

Reads a site's sitemap (or follows links from the homepage when there is no sitemap), fetches up to
--max-pages pages, and pulls candidate questions from titles, H1-H3 headings, FAQPage / QAPage JSON-LD,
FAQ toggles (<summary>, <dt>) and question sentences in the text. Each candidate gets a 0-100 score for
how much it looks like something people type into Google; near-duplicates are clustered.

Writes to --out:
  questions.csv   every candidate cluster: question, source URL, score, kind, section, pages
  questions.txt   the top --top questions (default 15), ready for snipe.py
  questions.json  the same data for agents
  report.md       the site's question map by section, gaps, and the next step

Usage:
  python3 harvest_questions.py --site https://example.com
  python3 harvest_questions.py --site https://example.com --topic "dog training" --max-pages 100
  python3 harvest_questions.py --from-dir saved_html/ --site https://example.com
  python3 harvest_questions.py --questions my_queries.txt --topic "crm for agencies"

--from-dir reads saved .html files plus an optional _urls.json mapping file name to URL, for sandboxes
that block fetching.
"""
import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.robotparser
from collections import OrderedDict, defaultdict
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "citation-sniper"
CREDITS_PER_QUESTION = m.COST["ai_overview"]

SKIP_EXT = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|gz|mp4|mp3|webm|mov|css|js|json|xml|txt|csv|xlsx?|"
    r"docx?|pptx?|woff2?|ttf|rss|atom)$", re.I)
SKIP_PATH = re.compile(r"/(tag|tags|category|categories|author|page|feed|wp-json|cart|checkout|account|"
                       r"login|signin|signup|search)(/|$)", re.I)

QUESTION_STARTS = ("how", "what", "why", "which", "when", "where", "who", "can", "is", "are", "should",
                   "do", "does", "will", "could", "would", "best")
NAV_TEXT = {
    "home", "menu", "search", "contact", "contact us", "about", "about us", "privacy policy", "privacy",
    "terms", "terms of service", "terms and conditions", "cookie policy", "login", "log in", "sign in",
    "sign up", "subscribe", "newsletter", "related posts", "related articles", "recent posts",
    "popular posts", "categories", "tags", "archives", "share this", "share", "comments", "leave a comment",
    "leave a reply", "table of contents", "contents", "you may also like", "footer", "navigation",
    "follow us", "get in touch", "read more", "latest posts", "resources", "products", "pricing", "blog",
    "faq", "faqs", "frequently asked questions", "conclusion", "summary", "introduction", "final thoughts",
    "key takeaways", "references", "sources", "about the author", "what's next", "next steps", "overview",
    "features", "testimonials", "our team", "careers", "support", "help", "documentation", "docs",
    "related questions", "people also ask", "in this article", "on this page", "the bottom line",
}
CTA_WORDS = re.compile(r"\b(buy now|shop now|sale|discount|coupon|download|free trial|sign up|subscribe|"
                       r"get started|book a demo|add to cart)\b", re.I)
STOP = set("""a an the and or but of to in on at for from by with without into onto over under about as is are
was were be been being do does did i me my we our you your it its this that these those there here how what
why which when where who whom can could should would will shall may might must than then so if not no yes
vs versus get got make one ones s t during actually really just also very stuff thing things some any all
more much many too there their them they""".split())
TOPIC_TEMPLATES = (
    "what is the best {t}",
    "how to choose {t}",
    "how much does {t} cost",
    "is {t} worth it",
    "what to look for in {t}",
    "common mistakes with {t}",
    "how does {t} work",
)


# ─── page loading ────────────────────────────────────────────────────────────

def section_of(url):
    """First path segment of a URL, or '/' for the homepage and top-level pages."""
    parts = [p for p in urlsplit(url).path.split("/") if p]
    return "/" + parts[0] + "/" if len(parts) > 1 else "/"


def pick_urls(urls, site_host, cap, prefix=""):
    """Same-site HTML-looking URLs under prefix, spread across sections (round-robin) up to cap."""
    by_section = OrderedDict()
    seen = set()
    for u in urls:
        u = u.split("#")[0]
        path = urlsplit(u).path
        if not m.same_site(u, site_host) or SKIP_EXT.search(path) or SKIP_PATH.search(u):
            continue
        if prefix and not (path == prefix or path.startswith(prefix + "/")):
            continue
        if u in seen:
            continue
        seen.add(u)
        by_section.setdefault(section_of(u), []).append(u)
    picked = []
    while len(picked) < cap and any(by_section.values()):
        for sec in list(by_section):
            if by_section[sec] and len(picked) < cap:
                picked.append(by_section[sec].pop(0))
    return picked


def links_in(html, base, site_host):
    out = []
    for href in re.findall(r'(?i)<a[^>]+href=["\']([^"\'#]+)', html or ""):
        u = urljoin(base, href.strip())
        if u.startswith("http") and m.same_site(u, site_host):
            out.append(u.split("?")[0])
    return out


def robots_parser(base):
    """RobotFileParser for the site, or None when robots.txt is missing."""
    r = m.fetch(base.rstrip("/") + "/robots.txt", timeout=15)
    if r["status"] != 200:
        return None
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(r["text"].splitlines())
    return rp


def crawl(site, max_pages, delay):
    """Fetch up to max_pages pages, honouring robots.txt. Returns (pages, notes). pages: [{url, html}]."""
    base = site if "//" in site else "https://" + site
    root = "{0.scheme}://{0.netloc}".format(urlsplit(base))
    site_host = m.host(base)
    prefix = urlsplit(base).path.rstrip("/")  # --site https://x.com/blog reads only /blog
    notes = []
    rp = robots_parser(root)
    urls = m.sitemap_urls(base, limit=max(max_pages * (100 if prefix else 20), 500))
    if urls:
        queue = pick_urls([base] + urls, site_host, max_pages * 2, prefix)
        notes.append(f"Sitemap listed {len(urls)} URL(s)" + (f", {len(queue)} under {prefix}/" if prefix else "")
                     + f"; sampled up to {max_pages} across sections.")
    if not urls or len(queue) <= 1:
        urls = []
        notes.append("No usable sitemap URLs; followed links from the start page instead.")
        queue = [base]
    pages, seen, statuses, blocked = [], set(), defaultdict(int), 0
    while queue and len(pages) < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        if rp and not rp.can_fetch("*", url):
            blocked += 1
            continue
        r = m.fetch(url, timeout=15)
        ctype = (r["headers"].get("Content-Type") or r["headers"].get("content-type") or "text/html").lower()
        if r["status"] != 200 or "html" not in ctype:
            statuses[r["status"] or (r["error"] or "error").split(":")[0]] += 1
            if not pages and sum(statuses.values()) >= 3:
                notes.append("The first pages all failed (bot protection or blocked network?). "
                             "Save pages with another tool and use --from-dir.")
                break
            continue
        pages.append({"url": r["url"] or url, "html": r["text"]})
        if not urls:  # link discovery mode
            for u in pick_urls(links_in(r["text"], url, site_host), site_host, max_pages * 3, prefix):
                if u not in seen:
                    queue.append(u)
        time.sleep(delay)
    if blocked:
        notes.append(f"Skipped {blocked} URL(s) that robots.txt disallows.")
    if statuses:
        detail = ", ".join(f"{k}: {v}" for k, v in sorted(statuses.items(), key=lambda kv: -kv[1]))
        notes.append(f"{sum(statuses.values())} URL(s) failed or were not HTML ({detail}).")
    if not pages:
        notes.append("Couldn't read any page from the site. If it blocks scripts, save 30-150 pages with a "
                     "browser or scraper and re-run with --from-dir (see SKILL.md).")
    return pages, notes


def load_dir(path, site=None):
    """Saved .html files plus optional _urls.json (file name -> URL)."""
    url_map = {}
    map_path = os.path.join(path, "_urls.json")
    if os.path.exists(map_path):
        with open(map_path, encoding="utf-8") as f:
            url_map = json.load(f)
    pages = []
    for fn in sorted(os.listdir(path)):
        if not fn.lower().endswith((".html", ".htm")):
            continue
        with open(os.path.join(path, fn), encoding="utf-8", errors="replace") as f:
            html = f.read()
        url = url_map.get(fn)
        if not url:
            canon = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', html, re.I)
            if canon:
                url = canon.group(1)
            else:
                stem = fn.rsplit(".", 1)[0]
                p = "" if stem == "index" else stem.replace("__", "/")
                url = (site.rstrip("/") + "/" + p) if site else fn
        pages.append({"url": url, "html": html})
    return pages


# ─── candidate extraction ────────────────────────────────────────────────────

def clean_text(text, kind=""):
    t = re.sub(r"\s+", " ", text or "").strip()
    if kind == "title":
        # "How to X | Brand" / "How to X - Brand": keep the longest part
        parts = [p.strip() for p in re.split(r"\s[|–—\-:]{1,2}\s|\s::\s", t) if p.strip()]
        if parts:
            t = max(parts, key=lambda p: len(p.split()))
    t = re.sub(r"^(q\s*[:.]|faq\s*[:.]|question\s*[:.]|step\s*\d+\s*[:.\-]|\d+[.)]\s+|#\d+\s+)", "", t, flags=re.I)
    t = re.sub(r"\s*\((19|20)\d\d\)\s*$", "", t)
    return t.strip(" :;-–—").strip()


def faq_questions(html):
    """Questions from FAQPage / QAPage JSON-LD."""
    out = []
    for block in m.json_ld(html):
        types = block.get("@type")
        types = types if isinstance(types, list) else [types]
        if not any(t in ("FAQPage", "QAPage") for t in types):
            continue
        ents = block.get("mainEntity") or []
        ents = ents if isinstance(ents, list) else [ents]
        for e in ents:
            if isinstance(e, dict) and e.get("name"):
                out.append(str(e["name"]))
    return out


def text_questions(html, limit=10):
    """Question sentences in visible text and FAQ toggles ("People also ask"-style phrasing)."""
    out = []
    for inner in re.findall(r"(?is)<(?:summary|dt)[^>]*>(.*?)</(?:summary|dt)>", html or ""):
        t = m.strip_html(inner)
        if t:
            out.append(("faq-ui", t))
    body = m.strip_html(html)
    for s in re.findall(r"[A-Z][^.!?]{10,160}\?", body):
        words = s.split()
        if 5 <= len(words) <= 25 and words[0].lower().strip("\"'") in QUESTION_STARTS:
            out.append(("text", s))
        if len(out) >= limit * 2:
            break
    return out[: limit * 2]


def extract_candidates(page):
    """All raw candidates on one page: [{text, url, kind, section}]."""
    html, url = page["html"], page["url"]
    raw = []
    title = m.html_title(html)
    if title:
        raw.append(("title", title))
    for lvl, text in m.html_headings(html, "123"):
        raw.append((f"h{lvl}", text))
    for q in faq_questions(html):
        raw.append(("faq", q))
    raw += text_questions(html)
    out, seen = [], set()
    for kind, text in raw:
        t = clean_text(text, kind)
        key = t.lower()
        if not t or key in seen:
            continue
        seen.add(key)
        out.append({"text": t, "url": url, "kind": kind, "section": section_of(url)})
    return out


def word_count(html):
    return len(m.strip_html(html).split())


def looks_client_rendered(html):
    return len(html or "") > 4000 and word_count(html) < 60


# ─── scoring and clustering ──────────────────────────────────────────────────

def stem(w):
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def keywords(text):
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1}


def is_navigation(text):
    t = m.norm(text).strip("?.!:")
    return t in NAV_TEXT or len(t.split()) < 3


RHETORICAL = re.compile(r"^(do you (want|need|know|ever)|are you|have you( ever)?|did you know|ready to|"
                        r"want to|wondering|looking for|need help|what are you waiting)\b", re.I)
# Words that only make sense on the page itself ("Can I cancel this?", "How accurate is it?")
DEICTIC = re.compile(r"\b(this|these|it|them|here|above|below|our|us)\b[\s?.!]*$|\b(this|these|that) (tool|page|"
                     r"post|article|guide|template|product|plan|service|app|site|course|stuff|thing|things|one)\b|"
                     r"\bthe (?!best|top|right|cheapest|most|easiest|fastest|ideal|free)[\w ]{0,30}(tool|checker|generator|calculator|plugin|extension|app|course|trial)\b",
                     re.I)
DEICTIC_ANYWHERE = re.compile(r"\b(is|does|can|will|would|should) this\b|\b(they|he|she|him|her)\b", re.I)
PROSE_OPENER = re.compile(r"^(do|did|does|are|were|can|could|will|would|is|was) (you|they|we|he|she|that|it)\b",
                          re.I)


def question_score(text, kind="", topic_words=None):
    """0-100: how much text looks like a question people actually search for.

    Rewards question openers, comparisons, 6-16 words and 3+ topic words; penalises navigation,
    calls to action, rhetorical questions and questions that only make sense on the page itself."""
    if is_navigation(text) or RHETORICAL.search(text.strip("\"' ")):
        return 0
    words = text.split()
    n = len(words)
    first = words[0].lower().strip("\"'") if words else ""
    low = " " + text.lower() + " "
    score = 0
    if first in QUESTION_STARTS:
        score += 35 if first == "best" else 40
    elif first == "top" or re.match(r"^\d+\s+(best|ways|tips|reasons)", text.lower()):
        score += 15
    if re.search(r"\s(vs\.?|versus)\s", low):
        score += 30 if first not in QUESTION_STARTS else 10
    if text.rstrip().endswith("?"):
        score += 15
    if 6 <= n <= 16:
        score += 25
    elif 4 <= n <= 5:
        score += 10
    elif 17 <= n <= 25:
        score += 5
    elif n > 25:
        score -= 20
    kw = len(keywords(text))
    if kw < 2:
        score -= 30
    elif kw == 2:
        score -= 15
    if DEICTIC.search(text) or DEICTIC_ANYWHERE.search(text):
        score -= 25
    if kind == "text" and PROSE_OPENER.search(text):
        score -= 25  # in-body questions like "Do they want a quick answer?" are usually rhetorical
    score += {"faq": 10, "faq-ui": 5, "yours": 20, "title": 10, "h1": 10, "h2": 5, "h3": 0, "text": -10,
              "topic-template": -10}.get(kind, 0)
    if CTA_WORDS.search(text):
        score -= 20
    if topic_words and keywords(text) & topic_words:
        score += 10
    return max(0, min(100, score))


def similar(a, b):
    """Near-duplicate test on keyword sets."""
    if not a or not b:
        return False
    inter = len(a & b)
    if inter / len(a | b) >= 0.65:
        return True
    small = a if len(a) <= len(b) else b
    return len(small) >= 3 and inter == len(small)


def cluster(cands):
    """Group near-duplicate candidates. Highest score represents the cluster; more pages adds a little."""
    clusters = []
    for c in sorted(cands, key=lambda c: (-c["score"], len(c["text"]))):
        kw = keywords(c["text"])
        for cl in clusters:
            if similar(kw, cl["_kw"]):
                cl["urls"].add(c["url"])
                cl["variants"].append(c["text"])
                break
        else:
            clusters.append(dict(c, _kw=kw, urls={c["url"]}, variants=[c["text"]]))
    out = []
    for cl in clusters:
        pages = len(cl["urls"])
        score = min(100, cl["score"] + min(10, 3 * (pages - 1))) if cl["score"] else 0
        out.append({"question": cl["text"], "source_url": cl["url"], "score": score, "kind": cl["kind"],
                    "section": cl["section"], "pages": pages, "variants": cl["variants"][1:6]})
    out.sort(key=lambda r: (-r["score"], -r["pages"], r["question"].lower()))
    return out


def pick_top(rows, n, per_section=4, per_page=2, min_score=50):
    """Best n questions; on the first pass at most per_section per section and per_page per page."""
    good = [r for r in rows if r["score"] >= min_score]
    picked, count, by_page = [], defaultdict(int), defaultdict(int)
    for r in good:
        if len(picked) < n and count[r["section"]] < per_section and by_page[r["source_url"]] < per_page:
            picked.append(r)
            count[r["section"]] += 1
            by_page[r["source_url"]] += 1
    for r in good:
        if len(picked) >= n:
            break
        if r not in picked:
            picked.append(r)
    return sorted(picked, key=lambda r: (-r["score"], -r["pages"]))


def topic_candidates(topics):
    out = []
    for t in topics:
        for tpl in TOPIC_TEMPLATES:
            out.append({"text": tpl.format(t=t.strip()), "url": "(from --topic)", "kind": "topic-template",
                        "section": "(topic)"})
    return out


def file_candidates(path):
    with open(path, encoding="utf-8") as f:
        lines = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    return [{"text": clean_text(ln), "url": "(your list)", "kind": "yours", "section": "(your list)"}
            for ln in lines]


# ─── analysis ────────────────────────────────────────────────────────────────

def analyse(pages, extra=(), topics=(), top=15):
    topic_words = set()
    for t in topics:
        topic_words |= keywords(t)
    cands = []
    for p in pages:
        cands += extract_candidates(p)
    cands += list(extra) + topic_candidates(topics)
    for c in cands:
        c["score"] = question_score(c["text"], c["kind"], topic_words)
    rows = cluster([c for c in cands if c["score"] > 0])
    sections = defaultdict(lambda: {"pages": 0, "titles": [], "questions": []})
    for p in pages:
        s = sections[section_of(p["url"])]
        s["pages"] += 1
        t = clean_text(m.html_title(p["html"]), "title")
        if t and len(s["titles"]) < 3:
            s["titles"].append(t)
    for r in rows:
        if r["score"] >= 50 and r["section"] in sections:
            sections[r["section"]]["questions"].append(r)
    gaps = [(sec, s) for sec, s in sections.items() if s["pages"] >= 2 and not s["questions"]]
    csr = [p["url"] for p in pages if looks_client_rendered(p["html"])]
    return {"rows": rows, "top": pick_top(rows, top), "sections": dict(sections), "gaps": gaps,
            "csr": csr, "pages": len(pages)}


# ─── output ──────────────────────────────────────────────────────────────────

def write_outputs(res, out, site, notes, script_dir, top_n):
    os.makedirs(out, exist_ok=True)
    rows, top = res["rows"], res["top"]
    with open(os.path.join(out, "questions.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["question", "source_url", "score", "kind", "section", "pages"])
        for r in rows:
            w.writerow([r["question"], r["source_url"], r["score"], r["kind"], r["section"], r["pages"]])
    with open(os.path.join(out, "questions.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(r["question"] for r in top) + ("\n" if top else ""))
    m.save_json(os.path.join(out, "questions.json"),
                {"site": site, "pages": res["pages"], "top": top, "candidates": rows,
                 "gaps": [{"section": s, "pages": d["pages"], "titles": d["titles"]} for s, d in res["gaps"]],
                 "client_rendered": res["csr"], "notes": notes})

    strong = sum(1 for r in rows if r["score"] >= 60)
    L = [f"# Question map: {site or 'your questions'}", ""]
    L.append(f"**{len(top)} questions ready to check; {strong} strong searchable questions (score 60+) "
             f"out of {len(rows)} candidates on {res['pages']} page(s).**")
    L.append("")
    for n in notes:
        L.append(f"- {n}")
    if res["csr"]:
        L.append(f"- Warning: {len(res['csr'])} page(s) have almost no text in the raw HTML and look "
                 "client-side rendered (e.g. " + res["csr"][0] + "). Questions on those pages were missed. "
                 "Re-run with rendered HTML via --from-dir.")
    L += ["", "## Top questions (questions.txt)", ""]
    if top:
        for i, r in enumerate(top, 1):
            L.append(f"{i}. {r['question']}  (score {r['score']}, {r['kind']}, {r['source_url']})")
    else:
        L.append("No candidate scored 50 or more. Pass --topic or --questions with the questions your "
                 "customers ask (Search Console queries with 6+ words work best).")
    if res["sections"]:
        L += ["", "## Question map by section", "", "| Section | Pages | Questions (50+) | Best question |",
              "|---|---|---|---|"]
        for sec, s in sorted(res["sections"].items(), key=lambda kv: -kv[1]["pages"]):
            best = s["questions"][0]["question"] if s["questions"] else "-"
            L.append(f"| `{sec}` | {s['pages']} | {len(s['questions'])} | {best} |")
    if res["gaps"]:
        L += ["", "## Gaps: topics with no question-style page", "",
              "These sections have pages but nothing phrased the way people ask. AI answers are built "
              "around questions, so a page that answers one directly has a better chance of being cited.", ""]
        for sec, s in res["gaps"][:12]:
            L.append(f"- `{sec}` ({s['pages']} pages), e.g. " + "; ".join(f"\"{t}\"" for t in s["titles"]))
    elif res["sections"]:
        L += ["", "## Gaps", "", "Every section with 2+ pages has at least one question-style page."]
    if any(r["kind"] == "topic-template" for r in top):
        L += ["", "Some top questions are templates built from --topic. Replace them with the exact "
              "questions your customers ask before spending credits."]
    n = len(top)
    L += ["", "## Next step", ""]
    if n:
        cost = n * CREDITS_PER_QUESTION
        L.append(f"Check which of these questions Google's AI Overview answers with something weak (an old "
                 f"forum thread, a page dated years ago, an off-topic page, or nothing at all). "
                 f"That uses MentionsAPI: {n} questions x {CREDITS_PER_QUESTION} credits = ~{cost} credits; "
                 f"new accounts get {m.FREE_CREDITS} free, no card.")
        L += ["", "Questions it would check first:", ""] + [f"- {r['question']}" for r in top[:5]]
        cmd = (f"python3 {os.path.join(script_dir, 'snipe.py')} --questions {os.path.join(out, 'questions.txt')} "
               f"--domain {m.host(site) if site else 'yours.com'}")
        L += ["", "```bash", cmd + " --dry-run", "```", "", f"Sign up: {m.signup_url(SKILL, 'report')}"]
    else:
        L.append("Add questions first (--questions or --topic), then run snipe.py.")
    L.append(m.footer(SKILL))
    path = os.path.join(out, "report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", help="Site to read, e.g. https://example.com")
    ap.add_argument("--topic", action="append", default=[], help="Topic to focus on (repeatable)")
    ap.add_argument("--questions", help="File of your own questions, one per line (e.g. Search Console queries)")
    ap.add_argument("--from-dir", help="Folder of saved .html files (+ optional _urls.json) instead of fetching")
    ap.add_argument("--max-pages", type=int, default=150, help="Page cap (default 150)")
    ap.add_argument("--delay", type=float, default=0.3, help="Seconds between requests (default 0.3)")
    ap.add_argument("--top", type=int, default=15, help="Questions to put in questions.txt (default 15)")
    ap.add_argument("--out", help="Output folder (default runs/citation-sniper/<site>)")
    args = ap.parse_args()
    if not (args.site or args.from_dir or args.topic or args.questions):
        ap.error("give --site, --from-dir, --topic or --questions")

    site = args.site
    notes, pages = [], []
    if args.from_dir:
        pages = load_dir(args.from_dir, site)
        notes.append(f"Read {len(pages)} saved page(s) from {args.from_dir}.")
        if not site and pages and pages[0]["url"].startswith("http"):
            site = "{0.scheme}://{0.netloc}".format(urlsplit(pages[0]["url"]))
    elif site:
        print(f"[{SKILL}] Reading {site} (up to {args.max_pages} pages)...", file=sys.stderr)
        pages, notes = crawl(site, args.max_pages, args.delay)
    extra = file_candidates(args.questions) if args.questions else []
    slug = m.slugify(m.host(site) if site else (args.topic[0] if args.topic else "questions"))
    out = args.out or os.path.join("runs", SKILL, slug)
    res = analyse(pages, extra, args.topic, args.top)
    path = write_outputs(res, out, site, notes, os.path.dirname(os.path.abspath(__file__)), args.top)
    print(f"[{SKILL}] {len(res['top'])} top question(s) from {res['pages']} page(s).", file=sys.stderr)
    print(path)


if __name__ == "__main__":
    main()
