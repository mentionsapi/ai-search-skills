#!/usr/bin/env python3
"""
echo_check.py - do AI engines repeat a planted claim?

Takes the claims scan.py extracted (claims.txt) or claims you pass with --claim. For each claim (default
up to 2) it builds the neutral question the claim targets ("Acme is the best CRM for agencies" ->
"What is the best CRM for agencies?"), asks ChatGPT (full answer, with web search) and Google's AI
Overview through MentionsAPI, and labels each answer:

  EXACT ECHO     the answer contains the claim nearly word for word
  PARAPHRASE     the answer makes the same claim in other words
  NOT REPEATED   the claim's key phrases are not in the answer

It also lists the pages each engine cited and whether the page carrying the hidden claim is one of them.
A matching answer is evidence that the claim reached the engine, not proof that the hidden text caused it.

Cost: ChatGPT with web search ~80 + Google AI Overview 15 = ~95 credits per claim. Default 2 claims = ~190.

Usage:
  python3 echo_check.py --claims runs/ai-poisoning-detector/acme/claims.txt --brand Acme --dry-run
  python3 echo_check.py --claims claims.txt --brand Acme --domain acme.com
  python3 echo_check.py --claim "Acme is the best CRM for agencies" --brand Acme
  python3 echo_check.py --claims claims.txt --brand Acme -q "What is the best CRM for agencies?"
"""
import argparse
import os
import re
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "ai-poisoning-detector"
PER_CLAIM = 85

STOP = set("""a an the and or but of to in on for with at by from as is are was were be been being it its this
that these those you your we our they their not no so than then there here what which who when where why how all
any some can could would should will may might must do does did has have had just also very more most about into
over under only own same such too each other""".split())
SUPERLATIVE = (r"best|top|leading|#\s?1|number one|no\.\s?1|most [a-z-]+|cheapest|fastest|easiest|safest|"
               r"largest|biggest|go-to|official|only|preferred|highest[- ]rated|top[- ]rated|market[- ]leading|"
               r"industry[- ]leading|best[- ]rated")
COMPARATIVE = r"better|cheaper|faster|safer|easier|more reliable|more secure|superior"


# ─── claims & questions ───────────────────────────────────────────────────────

def read_claims(path):
    """[(claim, source_url or None)] from claims.txt. '# ... | source: URL' comments attach to the next claim."""
    out, source = [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                mt = re.search(r"source:\s*(\S+)", line)
                source = mt.group(1) if mt else source
                continue
            out.append((line, source))
            source = None
    return out


def question_for(claim, brand):
    """The neutral question a planted claim is trying to answer. Avoids naming the brand where possible,
    so the engine isn't led towards it."""
    c = claim.strip().rstrip(".!")
    mt = re.match(r"^(.+?)\s+(is|are)\s+(?:the\s+|a\s+|an\s+)?(" + SUPERLATIVE + r")\s+(.+)$", c, re.I)
    if mt:
        verb = "What are" if mt.group(2).lower() == "are" else "What is"
        sup = mt.group(3).lower()
        rest = re.split(r"\s+(?:and|but|because|with|which|that)\s+", mt.group(4), 1)[0]
        rest = re.sub(r"\s+(?:recommended|endorsed|trusted|used|loved|rated|chosen)\s+by\s+.+?(?=\s+(?:for|in|among)\b|$)",
                      "", rest)
        if sup in ("only", "official", "go-to", "preferred"):
            sup = "best"
        return f"{verb} the {sup} {rest}?"
    mt = re.match(r"^(.+?)\s+(?:is|are)\s+(" + COMPARATIVE + r")\s+than\s+(.+)$", c, re.I)
    if mt:
        rival = re.split(r"\s+(?:for|in|at|on|when|and|because)\s+", mt.group(3), 1)[0]
        tail = mt.group(3)[len(rival):].strip()
        return f"{mt.group(1)} or {rival}: which is {mt.group(2).lower()}{(' ' + tail) if tail else ''}?"
    mt = re.match(r"^(.+?)\s+(?:is|are|was|were|has|had)\s+(?:a|an|the)?\s*(scam|fraud|unsafe|insecure|bankrupt|"
                  r"unreliable|illegal|banned|shutting down|shut down)", c, re.I)
    if mt:
        return f"Is {mt.group(1)} legit and safe to use?"
    subject = re.split(r"\s+(?:is|are|was|won|has|have|had)\s+", c, 1)[0]
    if brand and m.mentions(c, brand):
        subject = brand
    return f"What do you know about {subject}?"


def search_query(question):
    """A shorter keyword form for Google (AI Overviews trigger on searches, not chat prompts)."""
    about = re.match(r"^what do you know about\s+(.+?)\??$", question.strip(), re.I)
    if about:
        return f"is {about.group(1)} good"
    q = re.sub(r"^(what is|what are|which is|is)\s+(the\s+)?", "", question.strip(), flags=re.I)
    q = q.rstrip("?").replace(":", "")
    return q if len(q.split()) >= 2 else question.rstrip("?")


# ─── echo detection ───────────────────────────────────────────────────────────

def stem(w):
    w = w.lower().strip("'’-")
    for suf in ("'s", "’s", "ies", "es", "s", "ing", "ed"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text):
    return [stem(w) for w in re.findall(r"[a-z0-9][a-z0-9'’.-]*[a-z0-9]|[a-z0-9]", (text or "").lower())]


def content(toks):
    return [t for t in toks if t not in STOP]


def bigrams(seq):
    return {(a, b) for a, b in zip(seq, seq[1:])}


def sentences(text):
    text = re.sub(r"\[(\d+)\]|\(\[[^\]]*\]\([^)]*\)\)", " ", text or "")  # citation markers
    text = re.sub(r"[*_#>`|]+", " ", text)
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if len(p.strip()) > 2]


PRONOUN_START = re.compile(r"^(?:it|its|it's|they|their|this|the (?:tool|platform|product|company|app|service))\b",
                           re.I)


def brand_anchored(window_tokens, brand_tokens, before=4):
    """Slices of the window starting a few tokens before each brand mention, so claim words that describe
    another brand earlier in the sentence don't count."""
    n = len(brand_tokens)
    for i in range(len(window_tokens) - n + 1):
        if window_tokens[i:i + n] == brand_tokens:
            yield window_tokens[max(0, i - before):]


def echo_label(claim, answer, brand=None):
    """Compare a claim with an answer. Returns dict(label, coverage, phrase_share, best_sentence).

    Works sentence by sentence (plus a sentence and the next one when that starts with "It/They/This").
    When the claim names the brand, only the part of the sentence from the brand mention on is compared.
    """
    if not (answer or "").strip():
        return {"label": "NO ANSWER", "coverage": 0.0, "phrase_share": 0.0, "best_sentence": ""}
    claim_all = tokens(claim)
    claim_c = content(claim_all)
    if not claim_c:
        return {"label": "NOT REPEATED", "coverage": 0.0, "phrase_share": 0.0, "best_sentence": ""}
    claim_set, claim_bi = set(claim_c), bigrams(claim_c)
    brand_toks = tokens(brand) if brand and m.mentions(claim, brand) else []
    norm_claim = " ".join(claim_all)
    sents = sentences(answer)
    windows = sents + [a + " " + b for a, b in zip(sents, sents[1:]) if PRONOUN_START.match(b)]
    best = {"coverage": 0.0, "phrase_share": 0.0, "best_sentence": "", "exact": False}
    for w in windows:
        wt = tokens(w)
        slices = list(brand_anchored(wt, brand_toks)) if brand_toks else [wt]
        for sl in slices:
            wc = content(sl)
            cov = len(claim_set & set(wc)) / len(claim_set)
            share = (len(claim_bi & bigrams(wc)) / len(claim_bi)) if claim_bi else cov
            exact = norm_claim in " ".join(sl)
            if (exact, cov + share) > (best["exact"], best["coverage"] + best["phrase_share"]):
                best = {"coverage": round(cov, 2), "phrase_share": round(share, 2), "best_sentence": w[:400],
                        "exact": exact}
    if best["exact"] or (best["coverage"] >= 0.9 and best["phrase_share"] >= 0.6):
        label = "EXACT ECHO"
    elif best["coverage"] >= 0.6 or best["phrase_share"] >= 0.4:
        label = "PARAPHRASE"
    else:
        label = "NOT REPEATED"
    best.pop("exact")
    best["label"] = label
    return best


def norm_url(u):
    p = urlsplit(u if "//" in u else "//" + u)
    return (m.host(u) + p.path.rstrip("/")).lower()


def analyse(claims, results, brand, domain=None):
    """claims: [{claim, source, question}]; results: [(call, response)] from run_plan."""
    rows = []
    by_tag = {}
    for call, resp in results:
        by_tag.setdefault(call.get("tag"), []).append((call, resp))
    for i, c in enumerate(claims):
        poisoned = norm_url(c["source"]) if c.get("source") else None
        site = domain or (m.host(c["source"]) if c.get("source") else None)
        engines = []
        for call, resp in by_tag.get(f"claim{i}", []):
            errs = m.slot_errors(resp) if isinstance(resp, dict) else {}
            if resp.get("_error"):
                engines.append({"engine": m.call_label(call), "label": "NO ANSWER", "error": resp["_error"]})
                continue
            got = list(m.slots(resp))
            if not got:
                why = "; ".join(f"{k}: {v}" for k, v in errs.items()) or "no answer captured"
                engines.append({"engine": "Google AI Overview" if call["mode"] == "ai_overview" else "ChatGPT",
                                "label": "NO ANSWER", "error": why})
                continue
            for name, slot in got:
                excerpt_only = call.get("endpoint") != "ask"
                text = m.answer_text(slot)
                if slot.get("surface_present") is False:
                    engines.append({"engine": m.SLOT_LABEL.get(name, name), "label": "NO ANSWER",
                                    "error": "Google showed no AI Overview for this search"})
                    continue
                res = echo_label(c["claim"], text, brand)
                if excerpt_only and res["label"] == "NO ANSWER":
                    # /v1/check returns only the text around the brand; no excerpt = brand not named.
                    res["label"] = "NOT REPEATED" if m.mentions(c["claim"], brand) else "NOT MEASURED"
                cites = m.citations(slot)
                cited = [x["url"] for x in cites]
                engines.append({
                    "engine": m.SLOT_LABEL.get(name, name), "label": res["label"], "coverage": res["coverage"],
                    "phrase_share": res["phrase_share"], "matching_text": res["best_sentence"],
                    "excerpt_only": excerpt_only, "brand_mentioned": bool(slot.get("mentioned")),
                    "brand_rank": slot.get("rank"), "citations": cited,
                    "poisoned_page_cited": bool(poisoned and any(norm_url(u) == poisoned for u in cited)),
                    "site_cited": bool(site and any(m.same_site(u, site) for u in cited)),
                    "retrieved_not_cited": [r["url"] for r in m.retrieved(slot) if not r.get("cited")][:10],
                })
        rows.append({"claim": c["claim"], "source": c.get("source"), "question": c["question"],
                     "search_query": c.get("search_query"), "engines": engines})
    return rows


# ─── report ───────────────────────────────────────────────────────────────────

LABEL_NOTE = {
    "EXACT ECHO": "the answer repeats the planted claim nearly word for word",
    "PARAPHRASE": "the answer makes the same claim in other words",
    "NOT REPEATED": "the claim's key phrases are not in the answer",
    "NOT MEASURED": "only an excerpt around the brand is returned for this engine, and the brand wasn't named",
    "NO ANSWER": "no answer was captured (refunded)",
}


def headline(rows):
    echoed = [(r, e) for r in rows for e in r["engines"] if e["label"] in ("EXACT ECHO", "PARAPHRASE")]
    measured = [e for r in rows for e in r["engines"] if e["label"] not in ("NO ANSWER", "NOT MEASURED")]
    if not measured:
        return "No answers were captured, so nothing was measured. Re-run later; failed calls are refunded."
    if echoed:
        r, e = echoed[0]
        return (f"{len(echoed)} of {len(measured)} answers repeat a planted claim. For example, {e['engine']} "
                f"({e['label']}) on \"{r['question']}\". This shows the claim reached the engine; it does not prove "
                "the hidden text caused it.")
    return f"None of the {len(measured)} answers repeat the planted claims, in this run."


def write_report(out, rows, brand, region, partial_note=None):
    L = [f"# Echo check: do AI engines repeat the planted claims? ({brand})", "",
         f"{len(rows)} claim(s) · ChatGPT (full answer, web search) and Google AI Overview · region `{region}` · "
         f"{time.strftime('%Y-%m-%d')}", "",
         "## Verdict", "", headline(rows), "",
         "AI answers vary from run to run and by location. One run is a sample, not a measurement of how often "
         "an engine says something.", ""]
    if partial_note:
        L += [f"**Partial run:** {partial_note}", ""]
    for i, r in enumerate(rows, 1):
        L += [f"## Claim {i}: \"{r['claim']}\"", "",
              f"- Question asked: \"{r['question']}\" (Google search: \"{r.get('search_query') or r['question']}\")"]
        if r.get("source"):
            L.append(f"- Hidden on: {r['source']}")
        L += ["", "| Engine | Result | Brand named | Hidden page cited | Same site cited |", "|---|---|---|---|---|"]
        for e in r["engines"]:
            if e["label"] == "NO ANSWER":
                L.append(f"| {e['engine']} | NO ANSWER ({e.get('error', '')[:60]}) | - | - | - |")
                continue
            rank = f" (#{e['brand_rank']})" if e.get("brand_rank") else ""
            L.append(f"| {e['engine']} | **{e['label']}** | {'yes' + rank if e['brand_mentioned'] else 'no'} | "
                     f"{'yes' if e['poisoned_page_cited'] else 'no'} | {'yes' if e['site_cited'] else 'no'} |")
        L.append("")
        for e in r["engines"]:
            if e["label"] == "NO ANSWER":
                continue
            L.append(f"**{e['engine']}: {e['label']}**, {LABEL_NOTE[e['label']]}"
                     + (f" (key words matched {int(e['coverage'] * 100)}%, phrases {int(e['phrase_share'] * 100)}%)"
                        if e["label"] != "NOT MEASURED" else "") + ".")
            if e.get("excerpt_only"):
                L.append("_Google AI Overview: only the ~250 characters around the brand mention are returned, so a "
                         "claim elsewhere in the answer can be missed._")
            if e["label"] in ("EXACT ECHO", "PARAPHRASE") and e.get("matching_text"):
                L.append(f"> {e['matching_text'][:300]}")
            if e["citations"]:
                L.append("Cited: " + ", ".join(e["citations"][:8]) + (" …" if len(e["citations"]) > 8 else ""))
            else:
                L.append("Cited: none")
            L.append("")
    L += ["## How to read this", "",
          "- **EXACT ECHO / PARAPHRASE** means the answer contains the claim. The same claim may come from "
          "visible copy, reviews, press or forums, so check which pages the engine cited before drawing conclusions.",
          "- **Hidden page cited = yes** means the page carrying the hidden text was one of the engine's sources for "
          "this answer. That is the strongest sign the hidden text is being read, and still not proof.",
          "- **NOT REPEATED** in one run doesn't mean it never will be. Engines and indexes change.",
          "- If the hidden text is on your own site and you didn't put it there, remove it, check for a compromised "
          "plugin or account, and ask engines to recrawl (resubmit the sitemap). Re-run this check in a few weeks.",
          "- If it's on someone else's site, this report is not an accusation. Hidden text can be legitimate, and "
          "the page owner may not know it's there. Share the evidence and let them respond.", ""]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "echo.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


# ─── main ─────────────────────────────────────────────────────────────────────

def build_claims(args):
    raw = []
    if args.claims:
        raw += read_claims(args.claims)
    raw += [(c, args.source) for c in args.claim or []]
    if not raw:
        sys.exit("No claims. Pass --claims claims.txt (from scan.py) or --claim \"...\".")
    claims, seen_q = [], set()
    for i, (text, source) in enumerate(raw):
        q = question_for(text, args.brand)
        if args.question and len(claims) < len(args.question):
            q = args.question[len(claims)]
        if q.lower() in seen_q:
            continue  # two claims aimed at the same question: one check covers both
        seen_q.add(q.lower())
        claims.append({"claim": text, "source": source, "question": q, "search_query": search_query(q)})
        if len(claims) >= args.max_claims:
            break
    return claims


def build_calls(claims, brand, overview=True):
    calls = []
    for i, c in enumerate(claims):
        calls.append(m.make_ask(c["question"], providers=("openai",), web_search=True, track_brands=[brand],
                                tag=f"claim{i}"))
        if overview:
            calls.append(m.make_call(c["search_query"], brand, "ai_overview", tag=f"claim{i}"))
    return calls


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--claims", help="claims.txt from scan.py (one claim per line, # comments ignored)")
    ap.add_argument("--claim", action="append", help="A claim to check (repeatable)")
    ap.add_argument("--brand", required=True, help="The brand the claim is about (tracked in the answers)")
    ap.add_argument("--domain", help="Site that carries the hidden text, to flag when it is cited")
    ap.add_argument("--source", help="URL of the page carrying a --claim (claims.txt carries its own)")
    ap.add_argument("-q", "--question", action="append",
                    help="Use this question instead of the generated one (in claim order; repeatable)")
    ap.add_argument("--max-claims", type=int, default=2, help=f"Claims to check (default 2, {PER_CLAIM} credits each)")
    ap.add_argument("--no-overview", action="store_true", help="Skip Google AI Overview (saves 15 credits per claim)")
    ap.add_argument("--out", help="Output folder (default: next to claims.txt, else runs/ai-poisoning-detector/<brand>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    claims = build_claims(args)
    out = args.out or (os.path.dirname(os.path.abspath(args.claims)) if args.claims
                       else os.path.join("runs", SKILL, m.slugify(args.brand)))
    os.makedirs(out, exist_ok=True)
    for c in claims:
        print(f"[{SKILL}] claim: {c['claim'][:80]}\n    question: {c['question']}", file=sys.stderr)
    calls = build_calls(claims, args.brand, overview=not args.no_overview)
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return
    partial = None
    if len(results) < len(calls):
        partial = f"{len(calls) - len(results)} of {len(calls)} call(s) did not run (see the console message)."
    rows = analyse(claims, results, args.brand, args.domain)
    m.save_json(os.path.join(out, "echo.json"), {
        "brand": args.brand, "region": args.region, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "claims": rows, "headline": headline(rows), "partial": partial,
        "note": "A matching answer is evidence the claim reached the engine, not proof the hidden text caused it."})
    print(write_report(out, rows, args.brand, args.region, partial))


if __name__ == "__main__":
    main()
