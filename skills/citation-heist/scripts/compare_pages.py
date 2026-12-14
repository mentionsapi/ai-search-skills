#!/usr/bin/env python3
"""
compare_pages.py - why is their page cited for your question and yours isn't? (free, no API key)

Fetches the page an AI answer cites (--cited) and your page (--page) and compares them on what plausibly
matters for being cited: a direct answer in the first ~100 words, sub-topic coverage, specific figures,
tables and lists, freshness, author signals, schema types, length, original elements and internal links.

Writes to --out:
  gap.md         side-by-side table, the 5 most important gaps, and the next step
  brief.md       a concrete rewrite brief: the answer paragraph, sections to add, facts to check, schema
  compare.json   everything measured, for agents

Usage:
  python3 compare_pages.py --cited https://competitor.com/guide --page https://yours.com/guide \
      --question "how do I stop my dog pulling on the leash"
  python3 compare_pages.py --baseline runs/citation-heist/<slug>/baseline.json --page https://yours.com/guide
  python3 compare_pages.py --from-dir saved/ --cited URL --page URL --question "..."

--from-dir reads saved HTML instead of fetching: either cited.html + page.html, or any two .html files
plus _urls.json mapping file name to URL.
"""
import argparse
import datetime
import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "citation-heist"
RECON_COST = m.COST["ai_overview"] + m.COST["ai_mode"] + m.COST["chatgpt_live"]

STOP = set("""a an the and or but of to in on at for from by with without into onto over under about as is are
was were be been being do does did i me my we our you your it its this that these those there here how what
why which when where who whom can could should would will shall may might must than then so if not no yes
vs versus get got make s t""".split())
QUESTION_STARTS = ("how", "what", "why", "which", "when", "where", "who", "can", "is", "are", "should",
                   "do", "does", "will", "could", "would")
FIGURE = re.compile(r"(\$\s?\d[\d,.]*|\b\d[\d,.]*\s?(%|percent|x\b|usd|eur|gbp|kg|g\b|lbs?|oz|mg|ml|cm|mm|km|"
                    r"m\b|ft|in\b|inch(es)?|mph|seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|"
                    r"years?|times|people|users|customers|dogs|steps)|\b\d{2,}[\d,.]*\b)", re.I)
FIRST_HAND = re.compile(r"\b(we tested|i tested|we tried|i tried|in our (experience|tests?|testing)|"
                        r"in my experience|we found|i found|our data|our survey|we surveyed|hands-on|"
                        r"we measured|i measured|our results|we reviewed|after testing|we compared)\b", re.I)
CREDENTIAL = re.compile(r"\b(MD|PhD|DVM|RN|CPA|CFA|JD|MBA|CPDT-KA|board[- ]certified|certified|licensed|"
                        r"registered dietitian|veterinarian|attorney|engineer)\b")
BYLINE = re.compile(r"\b(written by|reviewed by|fact[- ]checked by|medically reviewed|edited by|"
                    r"author:|by [A-Z][a-z]+ [A-Z][a-z]+)", re.I)
MONTHS = ("january february march april may june july august september october november december").split()
VISIBLE_DATE = re.compile(r"\b(updated|last updated|reviewed|published|modified)\s*(on|:)?\s*"
                          r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}|"
                          r"\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}|"
                          r"\d{4}-\d{2}-\d{2})", re.I)
BOILERPLATE_HEADING = re.compile(
    r"^(related|share|newsletter|subscribe|sign up|join|donate|get involved|follow us|comments?|leave a (reply|comment)|"
    r"about the author|you may also like|more (resources|articles|posts)|recent posts|popular|see how|table of contents|"
    r"contents|in this article|references|sources|disclaimer|footer|menu|search|categories|tags|"
    r"conclusion|summary|final thoughts|key takeaways|frequently asked questions|faqs?)\b", re.I)
GENERIC_SCHEMA = {"WebSite", "WebPage", "BreadcrumbList", "SiteNavigationElement", "ImageObject", "ListItem",
                  "SearchAction", "EntryPoint", "ReadAction", "WPHeader", "WPFooter", "WPSideBar"}


# ─── text helpers ────────────────────────────────────────────────────────────

def stem(w):
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text):
    return [stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower())]


def keywords(text):
    return {t for t in tokens(text) if t not in STOP and len(t) > 1}


def main_html(html):
    """The article/main part of a page with scripts, nav, header, footer, asides and forms removed."""
    h = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", html or "")
    for tag in ("article", "main"):
        found = re.search(r"(?is)<%s\b[^>]*>(.*)</%s>" % (tag, tag), h)
        if found and len(m.strip_html(found.group(1)).split()) > 80:
            h = found.group(1)
            break
    else:
        body = re.search(r"(?is)<body\b[^>]*>(.*)</body>", h)
        h = body.group(1) if body else h
    return re.sub(r"(?is)<(nav|header|footer|aside|form)\b.*?</\1>", " ", h)


def parse_date(text):
    t = (text or "").strip()
    iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    try:
        if iso:
            return datetime.date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        mdy = re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", t, re.I)
        if mdy:
            return datetime.date(int(mdy.group(3)), [x[:3] for x in MONTHS].index(mdy.group(1).lower()) + 1,
                                 int(mdy.group(2)))
        dmy = re.search(r"(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})", t, re.I)
        if dmy:
            return datetime.date(int(dmy.group(3)), [x[:3] for x in MONTHS].index(dmy.group(2).lower()) + 1,
                                 int(dmy.group(1)))
    except (ValueError, IndexError):
        return None
    return None


def schema_types(blocks):
    """Top-level JSON-LD types (m.json_ld already unpacks @graph); nested Answer/Person nodes are ignored."""
    out = set()
    for b in blocks:
        t = b.get("@type")
        for x in (t if isinstance(t, list) else [t]):
            if isinstance(x, str):
                out.add(x)
    return out


def text_blocks(html):
    """Visible text split at block elements, so headings and paragraphs don't run together."""
    h = re.sub(r"(?is)</?(p|div|h[1-6]|li|tr|td|th|br|section|blockquote|ul|ol|table|figcaption|dt|dd)\b[^>]*>",
               "\n", html or "")
    return [ln for ln in (m.strip_html(x) for x in h.split("\n")) if ln]


def ld_value(blocks, key):
    """First value of key anywhere in the JSON-LD blocks."""
    stack = list(blocks)
    while stack:
        node = stack.pop(0)
        if isinstance(node, dict):
            if key in node and node[key]:
                return node[key]
            stack += list(node.values())
        elif isinstance(node, list):
            stack += node
    return None


def author_names(blocks, html):
    a = ld_value(blocks, "author")
    names = []
    for x in (a if isinstance(a, list) else [a]):
        if isinstance(x, dict) and x.get("name"):
            names.append(str(x["name"]))
        elif isinstance(x, str):
            names.append(x)
    meta = re.search(r'<meta[^>]+name=["\']author["\'][^>]*content=["\']([^"\']+)', html or "", re.I)
    if meta:
        names.append(meta.group(1))
    return list(dict.fromkeys(n.strip() for n in names if n.strip()))


# ─── page features ───────────────────────────────────────────────────────────

def page_features(html, url, question, today):
    blocks = m.json_ld(html)
    main = main_html(html)
    text = m.strip_html(main)
    words = text.split()
    h1s = [t for lvl, t in m.html_headings(main, "1")] or [t for lvl, t in m.html_headings(html, "1")]
    after_h1 = main
    h1_end = re.search(r"(?is)</h1>", main)
    if h1_end:
        after_h1 = main[h1_end.end():]
    opening_words = m.strip_html(after_h1).split()[:100]
    opening = " ".join(opening_words)
    q_kw = keywords(question)
    open_kw = keywords(opening)
    coverage = len(q_kw & open_kw) / len(q_kw) if q_kw else 0.0
    headings = [(lvl, t) for lvl, t in m.html_headings(main, "23")]
    q_heads = [t for _, t in headings if t.rstrip().endswith("?") or t.split()[0].lower() in QUESTION_STARTS]

    modified = ld_value(blocks, "dateModified")
    published = ld_value(blocks, "datePublished")
    for prop, slot in (("article:modified_time", "mod"), ("og:updated_time", "mod"),
                       ("article:published_time", "pub")):
        found = re.search(r'<meta[^>]+property=["\']%s["\'][^>]*content=["\']([^"\']+)' % prop, html, re.I)
        if found:
            if slot == "mod" and not modified:
                modified = found.group(1)
            if slot == "pub" and not published:
                published = found.group(1)
    visible = VISIBLE_DATE.search(m.strip_html(html)[:20000])
    time_tag = re.search(r'<time[^>]+datetime=["\']([^"\']+)', html, re.I)
    dates = [parse_date(str(x)) for x in (modified, published, visible.group(3) if visible else None,
                                          time_tag.group(1) if time_tag else None) if x]
    dates = [d for d in dates if d and d <= today + datetime.timedelta(days=2)]
    latest = max(dates) if dates else None

    site = m.host(url)
    links = re.findall(r'(?is)<a\b[^>]*href=["\']([^"\'#]+)', main)
    internal = [u for u in links if u.startswith("/") or (u.startswith("http") and m.same_site(u, site))]
    external = [u for u in links if u.startswith("http") and not m.same_site(u, site)]
    authors = author_names(blocks, html)
    types = schema_types(blocks)
    return {
        "url": url,
        "title": m.html_title(html),
        "h1": h1s[0] if h1s else "",
        "words": len(words),
        "csr": len(html or "") > 4000 and len(words) < 80,
        "opening": opening,
        "answer_coverage": round(coverage, 2),
        "direct_answer": coverage >= 0.6 and len(opening_words) >= 20,
        "question_terms": sorted(q_kw),
        "missing_terms_in_opening": sorted(q_kw - open_kw),
        "headings": [t for _, t in headings],
        "question_headings": q_heads,
        "figures": len(FIGURE.findall(text)),
        "tables": len(re.findall(r"(?i)<table\b", main)),
        "lists": len(re.findall(r"(?i)<(ul|ol)\b", main)),
        "list_items": len(re.findall(r"(?i)<li\b", main)),
        "date": latest.isoformat() if latest else None,
        "age_days": (today - latest).days if latest else None,
        "has_date_modified": bool(modified),
        "authors": authors,
        "byline": bool(authors) or bool(BYLINE.search(text[:3000])) or bool(
            re.search(r'(?i)class=["\'][^"\']*(author|byline)', html or "")),
        "credentials": bool(CREDENTIAL.search(text)),
        "schema_types": sorted(types - GENERIC_SCHEMA),
        "faq": "FAQPage" in types or len(q_heads) >= 3,
        "images": len(re.findall(r"(?i)<img\b", main)),
        "figures_captioned": len(re.findall(r"(?i)<figcaption\b", main)),
        "video": len(re.findall(r"(?i)<video\b|<iframe[^>]+(youtube|vimeo|wistia|loom)", main)),
        "quotes": len(re.findall(r"(?i)<blockquote\b", main)),
        "first_hand": len(FIRST_HAND.findall(text)),
        "internal_links": len(internal),
        "external_links": len(external),
        "_text": text,
        "_blocks": text_blocks(main),
    }


# ─── comparison ──────────────────────────────────────────────────────────────

def missing_sections(cited, yours):
    """Cited page headings with no similar heading on your page."""
    out = []
    your_kw = [keywords(h) for h in yours["headings"]]
    for h in cited["headings"]:
        kw = keywords(h)
        if len(kw) < 1 or len(h.split()) > 18 or BOILERPLATE_HEADING.search(h.strip()):
            continue
        if not any(kw and len(kw & y) / len(kw) >= 0.5 for y in your_kw):
            out.append(h)
    return out


def missing_facts(cited, yours, limit=8):
    """Sentences with figures on the cited page whose figures don't appear on your page."""
    your_text = yours["_text"]
    out = []
    sentences = [x for b in cited["_blocks"] for x in re.split(r"(?<=[.!?])\s+", b)]
    for s in sentences:
        n = len(s.split())
        if not (6 <= n <= 35):
            continue
        figs = [f[0].strip() for f in FIGURE.findall(s)]
        figs = [f for f in figs if not re.fullmatch(r"(19|20)\d\d", f)]
        if figs and not any(f in your_text for f in figs):
            out.append(s.strip())
        if len(out) >= limit:
            break
    return out


def ratio_gap(theirs, mine):
    return 0.0 if theirs <= 0 or mine >= theirs * 0.75 else round(1 - mine / theirs, 2)


def find_gaps(cited, yours):
    """Ranked gaps: [{factor, weight, severity, score, detail, fix}]."""
    g = []

    def add(factor, weight, severity, detail, fix):
        if severity > 0:
            g.append({"factor": factor, "weight": weight, "severity": round(min(1.0, severity), 2),
                      "score": round(weight * min(1.0, severity), 1), "detail": detail, "fix": fix})

    if not yours["direct_answer"]:
        sev = 1.0 if cited["direct_answer"] else 0.6
        add("Direct answer in the first 100 words", 10, sev,
            f"Your opening covers {int(yours['answer_coverage'] * 100)}% of the question's key terms; the cited "
            f"page's covers {int(cited['answer_coverage'] * 100)}%.",
            "Open with a 40-60 word answer to the exact question, before any background.")
    missing = missing_sections(cited, yours)
    if missing:
        add("Sub-topic coverage", 8, len(missing) / max(3, len(cited["headings"])) + 0.2,
            f"{len(missing)} of the cited page's sections {'has' if len(missing) == 1 else 'have'} no match on yours.",
            "Add sections for: " + "; ".join(missing[:5]) + ".")
    if len(cited["question_headings"]) > len(yours["question_headings"]):
        add("Question-style headings", 5,
            ratio_gap(len(cited["question_headings"]), len(yours["question_headings"])),
            f"Cited page: {len(cited['question_headings'])}; yours: {len(yours['question_headings'])}.",
            "Phrase key H2/H3s as the questions people ask, each answered in its first sentence.")
    data_sev = ratio_gap(cited["figures"], yours["figures"])
    fixes = ["add concrete figures with sources"] if data_sev else []
    if cited["tables"] and not yours["tables"]:
        data_sev += 0.4
        fixes.append("add a comparison table")
    if cited["list_items"] >= 5 and yours["list_items"] < cited["list_items"] / 2:
        data_sev += 0.2
        fixes.append("put steps or options in lists")
    add("Specific numbers, tables and lists", 7, data_sev,
        f"Figures {cited['figures']} vs {yours['figures']}; tables {cited['tables']} vs {yours['tables']}; "
        f"list items {cited['list_items']} vs {yours['list_items']}.",
        "; ".join(fixes).capitalize() + ".")
    if cited["date"] and (not yours["date"] or (yours["age_days"] or 0) - (cited["age_days"] or 0) > 180):
        add("Freshness", 6, 1.0 if not yours["date"] else 0.7,
            f"Cited page dated {cited['date']}; yours {yours['date'] or 'shows no date'}.",
            "Update the facts, show a visible 'Updated <month year>' line, and set dateModified in the schema.")
    elif not yours["date"]:
        add("Freshness", 6, 0.4, "Neither page shows a clear date; yours could be the one that does.",
            "Show a visible 'Updated <month year>' line and set dateModified in the schema.")
    if (cited["byline"] and not yours["byline"]) or (cited["credentials"] and not yours["credentials"]):
        add("Author and expertise", 5, 1.0 if not yours["byline"] else 0.6,
            f"Cited page: byline {'yes' if cited['byline'] else 'no'}, credentials "
            f"{'yes' if cited['credentials'] else 'no'}; yours: byline {'yes' if yours['byline'] else 'no'}, "
            f"credentials {'yes' if yours['credentials'] else 'no'}.",
            "Add a named author with relevant experience, a short bio and a link to an author page.")
    missing_types = sorted(set(cited["schema_types"]) - set(yours["schema_types"]))
    if missing_types:
        add("Structured data", 4, len(missing_types) / 3,
            "Cited page has schema types yours lacks: " + ", ".join(missing_types) + ".",
            "Add matching JSON-LD where it describes the page truthfully (" + ", ".join(missing_types[:4]) + ").")
    add("Depth (word count)", 4, ratio_gap(cited["words"], yours["words"]),
        f"{cited['words']} vs {yours['words']} words.",
        "Cover the missing sub-topics; length follows. Don't pad.")
    orig_theirs = cited["images"] + cited["video"] * 2 + cited["quotes"] + cited["first_hand"] * 2
    orig_mine = yours["images"] + yours["video"] * 2 + yours["quotes"] + yours["first_hand"] * 2
    add("Original elements", 5, ratio_gap(orig_theirs, orig_mine),
        f"Images {cited['images']} vs {yours['images']}; video {cited['video']} vs {yours['video']}; "
        f"quotes {cited['quotes']} vs {yours['quotes']}; first-hand phrases {cited['first_hand']} vs "
        f"{yours['first_hand']}.",
        "Add your own photos or screenshots, a short example from real experience, or an expert quote.")
    add("Internal links", 2, ratio_gap(cited["internal_links"], yours["internal_links"]),
        f"{cited['internal_links']} vs {yours['internal_links']} links to the same site from the content.",
        "Link to your related guides from the body, and link to this page from them.")
    g.sort(key=lambda x: -x["score"])
    return g


def yn(v):
    return "yes" if v else "no"


def table_rows(c, y):
    return [
        ("Direct answer in first 100 words", f"{yn(c['direct_answer'])} ({int(c['answer_coverage'] * 100)}% of key terms)",
         f"{yn(y['direct_answer'])} ({int(y['answer_coverage'] * 100)}% of key terms)"),
        ("Words", c["words"], y["words"]),
        ("H2/H3 sections", len(c["headings"]), len(y["headings"])),
        ("Question-style headings", len(c["question_headings"]), len(y["question_headings"])),
        ("Specific figures", c["figures"], y["figures"]),
        ("Tables / list items", f"{c['tables']} / {c['list_items']}", f"{y['tables']} / {y['list_items']}"),
        ("Date shown", c["date"] or "none", y["date"] or "none"),
        ("dateModified set", yn(c["has_date_modified"]), yn(y["has_date_modified"])),
        ("Author / byline", ", ".join(c["authors"][:2]) or yn(c["byline"]), ", ".join(y["authors"][:2]) or yn(y["byline"])),
        ("Credentials mentioned", yn(c["credentials"]), yn(y["credentials"])),
        ("Schema types", ", ".join(c["schema_types"]) or "none", ", ".join(y["schema_types"]) or "none"),
        ("Images / video / quotes", f"{c['images']} / {c['video']} / {c['quotes']}",
         f"{y['images']} / {y['video']} / {y['quotes']}"),
        ("First-hand phrases", c["first_hand"], y["first_hand"]),
        ("Internal links in content", c["internal_links"], y["internal_links"]),
    ]


# ─── output ──────────────────────────────────────────────────────────────────

def quote(text, n=40):
    w = (text or "").split()
    return " ".join(w[:n]) + (" ..." if len(w) > n else "")


def write_outputs(cited, yours, question, out, script_dir, baseline=None):
    os.makedirs(out, exist_ok=True)
    gaps = find_gaps(cited, yours)
    top = gaps[:5]
    missing = missing_sections(cited, yours)
    facts = missing_facts(cited, yours)
    data = {"question": question, "cited": {k: v for k, v in cited.items() if not k.startswith("_")},
            "yours": {k: v for k, v in yours.items() if not k.startswith("_")}, "gaps": gaps,
            "missing_sections": missing, "facts_to_check": facts, "baseline": baseline}
    m.save_json(os.path.join(out, "compare.json"), data)

    G = [f"# Citation gap: \"{question}\"", "",
         f"- Cited page: {cited['url']}", f"- Your page: {yours['url']}", ""]
    for who, p in (("cited page", cited), ("your page", yours)):
        if p["csr"]:
            G.append(f"> Warning: the {who} has almost no text in its raw HTML and looks client-side rendered. "
                     "Save the rendered HTML and re-run with --from-dir before trusting this comparison.")
    if top:
        G.append(f"**Biggest gap: {top[0]['factor'].lower()}.** {top[0]['detail']}")
    else:
        G.append("**No clear on-page gap.** Your page matches or beats the cited page on everything measured "
                 "here, so the difference is likely something this doesn't measure (links, brand, site "
                 "reputation, or simply run-to-run variation).")
    G += ["", "| Factor | Cited page | Your page |", "|---|---|---|"]
    G += [f"| {a} | {b} | {c} |" for a, b, c in table_rows(cited, yours)]
    G += ["", "## The 5 most important gaps", ""]
    for i, x in enumerate(top, 1):
        G += [f"{i}. **{x['factor']}** (importance {x['weight']}/10). {x['detail']} Fix: {x['fix']}"]
    if not top:
        G.append("None found.")
    G += ["", "## What this did and didn't measure", "",
          "- On-page factors only, from the HTML. Links, brand strength and site reputation also matter and "
          "aren't measured here.",
          "- These factors are plausible, not confirmed: no AI engine publishes how it picks citations.",
          "- Rewrite brief: brief.md.", ""]
    G += ["## Next step", ""]
    if baseline:
        G += ["Make the changes in brief.md, publish, then wait at least 7 days and re-check the same three "
              "surfaces against your baseline (85 credits):", "", "```bash",
              f"python3 {shlex.quote(os.path.join(script_dir, 'recheck.py'))} --baseline {shlex.quote(baseline)}",
              "```"]
    else:
        G += [f"See who Google's AI Overview, AI Mode and ChatGPT actually cite for \"{question}\" right now, "
              f"and save a baseline to measure your rewrite against. That uses MentionsAPI: ~{RECON_COST} "
              f"credits now and ~{RECON_COST} for the re-check after 7+ days ({2 * RECON_COST} total; new "
              f"accounts get {m.FREE_CREDITS} free, no card).", "", "```bash",
              f"python3 {shlex.quote(os.path.join(script_dir, 'recon.py'))} --question {shlex.quote(question)} "
              f"--domain {m.host(yours['url'])} --page {shlex.quote(yours['url'])} --dry-run",
              "```", "", f"Sign up: {m.signup_url(SKILL, 'report')}"]
    G.append(m.footer(SKILL))
    with open(os.path.join(out, "gap.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(G))

    B = [f"# Rewrite brief: \"{question}\"", "", f"Page to rewrite: {yours['url']}",
         f"Page to beat: {cited['url']}", "",
         "## 1. Put the answer at the top", "",
         f"Directly under the H1, write 40-60 words that answer \"{question}\" in the first sentence, then "
         "give the one or two specifics that matter most (a number, a step, a condition).",
         "Use these words from the question: " + ", ".join(yours["question_terms"]) + "."]
    if yours["missing_terms_in_opening"]:
        B.append("Your opening currently misses: " + ", ".join(yours["missing_terms_in_opening"]) + ".")
    B += ["", f"- Your current opening: \"{quote(yours['opening'])}\"",
          f"- The cited page opens with: \"{quote(cited['opening'], 30)}\" (for reference; don't copy it)", ""]
    B += ["## 2. Sections to add", ""]
    B += [f"- {h}" for h in missing[:10]] or ["- None missing: your headings already cover the cited page's."]
    B += ["", "## 3. Facts and specifics to include", "",
          "Figures on the cited page that yours doesn't have. Check each one, find your own source or data, "
          "and write it in your own words. Don't copy, and don't use any you can't verify.", ""]
    B += [f"- \"{quote(s, 30)}\"" for s in facts] or ["- No figure-bearing sentences missing."]
    B += ["", "## 4. Freshness and expertise", ""]
    B.append(f"- Show a visible \"Updated <month year>\" line and set `dateModified` (cited page: "
             f"{cited['date'] or 'no date'}; yours: {yours['date'] or 'no date'}).")
    if not yours["byline"] or (cited["credentials"] and not yours["credentials"]):
        B.append("- Add a named author with relevant, real experience, a one-line bio and an author page.")
    if cited["first_hand"] > yours["first_hand"] or cited["images"] > yours["images"]:
        B.append("- Add something only you have: your own photos or screenshots, a result from your own "
                 "testing, a short customer example.")
    B += ["", "## 5. Schema to add", ""]
    want = sorted(set(cited["schema_types"]) - set(yours["schema_types"]))
    if not {"Article", "BlogPosting", "NewsArticle"} & set(yours["schema_types"]):
        want = sorted((set(want) - {"Article"}) | {"Article (with author, datePublished, dateModified)"})
    if len(yours["question_headings"]) >= 3 and "FAQPage" not in yours["schema_types"]:
        want = sorted(set(want) | {"FAQPage (only if the Q&A is visible on the page)"})
    B += [f"- {t}" for t in want] or ["- Nothing obvious missing."]
    B += ["", "Schema helps machines read the page. It doesn't earn citations on its own.", "",
          "## 6. Rules for the rewrite", "",
          "- Answer the exact question first. Background goes after.",
          "- Every number needs a source or first-hand evidence. Don't invent statistics, tests or experience.",
          "- Keep what already works on your page; add, don't replace wholesale.",
          "- Re-check only after the page is published and at least 7 days have passed."]
    B.append(m.footer(SKILL))
    with open(os.path.join(out, "brief.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(B))
    return os.path.join(out, "gap.md"), os.path.join(out, "brief.md"), gaps


def load_from_dir(path, cited_url, page_url):
    url_map = {}
    mp = os.path.join(path, "_urls.json")
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            url_map = json.load(f)
    by_url = {u: fn for fn, u in url_map.items()}

    def read(fn):
        with open(os.path.join(path, fn), encoding="utf-8", errors="replace") as f:
            return f.read()
    out = {}
    for role, url in (("cited", cited_url), ("page", page_url)):
        fn = by_url.get(url) if url else None
        if not fn and os.path.exists(os.path.join(path, role + ".html")):
            fn = role + ".html"
        if not fn:
            sys.exit(f"--from-dir: no file for the {role} page. Save it as {role}.html or map it in _urls.json.")
        out[role] = (read(fn), url or url_map.get(fn) or fn)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cited", help="URL of the page the AI answer cites now")
    ap.add_argument("--page", help="URL of your page that should be cited instead")
    ap.add_argument("--question", help="The question the AI answers, as people ask it")
    ap.add_argument("--baseline", help="baseline.json from recon.py (fills in --question and --cited)")
    ap.add_argument("--from-dir", help="Folder with saved HTML (cited.html + page.html, or _urls.json)")
    ap.add_argument("--out", help="Output folder (default: next to the baseline, or runs/citation-heist/<slug>)")
    args = ap.parse_args()

    baseline = None
    if args.baseline:
        with open(args.baseline, encoding="utf-8") as f:
            baseline = json.load(f)
        args.question = args.question or baseline.get("question")
        args.cited = args.cited or baseline.get("top_competitor_url")
        args.page = args.page or baseline.get("page")
    if not args.question:
        ap.error("--question is required (or pass --baseline)")
    if not args.from_dir and not (args.cited and args.page):
        ap.error("give --cited and --page URLs, or --from-dir")
    out = args.out or (os.path.dirname(os.path.abspath(args.baseline)) if args.baseline
                       else os.path.join("runs", SKILL, m.slugify(args.question)))
    today = datetime.date.today()
    if args.from_dir:
        loaded = load_from_dir(args.from_dir, args.cited, args.page)
        (c_html, c_url), (p_html, p_url) = loaded["cited"], loaded["page"]
    else:
        pages = []
        for url in (args.cited, args.page):
            r = m.fetch(url, timeout=20)
            if r["status"] != 200 or not r["text"]:
                sys.exit(f"Couldn't fetch {url} ({r['error'] or r['status']}). Save the page as HTML and use "
                         "--from-dir (see --help).")
            pages.append((r["text"], url))
        (c_html, c_url), (p_html, p_url) = pages
    cited = page_features(c_html, c_url, args.question, today)
    yours = page_features(p_html, p_url, args.question, today)
    gap_path, brief_path, gaps = write_outputs(cited, yours, args.question, out,
                                               os.path.dirname(os.path.abspath(__file__)),
                                               os.path.abspath(args.baseline) if args.baseline else None)
    if gaps:
        m.eprint(f"[{SKILL}] Biggest gap: {gaps[0]['factor']}. Brief: {brief_path}")
    print(gap_path)


if __name__ == "__main__":
    main()
