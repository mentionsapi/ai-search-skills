#!/usr/bin/env python3
"""
ask_engines.py - what do ChatGPT, Claude, Gemini, Perplexity and Google's AI Overview say about you?

Runs only for yourself or someone who asked you to (--i-am-this-person or --have-consent; it refuses
without one). Reads facts.json from build_profile.py, asks the engines "Who is <name>, <known-for>?"
through MentionsAPI, and compares every answer with your facts:
  * facts confirmed and facts missing
  * possible errors (other companies, titles or places attached to your name), flagged "check this"
  * signs it's describing a namesake (different field, different city, "several people share this name")
  * the pages each engine cited, and whether any are yours

Writes what_ai_says.md (a card per engine), what_ai_says.json and what_ai_says.csv to the facts folder,
with a fix list limited to pages you control. Nothing leaves your machine except the questions sent to
MentionsAPI.

Cost: one /v1/ask call to all four model APIs with web search (250) + Google AI Overview (15) = 265 credits.

Usage:
  python3 ask_engines.py --facts runs/what-ai-says-about-me/jane-doe/facts.json --i-am-this-person --dry-run
  python3 ask_engines.py --facts runs/what-ai-says-about-me/jane-doe/facts.json --i-am-this-person
  python3 ask_engines.py --facts facts.json --have-consent -q "Who is Jane Doe, the Acme CEO?"
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from collections import Counter, OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402
import build_profile as bp  # noqa: E402

SKILL = "what-ai-says-about-me"
MATCH_KEYS_SKIP = {"website", "github", "linkedin", "x", "aka", "known_for"}
ENGINE_ORDER = ["chatgpt", "claude", "gemini", "perplexity", "ai_overview"]

FIELD_WORDS = set("""actor actress singer rapper musician guitarist drummer composer footballer soccer cricketer
basketball baseball athlete olympian boxer wrestler golfer tennis politician senator congressman congresswoman
mp minister mayor governor diplomat physician doctor surgeon dentist nurse psychiatrist lawyer attorney barrister
judge professor scientist physicist chemist biologist mathematician historian novelist poet playwright painter
sculptor artist chef comedian youtuber influencer model pastor priest bishop imam rabbi officer soldier general
admiral astronaut architect economist banker filmmaker director producer screenwriter dancer""".split())
AMBIGUOUS = re.compile(
    r"\b(?:several|multiple|many|a few|various|two|three|a number of|more than one)\s+(?:notable\s+|different\s+)?"
    r"(?:people|individuals|persons|professionals|figures|men|women)\b|\b(?:may|could|might|can)\s+refer\s+to\b|"
    r"not to be confused|\bcommon name\b|which .{0,30}(?:you mean|are you referring)", re.I)
UNKNOWN = re.compile(
    r"(?:couldn'?t|could not|can'?t|cannot|unable to|did not|didn'?t|was not able to|wasn'?t able to)\s+"
    r"(?:find|locate|identify)\s+(?:any\s+|much\s+|specific\s+|reliable\s+|verifiable\s+|public\s+)*"
    r"(?:information|details|records|results|mention)|\bnot\s+(?:a\s+)?(?:widely|well)[- ]known|"
    r"\bno\s+(?:widely|well)[- ]known|no\s+(?:notable|prominent|public)\s+(?:figure|person|information)|"
    r"i don'?t have (?:specific |any |reliable )?(?:information|details)|not enough (?:public )?information|"
    r"limited (?:public(?:ly available)? )?information|isn'?t (?:a )?(?:widely|well)[- ]known", re.I)


# ─── matching ─────────────────────────────────────────────────────────────────

def norm_text(text):
    t = (text or "").lower().replace("’", "'")
    t = re.sub(r"[*_`#>|\[\]()]", " ", t)
    t = re.sub(r"\bco[- ]?founder", "cofounder", t)
    t = t.replace("-", " ")
    return " " + re.sub(r"\s+", " ", t) + " "


def value_variants(key, value):
    v = bp.norm_value(key, value)
    parts = [v]
    if key == "role":
        parts += re.split(r"\s*(?:&|/|,|\band\b|\+)\s*", v)
        parts = [re.split(r"\s+(?:at|of|@)\s+", p)[0] for p in parts]
    elif key == "location":
        parts += [p for p in re.split(r"\s*,\s*", v)]
    elif key in ("company", "education"):
        parts.append(re.sub(r"^the\s+", "", v, flags=re.I))
    out = []
    for p in parts:
        p = norm_text(p).strip()
        if len(p) >= 2 and p not in out:
            out.append(p)
    return out


def match_fact(key, value, text):
    """'confirmed' (the value appears), 'partial' (part of it, e.g. the city but not the country), 'missing'."""
    t = norm_text(text)
    variants = value_variants(key, value)
    if not variants:
        return "missing"
    full = variants[0]
    if f" {full} " in t or re.search(r"(?<![a-z0-9])" + re.escape(full) + r"(?![a-z0-9])", t):
        return "confirmed"
    toks = [w for w in full.split() if len(w) >= 3 and w not in bp_stop()]
    if len(toks) >= 2 and all(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t) for w in toks):
        return "confirmed"
    for v in variants[1:]:
        if re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", t):
            return "partial" if key == "location" else "confirmed"
    return "missing"


def bp_stop():
    return {"the", "and", "for", "with", "inc", "ltd", "llc", "company", "group"}


def matchable_facts(profile):
    """Facts each answer is scored against. When the user stated facts themself, only those count, so a
    past job picked up from a page doesn't show as 'missing' everywhere (it still counts as known)."""
    facts = [f for f in profile.get("facts", []) if f["key"] not in MATCH_KEYS_SKIP and len(f["value"]) >= 2]
    stated = [f for f in facts if "you" in f.get("sources", [])]
    return stated or facts


def known_strings(profile):
    """Everything the user says about themself, normalised, for 'is this new information?' checks."""
    vals = [f["value"] for f in profile.get("facts", [])] + profile.get("known_for", []) + \
        profile.get("name_variants", []) + [profile.get("name", "")]
    vals += [p.get("bio", "") for p in profile.get("pages", [])]
    return norm_text(" ".join(vals))


def _in_known(value, known):
    v = norm_text(bp.norm_value("company", value)).strip()
    if not v:
        return True
    if f" {v} " in known:
        return True
    toks = [w for w in v.split() if len(w) >= 3]
    return bool(toks) and all(f" {w} " in known for w in toks)


def possible_errors(text, profile):
    """Companies, places and fields the answer attaches to the name that the user's facts don't mention."""
    known = known_strings(profile)
    errs = []
    for role, company in bp.ROLE_AT.findall(text or ""):
        company = re.sub(r"^the\s+", "", company.strip(), flags=re.I)
        company = re.split(r"\s+(?:and|since|from|in|where|who|which)\s+", company)[0].strip(" .,'’")
        company = bp.norm_value("company", company)
        if not company or company in bp.STOP_CAPS or _in_known(company, known):
            continue
        if any(m.mentions(company, w) for w in ("ChatGPT", "OpenAI", "Google", "Perplexity", "Claude", "Gemini",
                                                 "LinkedIn", "GitHub", "Wikipedia", "Crunchbase")):
            continue
        errs.append({"type": "company", "value": f"{role} at {company}", "detail": company})
    for loc in bp.LOCATION_RX.findall(text or ""):
        loc = bp.clean_location(loc)
        if loc.split()[0] in bp.STOP_CAPS or _in_known(loc, known):
            continue
        if any(_in_known(part, known) for part in re.split(r",\s*", loc)):
            continue
        errs.append({"type": "location", "value": loc, "detail": loc})
    fields = sorted({w for w in re.findall(r"[a-z]+", (text or "").lower()) if w in FIELD_WORDS
                     and f" {w} " not in known})
    for w in fields:
        errs.append({"type": "field", "value": w, "detail": w})
    seen, out = set(), []
    for e in errs:
        k = (e["type"], e["value"].lower())
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out[:12]


def quote(text, n_sent=2, limit=300):
    t = re.sub(r"\(\[[^\]]*\]\([^)]*\)\)|\[\d+\]", "", text or "")
    t = re.sub(r"[*_`#>|]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    sents = re.split(r"(?<=[.!?])\s+", t)
    q = " ".join(sents[:n_sent])
    return (q[:limit].rsplit(" ", 1)[0] + "…") if len(q) > limit else q


def is_own(url, links):
    """True if the cited URL is one of the user's own pages (same site, or the same profile on a platform)."""
    for link in links:
        lh = m.host(link)
        if any(lh == p or lh.endswith("." + p) for p in bp.PLATFORMS):
            seg = lambda u: [x for x in re.sub(r"^https?://[^/]+", "", u).split("/") if x][:2]
            if m.host(url) == lh and seg(link) and seg(url)[:len(seg(link))] == seg(link):
                return True
        elif m.same_site(url, link):
            return True
    return False


def analyse_engine(name, slot, profile, excerpt_only=False, question=""):
    text = m.answer_text(slot)
    facts = matchable_facts(profile)
    statuses = []
    for f in facts:
        st = {"key": f["key"], "value": f["value"], "status": match_fact(f["key"], f["value"], text)}
        # A fact the question itself contained ("founder of Acme") may just be repeated back.
        st["in_question"] = bool(question) and match_fact(f["key"], f["value"], question) == "confirmed"
        statuses.append(st)
    confirmed = [s for s in statuses if s["status"] in ("confirmed", "partial")]
    learned = [s for s in confirmed if not s["in_question"]]
    missing = [s for s in statuses if s["status"] == "missing"]
    names = profile.get("name_variants") or [profile.get("name", "")]
    surname = bp.name_tokens(profile.get("name", ""))[-1:] or [""]
    named = any(m.mentions(text, n) for n in names if n) or (surname[0] and m.mentions(text, surname[0]))
    errors = possible_errors(text, profile)
    ambiguous = bool(AMBIGUOUS.search(text))
    unknown = bool(UNKNOWN.search(text))
    field_mismatch = [e["value"] for e in errors if e["type"] == "field"]
    loc_mismatch = [e["value"] for e in errors if e["type"] == "location"]
    loc_facts = [s for s in statuses if s["key"] == "location"]
    namesake = []
    if ambiguous:
        namesake.append("the answer says several people share this name or asks which one is meant")
    if field_mismatch and not confirmed:
        namesake.append("describes a different field: " + ", ".join(field_mismatch[:3]))
    if loc_mismatch and loc_facts and not any(s["status"] != "missing" for s in loc_facts):
        namesake.append("places the person somewhere else: " + ", ".join(loc_mismatch[:3]))
    checkable = [s for s in statuses if not s["in_question"]]
    if checkable and not learned and named and len(text.split()) > 60 and not unknown:
        namesake.append("describes someone by your name but none of your facts appear")
    verdict = verdict_for(text, facts, confirmed, learned, errors, namesake, unknown, ambiguous, excerpt_only,
                          named, only_asked=bool(confirmed) and not checkable)
    links = profile.get("links", [])
    cites = [c["url"] for c in m.citations(slot)]
    return {
        "engine": m.SLOT_LABEL.get(name, name), "slot": name, "verdict": verdict,
        "quote": quote(text) if text else "", "named": named, "facts": statuses,
        "confirmed": len(confirmed), "missing": len(missing), "total_facts": len(facts),
        "possible_errors": errors, "namesake_signs": namesake, "unknown": unknown,
        "citations": cites, "own_pages_cited": [u for u in cites if is_own(u, links)],
        "excerpt_only": excerpt_only, "model": slot.get("model"), "answer_chars": len(text),
    }


def verdict_for(text, facts, confirmed, learned, errors, namesake, unknown, ambiguous, excerpt_only, named,
                only_asked=False):
    if not text.strip():
        return "Didn't name you" if excerpt_only else "No answer text"
    if unknown and not learned:
        return "Doesn't know you"
    if ambiguous:
        return "Unsure which person you are" + (" (names your details among others)" if confirmed else "")
    if namesake and not confirmed:
        return "May be describing someone else"
    if not facts:
        return "Answered (no facts to compare; add --fact)"
    if only_asked:
        # Every fact we could check was already in the question, so agreeing proves little.
        return "Repeats what you asked (add --fact to check more)"
    share = len(confirmed) / len(facts)
    flagged = [e for e in errors if e["type"] in ("company", "location")]
    if share >= 0.5:
        return "Mostly right" + (", check the flagged details" if flagged or namesake else "")
    if confirmed:
        return "Partly right" + (", check the flagged details" if flagged or namesake else "")
    return "Gets your facts wrong or leaves them out" if named else "Didn't name you"


# ─── run ──────────────────────────────────────────────────────────────────────

def default_question(profile, override=None):
    if override:
        return override
    name = profile["name"]
    kf = (profile.get("known_for") or [""])[0]
    return f"Who is {name}, {kf}?" if kf else f"Who is {name}?"


def overview_query(profile):
    kf = (profile.get("known_for") or [""])[0]
    return f"{profile['name']} {kf}".strip()


def build_calls(profile, question, providers, overview=True):
    calls = [m.make_ask(question, providers=providers, web_search=True, track_brands=[profile["name"]],
                        tag="ask")]
    if overview:
        calls.append(m.make_call(overview_query(profile), profile["name"], "ai_overview", tag="overview"))
    return calls


def analyse(profile, results):
    cards, failures = [], []
    for call, resp in results:
        excerpt = call.get("endpoint") != "ask"
        if resp.get("_error"):
            failures.append({"engine": m.call_label(call), "error": resp["_error"]})
            continue
        for slot_name, err in m.slot_errors(resp).items():
            failures.append({"engine": m.SLOT_LABEL.get(slot_name, slot_name), "error": err or "no answer"})
        for name, slot in m.slots(resp):
            if slot.get("surface_present") is False:
                failures.append({"engine": m.SLOT_LABEL.get(name, name),
                                 "error": "Google showed no AI Overview for this search"})
                continue
            cards.append(analyse_engine(name, slot, profile, excerpt_only=excerpt, question=call["query"]))
    cards.sort(key=lambda c: ENGINE_ORDER.index(c["slot"]) if c["slot"] in ENGINE_ORDER else 99)
    return cards, failures


def own_pages(profile, n=3):
    """The user's own pages and profiles, one per site/profile, for the fix list."""
    out, seen = [], set()
    for link in profile.get("links", []):
        h = m.host(link)
        key = link.rstrip("/").lower() if any(h == p or h.endswith("." + p) for p in bp.PLATFORMS) else h
        if key not in seen:
            seen.add(key)
            out.append(link.rstrip("/"))
    return out[:n]


def fix_list(profile, cards):
    """Concrete fixes, limited to pages the user controls (plus how to handle third-party pages)."""
    fixes = []
    own = own_pages(profile)
    own_str = ", ".join(own) if own else "your about page and profiles"
    answered = [c for c in cards if not c["excerpt_only"] and c["answer_chars"]]
    miss = Counter()
    for c in answered:
        for f in c["facts"]:
            if f["status"] == "missing":
                miss[(f["key"], f["value"])] += 1
    missed = [(k, v, n) for (k, v), n in miss.most_common() if n >= max(1, (len(answered) + 1) // 2)]
    if missed:
        fixes.append("Engines missed: " + "; ".join(f"your {k} \"{v}\" ({n} of {len(answered)})" for k, v, n in missed)
                     + f". State these in the first lines of {own_str}, in the same words on each.")
    flagged = OrderedDict()
    for c in cards:
        for e in c["possible_errors"]:
            if e["type"] in ("company", "location"):
                flagged.setdefault(e["value"], []).append(c["engine"])
    if flagged:
        fixes.append("Check these details engines attached to your name: " + "; ".join(
            f"\"{v}\" ({', '.join(es)})" for v, es in list(flagged.items())[:6])
            + ". If one isn't you or is out of date, make your current details explicit on your own pages and look "
              "at which cited page says it.")
    if any(c["namesake_signs"] for c in cards):
        kf = (profile.get("known_for") or ["your company or field"])[0]
        fixes.append(f"Some answers may blend you with someone else. Write your name with a distinguishing detail "
                     f"(\"{profile['name']}, {kf}\") in page titles and bios, and add Person structured data with "
                     "sameAs links to all your profiles.")
    if cards and not any(c["own_pages_cited"] for c in cards):
        fixes.append("No engine cited a page of yours. Make sure your about page is indexable, has your full name in "
                     "the title, and links to your profiles (and they link back).")
    for issue in (profile.get("audit") or {}).get("issues", []):
        if not issue.startswith("Titles used") and len(fixes) < 7:
            fixes.append(issue)
    third = Counter(m.host(u) for c in cards for u in c["citations"] if not is_own(u, profile.get("links", [])))
    if third:
        top = ", ".join(h for h, _ in third.most_common(3))
        note = (f"Pages you don't control shaped these answers (most cited: {top}). If one is wrong, use that "
                "site's own correction or profile-claim process.")
        if any("wikipedia.org" in h for h in third):
            note += " Don't edit a Wikipedia article about yourself; propose changes on its Talk page."
        fixes.append(note)
    return fixes


def headline(profile, cards, failures):
    if not cards:
        return "No answers were captured, so nothing was measured. Failed calls are refunded; try again later."
    n = len(cards)
    right = sum(1 for c in cards if c["verdict"].startswith("Mostly right"))
    other = sum(1 for c in cards if c["namesake_signs"] and not c["verdict"].startswith("Doesn't know"))
    unknown = sum(1 for c in cards if c["verdict"] == "Doesn't know you")
    repeats = sum(1 for c in cards if c["verdict"].startswith("Repeats"))
    if repeats and not right:
        parts = [f"{repeats} of {n} engines describe you the way the question did, but there were no other facts "
                 "to check (add --fact, e.g. --fact company=Acme --fact location=Austin)"]
    else:
        parts = [f"{right} of {n} engines mostly {'gets' if right == 1 else 'get'} you right"]
        if repeats:
            parts.append(f"{repeats} only {'repeats' if repeats == 1 else 'repeat'} what you asked")
    if other:
        parts.append(f"{other} {'shows' if other == 1 else 'show'} signs of a namesake mix-up")
    if unknown:
        parts.append(f"{unknown} {'doesn' if unknown == 1 else 'don'}'t know you")
    return "; ".join(parts) + "."


def write_outputs(out, profile, question, cards, failures, fixes, region, partial=None):
    data = {"name": profile["name"], "question": question, "overview_query": overview_query(profile),
            "region": region, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "headline": headline(profile, cards, failures), "engines": cards, "failures": failures,
            "fixes": fixes, "partial": partial,
            "note": "AI answers vary between runs. Flags are prompts to check, not findings of fact."}
    m.save_json(os.path.join(out, "what_ai_says.json"), data)
    with open(os.path.join(out, "what_ai_says.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["engine", "verdict", "fact", "value", "status"])
        for c in cards:
            for fct in c["facts"] or [{"key": "", "value": "", "status": ""}]:
                w.writerow([c["engine"], c["verdict"], fct["key"], fct["value"], fct["status"]])
    L = [f"# What AI says about {profile['name']}", "",
         f"Asked \"{question}\" (ChatGPT, Claude, Gemini, Perplexity: full answers with web search) and searched "
         f"\"{overview_query(profile)}\" on Google (AI Overview) · region `{region}` · {time.strftime('%Y-%m-%d')}.",
         "", "## Verdict", "", data["headline"], "",
         "AI answers change between runs and over time. This is one sample. Flags below are things to check, "
         "not statements of fact.", ""]
    if partial:
        L += [f"**Partial run:** {partial}", ""]
    for c in cards:
        L += [f"## {c['engine']}: {c['verdict']}", ""]
        if c["quote"]:
            L += [f"> {c['quote']}", ""]
        if c["excerpt_only"]:
            L.append("_Google AI Overview: only the text around your name is returned, so facts elsewhere in the "
                     "answer can be missed._")
        if c["total_facts"]:
            conf = [f"{f['key']}: {f['value']}" + (" (partly)" if f["status"] == "partial" else "")
                    + (" (was in the question)" if f.get("in_question") else "")
                    for f in c["facts"] if f["status"] != "missing"]
            miss = [f"{f['key']}: {f['value']}" for f in c["facts"] if f["status"] == "missing"]
            L.append(f"- **Confirmed ({len(conf)}/{c['total_facts']}):** " + ("; ".join(conf) or "none"))
            L.append("- **Missing:** " + ("; ".join(miss) or "none"))
        errs = [e for e in c["possible_errors"]]
        if errs:
            L.append("- **Check this:** " + "; ".join(
                {"company": "linked to ", "location": "placed in ", "field": "described as "}[e["type"]] + e["value"]
                for e in errs[:6]))
        if c["namesake_signs"]:
            L.append("- **Possible namesake mix-up:** " + "; ".join(c["namesake_signs"]))
        if c["citations"]:
            own = set(c["own_pages_cited"])
            L.append("- **Cited:** " + ", ".join((u + " (yours)") if u in own else u for u in c["citations"][:8]))
        else:
            L.append("- **Cited:** none")
        L.append("")
    if failures:
        L += ["## No answer captured", ""] + [f"- {f['engine']}: {f['error']}" for f in failures] + \
             ["", "Failed engines are refunded. Re-run later to fill the gaps.", ""]
    L += ["## Fix list", "", "Only pages you control, or can ask to have corrected:", ""]
    L += [f"{i}. {fx}" for i, fx in enumerate(fixes, 1)] or ["Nothing urgent."]
    L += ["", "Re-run in a few weeks after changing your pages; engines pick up changes at different speeds.", "",
          m.footer(SKILL)]
    path = os.path.join(out, "what_ai_says.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--facts", required=True, help="facts.json from build_profile.py")
    ap.add_argument("-q", "--question", help="Ask this instead of 'Who is <name>, <known-for>?'")
    ap.add_argument("--providers", default="openai,anthropic,gemini,perplexity",
                    help="Model APIs to ask (default all four; one provider costs about 80 instead of 250)")
    ap.add_argument("--no-overview", action="store_true", help="Skip Google AI Overview (saves 15 credits)")
    ap.add_argument("--out", help="Output folder (default: the facts.json folder)")
    bp.add_consent_args(ap)
    m.add_api_args(ap)
    args = ap.parse_args(argv)
    bp.require_consent(args, SKILL)  # before anything else, including --dry-run

    with open(args.facts, encoding="utf-8") as f:
        profile = json.load(f)
    if not profile.get("name"):
        sys.exit("facts.json has no name. Run build_profile.py first.")
    out = args.out or os.path.dirname(os.path.abspath(args.facts))
    os.makedirs(out, exist_ok=True)
    question = default_question(profile, args.question)
    providers = [p.strip() for p in args.providers.split(",") if p.strip() in m.ASK_PROVIDERS]
    calls = build_calls(profile, question, providers or list(m.ASK_PROVIDERS), overview=not args.no_overview)
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return
    partial = None
    if len(results) < len(calls):
        partial = f"{len(calls) - len(results)} of {len(calls)} call(s) did not run (see the console message)."
    cards, failures = analyse(profile, results)
    fixes = fix_list(profile, cards)
    print(write_outputs(out, profile, question, cards, failures, fixes, args.region, partial))


if __name__ == "__main__":
    main()
