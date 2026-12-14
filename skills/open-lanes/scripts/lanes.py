#!/usr/bin/env python3
"""
lanes.py - who owns the AI answer for each buyer question, and where is there room? (MentionsAPI)

For every question it asks ChatGPT (live) and checks Google's AI Overview, then measures:
  * the tools ChatGPT names, in order
  * the brands visible in the AI Overview's sources (citation titles and domains)
  * how much the two engines agree (overlap of the brand sets)
  * whether one brand leads on both
  * how much of the answers rest on weak sources (forums, videos, listicles 2+ years old)
  * whether Google shows an AI answer at all
and turns that into a lane score from 0 to 100 (higher = more room for a new product).
The scoring is in references/lane-scoring.md.

Writes lanes.md (for humans), lanes.json (for agents) and lanes.csv into --out.

Requires a MentionsAPI key (new accounts get 300 free credits, no card):
  https://mentionsapi.com/signup?utm_source=github&utm_medium=skill&utm_campaign=open-lanes
  export MENTIONSAPI_KEY=lvk_live_...

Usage:
  python3 lanes.py --questions runs/open-lanes/invoicing-for-freelancers/questions.txt --dry-run
  python3 lanes.py --questions questions.txt --competitor FreshBooks
  python3 lanes.py -q "best invoicing software for freelancers" -q "how do I chase late payments"

Default: 5 questions x (ChatGPT 35 + Google AI Overview 15) = 250 credits.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "open-lanes"
MODES = ("chatgpt_live", "ai_overview")

# ─── source classification ────────────────────────────────────────────────────

UGC_HOSTS = ("reddit.com", "quora.com", "youtube.com", "youtu.be", "facebook.com", "x.com", "twitter.com",
             "tiktok.com", "instagram.com", "pinterest.com", "medium.com", "substack.com", "dev.to",
             "stackoverflow.com", "stackexchange.com", "news.ycombinator.com", "indiehackers.com",
             "linkedin.com", "discord.com", "producthunt.com/discussions", "github.com/orgs")
DIRECTORY_HOSTS = ("g2.com", "capterra.com", "getapp.com", "softwareadvice.com", "trustradius.com",
                   "trustpilot.com", "producthunt.com", "alternativeto.net", "saasworthy.com",
                   "sourceforge.net", "crozdesk.com", "slashdot.org", "softwaresuggest.com")
UGC_PATH = re.compile(r"(^|[./-])(forum|forums|community|discuss|discussion|threads?|boards?|answers)([./-]|$)")
LISTICLE = re.compile(r"(\bbest\b|\btop\s*\d+|\b\d+\s+(best|top)\b|\bvs\.?\b|\balternatives?\b|\bcompared\b|"
                      r"\bcomparison\b|\breviews?\b|\branked\b)", re.I)
VENDORISH_PATH = re.compile(r"^/?($|pricing|features?|product|products|solutions?|docs?|developers?|"
                            r"integrations?|plans|signup|download|apps?)(/|$)", re.I)
LOCALE = re.compile(r"^/[a-z]{2}(?:[-_][a-z]{2})?(?=/|$)", re.I)
YEAR = re.compile(r"(?<!\d)(20[12]\d)(?!\d)")


def source_kind(url, title="", now_year=None):
    """One of: ugc, directory, listicle_old, listicle, vendor, other. Heuristic; see lane-scoring.md."""
    now_year = now_year or datetime.date.today().year
    h = m.host(url)
    path = re.sub(r"^https?://[^/]+", "", url or "", flags=re.I).split("?")[0].split("#")[0]
    hp = h + path.lower()
    if any(hp == u or hp.startswith(u + "/") or h.endswith("." + u) or h == u for u in UGC_HOSTS) \
            or UGC_PATH.search(h) or UGC_PATH.search(path.lower()):
        return "ugc"
    if any(h == d or h.endswith("." + d) for d in DIRECTORY_HOSTS):
        return "directory"
    text = f"{title} {path.replace('-', ' ').replace('/', ' ')}"
    if LISTICLE.search(text):
        years = [int(y) for y in YEAR.findall(f"{title} {path}")]
        if years and max(years) <= now_year - 2:
            return "listicle_old"
        return "listicle"
    if VENDORISH_PATH.match(LOCALE.sub("", path or "/")):
        return "vendor"
    return "other"


WEAK_KINDS = ("ugc", "listicle_old")


def oldest_listicle_year(sources, now_year):
    years = []
    for s in sources:
        if s["kind"] == "listicle_old":
            years += [int(y) for y in YEAR.findall(f"{s['title']} {s['url']}") if int(y) <= now_year - 2]
    return min(years) if years else None


# ─── brand names ──────────────────────────────────────────────────────────────

GENERIC_TOKENS = {"app", "apps", "software", "inc", "llc", "ltd", "hq", "io", "com", "crm", "platform",
                  "suite", "online", "cloud", "the"}
DOMAIN_AFFIXES = re.compile(r"^(get|try|use|join|go)(?=[a-z0-9]{4})|(?<=[a-z0-9]{4})(app|hq|io)$")


def brand_key(name):
    """Comparable key: 'HubSpot CRM' -> 'hubspot', 'Amazon SES' -> 'amazonses'."""
    toks = re.findall(r"[a-z0-9]+", (name or "").lower())
    while len(toks) > 1 and toks[-1] in GENERIC_TOKENS:
        toks.pop()
    while len(toks) > 1 and toks[0] == "the":
        toks.pop(0)
    return "".join(toks)


def domain_key(url_or_host):
    """'postmarkapp.com' -> 'postmark', 'getharvest.com' -> 'harvest'."""
    h = m.host(url_or_host)
    if not h:
        return ""
    labels = h.split(".")
    base = labels[-2] if len(labels) >= 2 else labels[0]
    if len(labels) >= 3 and labels[-2] in ("co", "com") and len(labels[-1]) == 2:
        base = labels[-3]  # example.co.uk
    return DOMAIN_AFFIXES.sub("", re.sub(r"[^a-z0-9]", "", base))


def keys_match(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and long_.startswith(short)


def find_brand(candidates, key):
    for name in candidates:
        if keys_match(brand_key(name), key):
            return name
    return None


# ─── per-surface reading ──────────────────────────────────────────────────────

def surface(resp, slot_name):
    """(status, slot_or_error). status: ok | no_answer | failed."""
    if not isinstance(resp, dict) or resp.get("_error"):
        return "failed", (resp or {}).get("_error", "request failed")
    errs = m.slot_errors(resp)
    for name, slot in m.slots(resp):
        if name == slot_name:
            if slot.get("surface_present") is False:
                return "no_answer", slot
            return "ok", slot
    if slot_name in errs:
        return "failed", errs[slot_name] or "no answer captured"
    if errs:
        return "failed", next(iter(errs.values())) or "no answer captured"
    return "failed", "no answer captured"


def sources(slot, now_year):
    return [{"url": c["url"], "title": c.get("title") or "", "host": m.host(c["url"]),
             "kind": source_kind(c["url"], c.get("title") or "", now_year)} for c in m.citations(slot)]


def chatgpt_tools(slot):
    """Named tools in answer order, deduped by key, with any domain the entity carries."""
    seen, out = set(), []
    for e in slot.get("brand_entities") or []:
        if not isinstance(e, dict) or not e.get("name"):
            continue
        k = brand_key(e["name"])
        if k and k not in seen:
            seen.add(k)
            out.append({"name": e["name"].strip(), "domain": e.get("domain") or ""})
    return out


def aio_brands(slot, candidates, now_year):
    """Brands visible in the AI Overview: known names found in citation titles or the ~250-char
    context, plus vendor sites cited directly. In order of first appearance."""
    found, seen = [], set()

    def add(name):
        k = brand_key(name)
        if k and k not in seen:
            seen.add(k)
            found.append(name)

    def names_in(text):
        hits = []
        for name in candidates:
            mt = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text or "", re.I)
            if mt:
                hits.append((mt.start(), name))
        return [n for _, n in sorted(hits)]

    for c in slot.get("citations") or []:
        if not isinstance(c, dict):
            continue
        title = re.sub(r"\s*Go to product viewer dialog for this item\.?", "", c.get("title") or "")
        for name in names_in(title):
            add(name)
        url = c.get("url") or ""
        h = m.host(url)
        if not url or (h.endswith("google.com") and "/search" in url):
            continue  # product cards: only their titles count
        dk = domain_key(h)
        known = find_brand(candidates, dk)
        if known:
            add(known)
        elif dk and source_kind(url, c.get("title") or "", now_year) == "vendor":
            add(dk.capitalize())  # an unknown vendor's own site: use its domain as the name
    ctx = slot.get("context") or ""
    for name in names_in(ctx):
        add(name)
    return found


# ─── scoring ──────────────────────────────────────────────────────────────────

POINTS = {"disagree": 35, "no_winner": 25, "weak": 25, "thin": 15}


def jaccard(a, b):
    ka = {brand_key(x) for x in a if brand_key(x)}
    kb = {brand_key(x) for x in b if brand_key(x)}
    if not ka and not kb:
        return None
    # Fuzzy union: count a key in both sets when keys_match pairs it ("amazon" ~ "amazonses").
    inter = sum(1 for x in ka if any(keys_match(x, y) for y in kb))
    union = len(ka) + len(kb) - inter
    return inter / union if union else None


def score_question(q):
    """Fill q['components'], q['score'], q['verdict'], q['owner'], q['reasons'] from measured fields."""
    comps, reasons = {}, []
    gpt, aio = q["chatgpt"], q["ai_overview"]
    gpt_ok, aio_ok, aio_none = gpt["status"] == "ok", aio["status"] == "ok", aio["status"] == "no_answer"
    gpt_names = [t["name"] for t in gpt.get("tools", [])]
    aio_names = aio.get("brands", [])
    owner = None

    # 1. Engines disagree
    if aio_none:
        comps["disagree"] = POINTS["disagree"]
        reasons.append(("no_aio", "Google shows no AI answer for this question"))
    elif gpt_ok and aio_ok and gpt_names and aio_names:
        j = jaccard(gpt_names, aio_names) or 0.0
        q["overlap"] = round(j, 2)
        comps["disagree"] = round(POINTS["disagree"] * (1 - j))
        if j < 0.34:
            reasons.append(("disagree", f"ChatGPT and Google name different tools (overlap {round(j * 100)}%)"))
        else:
            reasons.append(("agree", f"ChatGPT and Google largely agree (overlap {round(j * 100)}%)"))

    # 2. No clear winner
    gpt_lead = gpt_names[0] if gpt_names else None
    if gpt_ok and gpt_lead and aio_none:
        comps["no_winner"] = POINTS["no_winner"]
        reasons.append(("no_winner", f"ChatGPT leads with {gpt_lead}, but nobody owns Google's answer"))
    elif gpt_ok and aio_ok and gpt_lead and aio_names:
        aio_keys = [brand_key(x) for x in aio_names]
        lead_key = brand_key(gpt_lead)
        if keys_match(lead_key, aio_keys[0]):
            comps["no_winner"] = 0
            owner = gpt_lead
            reasons.append(("owned", f"{gpt_lead} leads on both engines"))
        elif any(keys_match(lead_key, k) for k in aio_keys):
            comps["no_winner"] = round(POINTS["no_winner"] / 2)
            reasons.append(("partial_winner", f"ChatGPT's first pick {gpt_lead} also shows in Google's sources, "
                                              f"but {aio_names[0]} comes first there"))
        else:
            comps["no_winner"] = POINTS["no_winner"]
            reasons.append(("no_winner", f"Different leaders: ChatGPT {gpt_lead}, Google {aio_names[0]}"))

    # 3. Weak sources
    srcs = q["sources"]
    if len(srcs) >= 3:
        weak = [s for s in srcs if s["kind"] in WEAK_KINDS]
        share = len(weak) / len(srcs)
        q["weak_share"] = round(share, 2)
        comps["weak"] = round(POINTS["weak"] * share)
        if share >= 0.3:
            kinds = Counter(s["kind"] for s in weak)
            bits = []
            if kinds.get("listicle_old"):
                y = q.get("oldest_year")
                bits.append(f"listicles from {y}" if y else "old listicles")
            if kinds.get("ugc"):
                bits.append("forum, video or social posts")
            reasons.append(("weak", f"{len(weak)} of {len(srcs)} sources are weak ({' and '.join(bits)})"))

    # 4. Thin answer
    if gpt_ok:
        n = len(gpt_names)
        if n == 0:
            comps["thin"] = POINTS["thin"]
            reasons.append(("thin", "ChatGPT names no specific tool"))
        elif n <= 2:
            comps["thin"] = round(POINTS["thin"] / 2)
            reasons.append(("thin", f"ChatGPT names only {n} tool{'s' if n > 1 else ''}"))
        else:
            comps["thin"] = 0

    possible = sum(POINTS[k] for k in comps)
    earned = sum(comps.values())
    q["components"] = comps
    q["measured_points"] = possible
    q["owner"] = owner
    q["reasons"] = [{"code": c, "text": t} for c, t in reasons]
    if possible < 25:
        q["score"], q["verdict"], q["coverage"] = None, "no data", "none"
        return q
    q["score"] = round(100 * earned / possible)
    q["coverage"] = "full" if possible == 100 else ("partial" if possible >= 50 else "thin")
    if possible < 50:
        # One engine's worth of signals isn't enough to call a lane open or owned.
        q["verdict"] = "unclear"
        q["reasons"].append({"code": "partial", "text": f"Only {possible} of 100 points could be measured, "
                                                       "so this score is indicative only"})
    elif q["score"] >= 60:
        q["verdict"] = "open lane"
    elif q["score"] >= 35:
        q["verdict"] = "contested"
    else:
        q["verdict"] = "owned" if owner else "crowded"
    return q


# ─── analysis ─────────────────────────────────────────────────────────────────

def analyse(results, competitors=(), now_year=None, questions=()):
    """results: [(call, response)] from m.run_plan. Returns per-question rows (scored).
    `questions` lists every planned question, so ones a stopped run never reached still get a row."""
    now_year = now_year or datetime.date.today().year
    by_q = {q: {} for q in questions}
    order = list(questions)
    for call, resp in results:
        q = call["query"]
        if q not in by_q:
            order.append(q)
            by_q[q] = {}
        by_q[q][call["mode"]] = resp

    # Candidate names for matching Google's sources: everything ChatGPT named anywhere + competitors.
    candidates = list(competitors)
    for q in order:
        st, slot = surface(by_q[q].get("chatgpt_live") or {"_error": "not run"}, "chatgpt")
        if st == "ok":
            candidates += [t["name"] for t in chatgpt_tools(slot)]
    candidates = list(dict.fromkeys(c for c in candidates if c and len(brand_key(c)) >= 2))

    rows = []
    for q in order:
        row = {"question": q, "sources": []}
        st, slot = surface(by_q[q].get("chatgpt_live") or {"_error": "not run"}, "chatgpt")
        g = {"status": st}
        if st == "ok":
            g["tools"] = chatgpt_tools(slot)
            g["citations"] = len(m.citations(slot))
            g["not_cited"] = [r.get("domain") or m.host(r["url"]) for r in m.retrieved(slot) if r.get("cited") is False]
            row["sources"] += sources(slot, now_year)
            g["competitor_named"] = {c: any(m.mentions(t["name"], c) or keys_match(brand_key(t["name"]), brand_key(c))
                                            for t in g["tools"]) for c in competitors}
        else:
            g["error"] = slot if isinstance(slot, str) else ""
        row["chatgpt"] = g

        st, slot = surface(by_q[q].get("ai_overview") or {"_error": "not run"}, "ai_overview")
        a = {"status": st}
        if st == "ok":
            a["brands"] = aio_brands(slot, candidates, now_year)
            a["citations"] = len(m.citations(slot))
            row["sources"] += sources(slot, now_year)
        elif st == "failed":
            a["error"] = slot if isinstance(slot, str) else ""
        row["ai_overview"] = a
        row["oldest_year"] = oldest_listicle_year(row["sources"], now_year)
        rows.append(score_question(row))
    return rows


def leaders(rows):
    """How often each brand is ChatGPT's first pick, and in how many questions it's named at all."""
    first, named = Counter(), Counter()
    for r in rows:
        tools = r["chatgpt"].get("tools") or []
        if tools:
            first[tools[0]["name"]] += 1
        for t in tools:
            named[t["name"]] += 1
        for b in r["ai_overview"].get("brands") or []:
            if b not in [t["name"] for t in tools]:
                named[b] += 1
    return first, named


REASON_PHRASE = {
    "disagree": "ChatGPT and Google name different tools",
    "no_aio": "Google shows no AI answer",
    "no_winner": "no tool leads on both engines",
    "thin": "ChatGPT names few tools",
}


def headline(rows):
    scored = [r for r in rows if r["score"] is not None]
    n = len(rows)
    if not scored:
        return f"No answers could be captured for {n} question(s), so no lane could be scored."
    open_ = [r for r in scored if r["verdict"] == "open lane"]
    parts = [f"{len(open_)} of {n} questions {'is an open lane' if len(open_) == 1 else 'are open lanes'}"]
    codes = Counter(c["code"] for r in open_ for c in r["reasons"])
    priority = ["disagree", "no_aio", "weak", "thin", "no_winner"]
    phrases = []
    for code in sorted((c for c in codes if c in priority), key=priority.index):
        if code == "weak":
            years = [r["oldest_year"] for r in open_ if r.get("oldest_year")]
            phrases.append(f"they cite {min(years)} listicles" if years else "they rest on weak sources")
        elif code in REASON_PHRASE:
            phrases.append(REASON_PHRASE[code])
        if len(phrases) == 2:
            break
    text = parts[0] + (": " + ", and ".join(phrases) if phrases else "") + "."
    owned = [r for r in scored if r["owner"]]
    if owned:
        r = owned[0]
        text += f" '{r['question']}' is owned by {r['owner']} on both engines."
        if len(owned) > 1:
            text += f" {len(owned) - 1} more question(s) have one leader on both engines."
    no_aio = sum(1 for r in rows if r["ai_overview"]["status"] == "no_answer")
    if no_aio:
        text += f" Google showed no AI answer for {no_aio} of them."
    return text


# ─── output ───────────────────────────────────────────────────────────────────

def _fmt_tools(r, k=5):
    g = r["chatgpt"]
    if g["status"] != "ok":
        return "no answer captured"
    names = [t["name"] for t in g.get("tools") or []]
    return ", ".join(names[:k]) + (f" +{len(names) - k}" if len(names) > k else "") if names else "(none named)"


def _fmt_aio(r, k=5):
    a = r["ai_overview"]
    if a["status"] == "no_answer":
        return "no AI answer shown"
    if a["status"] != "ok":
        return "no answer captured"
    b = a.get("brands") or []
    return ", ".join(b[:k]) + (f" +{len(b) - k}" if len(b) > k else "") if b else "(no brands in sources)"


def _pct(x):
    return "-" if x is None else f"{round(x * 100)}%"


def render_md(rows, meta):
    first, named = leaders(rows)
    L = [f"# Open lanes: {meta.get('niche') or 'your questions'}", "",
         f"**{headline(rows)}**", "",
         f"{len(rows)} question(s) · ChatGPT (live) and Google AI Overview · region `{meta['region']}` · "
         f"{meta['date']}. AI answers change from run to run; this is one sample.", "",
         "| Question | Lane score | Verdict | ChatGPT names | Google's sources show | Overlap | Weak sources |",
         "|---|---|---|---|---|---|---|"]
    for r in rows:
        sc = "-" if r["score"] is None else str(r["score"]) + ("" if r["coverage"] == "full" else "*")
        L.append(f"| {r['question']} | {sc} | {r['verdict']} | {_fmt_tools(r)} | {_fmt_aio(r)} | "
                 f"{_pct(r.get('overlap'))} | {_pct(r.get('weak_share'))} |")
    if any(r["score"] is not None and r["coverage"] != "full" for r in rows):
        L += ["", "\\* Scored on partial data: a surface failed or a signal couldn't be measured. "
              "The score is scaled to what was measured."]
    L += ["", "## Question by question", ""]
    for r in rows:
        L.append(f"### {r['question']}")
        L.append("")
        L.append(f"Lane score: **{'-' if r['score'] is None else r['score']}** ({r['verdict']}, "
                 f"{r['measured_points']}/100 points measurable).")
        L.append("")
        for reason in r["reasons"]:
            L.append(f"- {reason['text']}")
        g, a = r["chatgpt"], r["ai_overview"]
        if g["status"] == "ok":
            L.append(f"- ChatGPT named, in order: {_fmt_tools(r, 10)}")
            if g.get("not_cited"):
                L.append(f"- ChatGPT read but didn't cite: {', '.join(list(dict.fromkeys(g['not_cited']))[:6])}")
            for c, hit in (g.get("competitor_named") or {}).items():
                L.append(f"- {c} {'is' if hit else 'is not'} named by ChatGPT")
        else:
            L.append(f"- ChatGPT: no answer captured ({g.get('error') or 'failed'}; failed calls are refunded)")
        if a["status"] == "failed":
            L.append(f"- Google AI Overview: no answer captured ({a.get('error') or 'failed'}; refunded)")
        elif a["status"] == "ok":
            L.append(f"- Google AI Overview sources show: {_fmt_aio(r, 10)}")
        weak = [s for s in r["sources"] if s["kind"] in WEAK_KINDS]
        if weak:
            L.append("- Weak sources: " + "; ".join(f"[{s['host']}]({s['url']})" for s in weak[:5]))
        L.append("")
    if first or named:
        L += ["## Who shows up across questions", "",
              "| Brand | ChatGPT's first pick | Named or cited in |", "|---|---|---|"]
        for name, c in named.most_common(12):
            L.append(f"| {name} | {first.get(name, 0)} | {c} of {len(rows)} |")
        L.append("")
    L += ["## How to use this", "",
          "- **Open lanes** (60+): engines disagree, lean on weak sources, or Google has no AI answer. "
          "A focused product with a clear page answering that exact question has a real chance to be named.",
          "- **Contested** (35-59): someone leads, but not everywhere. Look at what the leader's cited pages "
          "cover and where they're thin.",
          "- **Owned / crowded** (under 35): one brand leads on both engines with solid sources. "
          "Compete here only with a sharp difference, or narrow the question.",
          "- Re-run in a week or two before deciding. A lane that stays open across runs is a stronger signal "
          "than a single sample.", "",
          "## What this doesn't measure", "",
          "- Search volume or demand. An open lane can be open because few people ask. Check demand separately.",
          "- Google's full answer text. The AI Overview signal comes from its cited sources (titles and "
          "domains), so brands named only in its text and not in its sources are missed.",
          "- Other engines (Gemini, Perplexity, Claude, Copilot) and other regions.",
          "- Source classification is a heuristic (URL and title patterns). See `references/lane-scoring.md`."]
    return "\n".join(L) + "\n" + m.footer(SKILL)


def write_outputs(rows, meta, out):
    os.makedirs(out, exist_ok=True)
    m.save_json(os.path.join(out, "lanes.json"), {"meta": meta, "headline": headline(rows), "questions": rows})
    with open(os.path.join(out, "lanes.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question", "lane_score", "verdict", "coverage", "owner", "chatgpt_status", "chatgpt_tools",
                    "ai_overview_status", "ai_overview_brands", "overlap", "weak_share", "reasons"])
        for r in rows:
            w.writerow([r["question"], "" if r["score"] is None else r["score"], r["verdict"], r["coverage"],
                        r["owner"] or "", r["chatgpt"]["status"],
                        "; ".join(t["name"] for t in r["chatgpt"].get("tools") or []),
                        r["ai_overview"]["status"], "; ".join(r["ai_overview"].get("brands") or []),
                        "" if r.get("overlap") is None else r["overlap"],
                        "" if r.get("weak_share") is None else r["weak_share"],
                        " | ".join(x["text"] for x in r["reasons"])])
    path = os.path.join(out, "lanes.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_md(rows, meta))
    return path


def load_map(questions_path):
    """question_map.json written by map_problems.py next to questions.txt, if present."""
    if not questions_path:
        return {}
    p = os.path.join(os.path.dirname(os.path.abspath(questions_path)), "question_map.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", help="File with one question per line (map_problems.py writes questions.txt)")
    ap.add_argument("-q", "--question", action="append", default=[], help="A question (repeatable)")
    ap.add_argument("--competitor", action="append", default=[],
                    help="An incumbent to watch (repeatable). Default: competitors from question_map.json")
    ap.add_argument("--max-questions", type=int, default=5, help="Questions to check (default 5)")
    ap.add_argument("--out", help="Output folder (default: the questions file's folder, else runs/open-lanes/lanes)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    qs = list(args.question)
    if args.questions:
        with open(args.questions, encoding="utf-8") as f:
            qs += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    qs = list(dict.fromkeys(qs))[: args.max_questions]
    if not qs:
        sys.exit("No questions. Run map_problems.py first and pass --questions questions.txt, or use -q.")
    qmap = load_map(args.questions)
    competitors = [c.strip() for c in (args.competitor or qmap.get("competitors") or []) if c.strip()]
    out = args.out or (os.path.dirname(os.path.abspath(args.questions)) if args.questions
                       else os.path.join("runs", SKILL, "lanes"))
    # The brand field drives mentioned/rank only. Track the first competitor if there is one;
    # otherwise the client's placeholder, which won't match anything by accident.
    brand = competitors[0] if competitors else None
    calls = [m.make_call(q, brand, mode, tag=SKILL) for q in qs for mode in MODES]
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return
    rows = analyse(results, competitors, questions=qs)
    meta = {"niche": qmap.get("niche"), "region": args.region, "date": datetime.date.today().isoformat(),
            "surfaces": ["chatgpt", "ai_overview"], "competitors": competitors,
            "calls_planned": len(calls), "calls_run": len(results)}
    if len(results) < len(calls):
        meta["note"] = f"Only {len(results)} of {len(calls)} calls ran (the run stopped early)."
    path = write_outputs(rows, meta, out)
    print(headline(rows), file=sys.stderr)
    print(path)


if __name__ == "__main__":
    main()
