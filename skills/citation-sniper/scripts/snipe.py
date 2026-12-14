#!/usr/bin/env python3
"""
snipe.py - which of your questions does Google's AI answer with something you can beat?

For each question, asks MentionsAPI for Google's AI Overview (optionally AI Mode too) and scores every
cited source for weakness: forum and Reddit threads, pages dated years ago, off-topic or thin pages,
answers that cite almost nothing. Ranks the questions into a snipe list, with what's cited now, why it's
beatable and a one-line angle for the page to write. See references/weakness-scoring.md.

Requires a MentionsAPI key (new accounts get 300 free credits, no card):
  export MENTIONSAPI_KEY=lvk_live_...

Usage:
  python3 snipe.py --questions runs/citation-sniper/example-com/questions.txt --domain example.com --dry-run
  python3 snipe.py --questions questions.txt --domain example.com
  python3 snipe.py -q "how do I stop my dog pulling on the leash" --domain example.com --modes ai_overview,ai_mode

Default: 15 questions x ai_overview (15 credits) = 225 credits. ai_mode adds 35 credits per question.
After the API step, the cited pages are fetched (free, no key) to measure length and visible dates;
pass --no-fetch to skip that.
"""
import argparse
import csv
import datetime
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "citation-sniper"
SURFACE_MODE = {"ai_overview": "ai_overview", "ai_mode": "ai_mode"}
BEATABLE = 30          # a source with weakness >= this is "beatable"
SNIPE_MIN = 35         # a question with opportunity >= this (and a beatable source) goes on the snipe list
THIN_WORDS = 300

STOP = set("""a an the and or but of to in on at for from by with without into onto over under about as is are
was were be been being do does did i me my we our you your it its this that these those there here how what
why which when where who whom can could should would will shall may might must than then so if not no yes
vs versus get got make s t best top guide""".split())

FORUM_HOSTS = ("reddit.com", "quora.com", "stackoverflow.com", "stackexchange.com", "superuser.com",
               "serverfault.com", "askubuntu.com", "mathoverflow.net", "answers.yahoo.com", "city-data.com",
               "warriorforum.com", "blackhatworld.com", "avsforum.com", "bogleheads.org", "fodors.com",
               "physicsforums.com", "answers.microsoft.com", "community.spiceworks.com")
SOCIAL_HOSTS = ("facebook.com", "x.com", "twitter.com", "instagram.com", "tiktok.com", "pinterest.com",
                "threads.net", "linkedin.com")
OPEN_PUBLISHING = ("medium.com", "dev.to", "hashnode.dev", "substack.com", "blogspot.com", "wordpress.com",
                   "tumblr.com", "hubpages.com", "vocal.media", "ezinearticles.com")
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")
AUTHORITY_HOSTS = ("wikipedia.org", "who.int", "mayoclinic.org", "clevelandclinic.org", "britannica.com",
                   "developer.mozilla.org", "nhs.uk", "cdc.gov", "nih.gov")
FORUM_PATH = re.compile(r"/(forum|forums|threads?|discussion|discussions|community|questions|t)/|/showthread|"
                        r"ShowTopic|/r/[^/]+/comments/", re.I)
FORUM_SUB = re.compile(r"^(forum|forums|community|discuss|discussions|boards|answers)\.", re.I)
LISTICLE = re.compile(r"^\s*(the\s+)?(top\s+)?\d+\s+\w+|\blist of\b|\bbest\b.*\b(of|in)\s+(19|20)\d\d", re.I)
YEAR = re.compile(r"(?<!\d)(199\d|20[0-3]\d)(?!\d)")


# ─── text helpers ────────────────────────────────────────────────────────────

def stem(w):
    for suf in ("ing", "ies", "es", "ed", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def keywords(text):
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 1}


def url_words(url):
    path = re.sub(r"^https?://[^/]+", "", url or "").split("?")[0]
    return " ".join(re.split(r"[/\-_.]+", path))


def years_in(url, title):
    """Years mentioned in the URL path or title (query strings ignored)."""
    path = re.sub(r"^https?://[^/]+", "", url or "").split("?")[0]
    return [int(y) for y in YEAR.findall(path + " " + (title or ""))]


def in_hosts(h, hosts):
    return any(h == d or h.endswith("." + d) for d in hosts)


def source_type(url):
    """forum | social | open-publishing | video | authority | web"""
    h = m.host(url)
    path = re.sub(r"^https?://[^/]+", "", url or "")
    if in_hosts(h, FORUM_HOSTS) or FORUM_SUB.match(h) or (FORUM_PATH.search(path) and not in_hosts(h, VIDEO_HOSTS)):
        return "forum"
    if h.endswith("facebook.com") and "/groups/" in path:
        return "forum"
    if h.endswith("tripadvisor.com") or ".tripadvisor." in "." + h:
        return "forum" if re.search(r"ShowTopic|/Forum", path) else "web"
    if h.endswith("linkedin.com") and "/pulse/" in path:
        return "open-publishing"
    if in_hosts(h, SOCIAL_HOSTS):
        return "social"
    if in_hosts(h, OPEN_PUBLISHING):
        return "open-publishing"
    if in_hosts(h, VIDEO_HOSTS):
        return "video"
    if in_hosts(h, AUTHORITY_HOSTS) or re.search(r"\.(gov|edu|mil)(\.[a-z]{2})?$|\.ac\.[a-z]{2}$|\.gov\.[a-z]{2}$", h):
        return "authority"
    return "web"


# ─── scoring ─────────────────────────────────────────────────────────────────

def score_source(cite, question, today, page=None):
    """Weakness 0-100 for one cited source, with reasons. page: optional fetched facts
    {words, date (YYYY-MM-DD), csr, error}."""
    url, title = cite.get("url", ""), (cite.get("title") or "").strip()
    stype = source_type(url)
    w, reasons, tags = 0, [], []
    if stype == "forum":
        w += 40
        reasons.append("forum / Q&A thread")
        tags.append("ugc")
    elif stype == "social":
        w += 35
        reasons.append("social media post")
        tags.append("ugc")
    elif stype == "open-publishing":
        w += 25
        reasons.append("open publishing platform (anyone can post)")
        tags.append("ugc")
    elif stype == "authority":
        w -= 25
        reasons.append("authoritative reference (hard to displace)")
    elif stype == "video":
        reasons.append("video (a page competes for a different slot)")

    years = years_in(url, title)
    year = max(years) if years else None
    page = page or {}
    dated = None
    if page.get("date"):
        try:
            dated = datetime.date.fromisoformat(page["date"][:10])
        except ValueError:
            dated = None
    age_years = None
    if dated:
        age_years = (today - dated).days / 365.25
        year = dated.year
    elif year:
        age_years = today.year - year
    if age_years is not None and age_years >= 2:
        w += 40 if age_years >= 4 else 30
        reasons.append(f"dated {year}" + (" (page date)" if dated else ""))
        tags.append("stale")

    q_kw = keywords(question)
    s_kw = keywords(title + " " + url_words(url))
    overlap = len(q_kw & s_kw) / len(q_kw) if q_kw else 1.0
    if title and q_kw and overlap < 0.25 and stype not in ("video",):
        listicle = bool(LISTICLE.search(title))
        w += 30 if listicle else 20
        reasons.append("generic listicle on another topic" if listicle else "about a different topic")
        tags.append("offtopic")

    words = page.get("words")
    if words is not None and not page.get("csr") and words < THIN_WORDS and stype not in ("video", "social"):
        w += 20
        reasons.append(f"thin (~{words} words)")
        tags.append("thin")
    return {"url": url, "title": title, "domain": m.host(url), "type": stype, "year": year,
            "words": words, "weakness": max(0, min(100, w)), "reasons": reasons, "tags": tags}


def classify_slot(question, slot_name, slot, domain, today, pages=None):
    """One (question, surface) result. status: snipe | defend | hard | no_ai_answer."""
    pages = pages or {}
    cites = m.citations(slot)
    yours = [c["url"] for c in cites if m.same_site(c["url"], domain)]
    base = {"question": question, "surface": slot_name, "label": m.SLOT_LABEL.get(slot_name, slot_name),
            "your_urls": yours, "sources": [], "opportunity": 0, "mentioned": bool(slot.get("mentioned"))}
    if slot.get("surface_present") is False:
        return dict(base, status="no_ai_answer")
    if yours:
        others = [score_source(c, question, today, pages.get(c["url"])) for c in cites
                  if not m.same_site(c["url"], domain)]
        return dict(base, status="defend", sources=others)
    if not cites:
        return dict(base, status="snipe", opportunity=90, reasons=["no web page cited"], tags=["none"])
    sources = [score_source(c, question, today, pages.get(c["url"])) for c in cites]
    sources.sort(key=lambda s: -s["weakness"])
    weak = [s for s in sources if s["weakness"] >= BEATABLE]
    share = len(weak) / len(sources)
    opp = 0.5 * sources[0]["weakness"] + 40 * share
    tags = []
    if len(sources) <= 2:
        opp += 15
        tags.append("few")
    opp = int(round(min(100, opp)))
    status = "snipe" if (weak or "few" in tags) and opp >= SNIPE_MIN else "hard"
    return dict(base, status=status, opportunity=opp, sources=sources, tags=tags)


def angle(row, today):
    """One-line angle for the page to write, from the strongest weakness."""
    st = row["status"]
    if st == "no_ai_answer":
        return ("Google shows no AI answer here: compete in the regular results, or target a longer version "
                "of the question.")
    if st == "defend":
        return f"You're cited ({row['your_urls'][0]}). Keep that page current and check who sits next to you."
    if st == "failed":
        return "No answer captured this time; re-run this question later."
    if "none" in row.get("tags", []):
        return ("No page is cited at all: a focused page with a direct answer in the first 100 words has an "
                "open slot.")
    top = row["sources"][0] if row["sources"] else {}
    tags = top.get("tags", [])
    if "ugc" in tags:
        return (f"Write the answer the {top['domain']} thread is reaching for: a direct answer in the first "
                "100 words, then steps, numbers and a clear recommendation.")
    if "stale" in tags:
        return (f"Publish a current version: the cited page dates from {top['year']}. Same question, "
                f"{today.year} facts, a visible updated date.")
    if "offtopic" in tags:
        return ("Write the page that answers exactly this question; the cited page is about something else"
                + (f" (\"{top['title'][:60]}\")." if top.get("title") else "."))
    if "thin" in tags:
        return f"The cited page is short (~{top['words']} words): cover the sub-questions it skips."
    if "few" in row.get("tags", []):
        n = len(row["sources"])
        return f"Only {n} source{'s' if n != 1 else ''} cited: a focused page with a direct answer has little competition."
    return "Strong, current sources: only worth it if you can add first-hand data they don't have."


def merge_question(rows):
    """Question-level verdict across surfaces: defend > best snipe > hard > no_ai_answer > failed."""
    order = {"defend": 0, "snipe": 1, "hard": 2, "no_ai_answer": 3, "failed": 4}
    return sorted(rows, key=lambda r: (order[r["status"]], -r["opportunity"]))[0]


def analyse(results, domain, today, pages=None, questions=()):
    """results: [(call, response)]. Returns per-surface rows and per-question verdicts."""
    surface_rows = []
    for call, resp in results:
        q = call["query"]
        answered = False
        if not resp.get("_error"):
            for name, slot in m.slots(resp):
                surface_rows.append(classify_slot(q, name, slot, domain, today, pages))
                answered = True
        errs = m.slot_errors(resp)
        if resp.get("_error"):
            errs = {call["mode"]: resp["_error"]}
        if not answered:
            for name, err in (errs or {call["mode"]: "no answer"}).items():
                surface_rows.append({"question": q, "surface": name, "label": m.SLOT_LABEL.get(name, name),
                                     "status": "failed", "error": err, "your_urls": [], "sources": [],
                                     "opportunity": 0, "mentioned": False})
    for r in surface_rows:
        r["angle"] = angle(r, today)
    by_q = {}
    for r in surface_rows:
        by_q.setdefault(r["question"], []).append(r)
    verdicts = [dict(merge_question(rs), surfaces=rs) for rs in by_q.values()]
    checked = set(by_q)
    unchecked = [q for q in questions if q not in checked]
    verdicts.sort(key=lambda v: ({"snipe": 0, "defend": 1, "hard": 2, "no_ai_answer": 3, "failed": 4}[v["status"]],
                                 -v["opportunity"]))
    return {"surface_rows": surface_rows, "verdicts": verdicts, "unchecked": unchecked, "today": today}


def _n(count, one, many):
    """'1 cites a Reddit thread' / '3 cite Reddit threads'."""
    return f"{count} {one if count == 1 else many}"


def headline(res):
    v = res["verdicts"]
    answered = [x for x in v if x["status"] != "failed"]
    snipes = [x for x in v if x["status"] == "snipe"]
    if not answered:
        return "No AI answers were captured this run, so nothing was scored. Re-run later."
    parts = [f"{len(snipes)} of {len(answered)} questions cite something you can beat"]
    ugc = [x for x in snipes if x["sources"] and "ugc" in x["sources"][0]["tags"]]
    if ugc:
        reddit = all("reddit.com" in x["sources"][0]["domain"] for x in ugc)
        years = [x["sources"][0]["year"] for x in ugc if x["sources"][0].get("year")]
        text = (_n(len(ugc), "cites a Reddit thread", "cite Reddit threads") if reddit
                else _n(len(ugc), "cites a forum or social thread", "cite forum or social threads"))
        if years:
            text += f" from {years[0]}" if len(set(years)) == 1 else f" (oldest from {min(years)})"
        parts.append(text)
    stale = [x for x in snipes if x not in ugc and any("stale" in s["tags"] for s in x["sources"])]
    if stale:
        cutoff = res["today"].year - 2
        parts.append(_n(len(stale), "cites a page", "cite pages") + f" dated {cutoff} or earlier")
    none = [x for x in snipes if "none" in x.get("tags", [])]
    if none:
        parts.append(_n(len(none), "cites", "cite") + " no page at all")
    defend = [x for x in v if x["status"] == "defend"]
    if defend:
        parts.append(f"you're already cited on {len(defend)}")
    return "; ".join(parts) + "."


# ─── fetching cited pages (free, optional) ───────────────────────────────────

DATE_PATTERNS = (
    r'"dateModified"\s*:\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})',
    r'"datePublished"\s*:\s*"([0-9]{4}-[0-9]{2}-[0-9]{2})',
    r'(?:article:modified_time|og:updated_time|article:published_time)["\'][^>]*content=["\']([0-9]{4}-[0-9]{2}-[0-9]{2})',
    r'<time[^>]+datetime=["\']([0-9]{4}-[0-9]{2}-[0-9]{2})',
)


def page_facts(html):
    """Word count, best date (modified, else published) and a client-render flag from raw HTML."""
    body = re.sub(r"(?is)<(nav|header|footer|aside|form)\b.*?</\1>", " ", html or "")
    words = len(m.strip_html(body).split())
    date = None
    for pat in DATE_PATTERNS:
        found = re.search(pat, html or "", re.I)
        if found:
            date = found.group(1)
            break
    return {"words": words, "date": date, "csr": len(html or "") > 4000 and words < 60}


def fetch_cited(results, domain, cap=60, delay=0.3):
    """Fetch cited non-forum pages once each. Returns {url: facts}. Stops after repeated network failures."""
    urls = []
    for _, resp in results:
        for _, slot in m.slots(resp):
            for c in m.citations(slot):
                u = c["url"]
                if u not in urls and not m.same_site(u, domain) and source_type(u) in ("web", "open-publishing"):
                    urls.append(u)
    facts, net_fail = {}, 0
    for u in urls[:cap]:
        r = m.fetch(u, timeout=10)
        if r["status"] == 200 and r["text"]:
            facts[u] = page_facts(r["text"])
            net_fail = 0
        else:
            facts[u] = {"error": r["error"] or f"HTTP {r['status']}"}
            net_fail = net_fail + 1 if r["status"] == 0 else 0
            if net_fail >= 4:
                break
        time.sleep(delay)
    return facts


# ─── output ──────────────────────────────────────────────────────────────────

def describe(s):
    why = ", ".join(s["reasons"]) if s["reasons"] else "no obvious weakness"
    return f"{s['domain']}: \"{(s['title'] or s['url'])[:90]}\" ({why})"


def write_outputs(res, out, domain, modes, region, today, fetched):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "snipe_list.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "question", "status", "opportunity", "surface", "weakest_source", "weakest_domain",
                    "why_beatable", "cited_domains", "your_cited_urls", "angle"])
        for i, v in enumerate(res["verdicts"], 1):
            top = v["sources"][0] if v["sources"] else {}
            w.writerow([i, v["question"], v["status"], v["opportunity"], v["label"], top.get("url", ""),
                        top.get("domain", ""), "; ".join(top.get("reasons", [])) or ("; ".join(v.get("reasons", []))),
                        " ".join(s["domain"] for s in v["sources"]), " ".join(v["your_urls"]), v["angle"]])
    m.save_json(os.path.join(out, "snipe.json"),
                {"domain": domain, "modes": modes, "region": region, "checked_on": today.isoformat(),
                 "headline": headline(res), "verdicts": res["verdicts"], "unchecked": res["unchecked"],
                 "cited_pages_fetched": fetched})

    v = res["verdicts"]
    by = lambda st: [x for x in v if x["status"] == st]  # noqa: E731
    L = [f"# Citation snipe list: {domain}", "", f"**{headline(res)}**", "",
         f"Checked {today.isoformat()} · " + ", ".join(m.LABEL[x] for x in modes) + f" · region `{region}` · "
         f"{len(v)} question(s)", "",
         f"- Snipe (beatable source cited): {len(by('snipe'))}",
         f"- Defend (you're already cited): {len(by('defend'))}",
         f"- Hard (strong, current sources): {len(by('hard'))}",
         f"- No AI answer shown: {len(by('no_ai_answer'))}",
         f"- No data captured: {len(by('failed'))}"]
    if res["unchecked"]:
        L.append(f"- Not checked (run stopped early): {len(res['unchecked'])}")
    L += ["", "## Snipe list", ""]
    if not by("snipe"):
        L.append("Nothing clearly beatable in this run.")
    for i, x in enumerate(by("snipe"), 1):
        L += [f"### {i}. {x['question']}", "",
              f"- Where: {x['label']} · opportunity {x['opportunity']}/100"]
        if x["sources"]:
            L.append("- Cited now:")
            L += [f"  - {describe(s)}" for s in x["sources"][:5]]
        else:
            L.append("- Cited now: no web page (the answer cites nothing you could replace)")
        L += [f"- Angle: {x['angle']}", ""]
    if by("defend"):
        L += ["## You're already cited (defend)", ""]
        for x in by("defend"):
            L.append(f"- {x['question']} ({x['label']}): {', '.join(x['your_urls'])}")
        L.append("")
    if by("hard"):
        L += ["## Hard to beat right now", ""]
        for x in by("hard"):
            names = ", ".join(s["domain"] for s in x["sources"][:4])
            L.append(f"- {x['question']}: cites {names}")
        L.append("")
    if by("no_ai_answer"):
        L += ["## No AI answer shown", "",
              "Google showed no AI Overview for these. That's a different opportunity: rank in the regular "
              "results, or target a longer version of the question, which is more likely to get an AI answer.", ""]
        L += [f"- {x['question']}" for x in by("no_ai_answer")] + [""]
    if by("failed"):
        L += ["## No data captured", "",
              "The surface returned no answer this time (not counted as weak or strong; failed calls are "
              "refunded). Re-run these later.", ""]
        L += [f"- {x['question']} ({x['label']}: {x.get('error', 'no answer')})" for x in by("failed")] + [""]
    if res["unchecked"]:
        L += ["## Not checked", ""] + [f"- {q}" for q in res["unchecked"]] + [""]
    L += ["## What this measured and what it didn't", "",
          f"- One snapshot per question on {today.isoformat()}, region `{region}`. AI answers change between "
          "runs, locations and users; re-check a question before you invest in it.",
          "- Weakness is scored from the cited URL, title and source type"
          + (", plus each cited page's length and visible date where it could be fetched." if fetched
             else ". Cited pages were not fetched (--no-fetch), so length and page dates weren't checked."),
          "- \"Beatable\" means the cited source looks weak by these rules, not that Google will swap it for "
          "your page. Your page still has to answer the question better.",
          "- See references/weakness-scoring.md for every rule and its false positives."]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path


def read_questions(args):
    qs = list(args.question)
    if args.questions:
        with open(args.questions, encoding="utf-8") as f:
            qs += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    return list(dict.fromkeys(qs))[: args.max_questions]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", help="File with one question per line (harvest_questions.py writes questions.txt)")
    ap.add_argument("-q", "--question", action="append", default=[], help="A question (repeatable)")
    ap.add_argument("--domain", required=True, help="Your domain, e.g. example.com")
    ap.add_argument("--brand", help="Your brand name as people write it (default: from the domain)")
    ap.add_argument("--modes", default="ai_overview", help="ai_overview (default) and/or ai_mode, comma-separated")
    ap.add_argument("--max-questions", type=int, default=15, help="Default 15")
    ap.add_argument("--no-fetch", action="store_true", help="Don't fetch cited pages to measure length and dates")
    ap.add_argument("--out", help="Output folder (default runs/citation-sniper/<domain>-snipe)")
    m.add_api_args(ap)
    args = ap.parse_args()

    modes = [x.strip() for x in args.modes.split(",") if x.strip()]
    bad = [x for x in modes if x not in SURFACE_MODE]
    if bad:
        ap.error(f"unknown mode(s) {', '.join(bad)}; use ai_overview and/or ai_mode")
    qs = read_questions(args)
    if not qs:
        ap.error("no questions: pass --questions FILE or -q \"...\"")
    domain = m.host(args.domain)
    brand = args.brand or domain.split(".")[0]
    out = args.out or os.path.join("runs", SKILL, m.slugify(domain) + "-snipe")
    calls = [m.make_call(q, brand, mode, tag=SKILL) for q in qs for mode in modes]
    per_q = sum(m.COST[x] for x in modes)
    if per_q * len(qs) > args.max_credits:
        m.eprint(f"[{SKILL}] At {per_q} credits per question, {args.max_credits // per_q} question(s) fit in "
                 f"{args.max_credits} credits. Use --max-questions {max(1, args.max_credits // per_q)}.")
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return
    fetched = False
    pages = {}
    if not args.no_fetch and results:
        m.eprint(f"[{SKILL}] Fetching cited pages to check length and dates (free)...")
        pages = fetch_cited(results, domain)
        fetched = bool(pages)
    today = datetime.date.today()
    res = analyse(results, domain, today, pages, questions=qs)
    path = write_outputs(res, out, domain, modes, args.region, today, fetched)
    m.eprint(f"[{SKILL}] {headline(res)}")
    print(path)


if __name__ == "__main__":
    main()
