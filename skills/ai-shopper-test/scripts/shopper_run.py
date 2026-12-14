#!/usr/bin/env python3
"""
shopper_run.py - ask ChatGPT and Google AI Mode your buyer tasks: do you make the shortlist?

Runs buyer tasks (tasks.txt from readiness.py) through MentionsAPI:
  * live ChatGPT (chatgpt_live): the brands it names, in answer order, and the pages it cited;
  * Google AI Mode (ai_mode): whether you were mentioned and at what rank, the pages it cited and
    the brands detectable in them;
  * one full-text ChatGPT answer (model API with web search) on the first task, to read what price and
    plan it quotes for you and compare that with your pricing page (readiness.json).

Gives a verdict: PASS (shortlisted in most answers), PARTIAL or FAIL, and what knocked you out: the
brands and pages that won, plus readiness failures that plausibly explain it.
Writes shortlist.md, shortlist.csv and shortlist.json.

Needs MENTIONSAPI_KEY (new accounts get 300 free credits, no card). Without it, exits 2 with a signup link.

Usage:
  python3 shopper_run.py --brand Pipedrive --domain pipedrive.com \\
      --tasks runs/ai-shopper-test/pipedrive/tasks.txt --competitor HubSpot --competitor "Zoho CRM" --dry-run

Default plan: 3 tasks x (chatgpt_live 35 + ai_mode 35) + 1 full-text ChatGPT answer (80) = 290 credits.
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
import shop_parse as sp  # noqa: E402

SKILL = "ai-shopper-test"
SURFACE = {"chatgpt": "ChatGPT", "ai_mode": "Google AI Mode", "ask": "ChatGPT full answer"}
PASSING_RX = re.compile(r"integrat|connects? (?:with|to)|alternative to|switch(?:ing)? from|instead of|unlike|"
                        r"migrat|import from|works with|plugs? into|compared to", re.I)
VENDOR_PATH_RX = re.compile(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:pricing|plans|prices|features|product|products)?/?$|"
                            r"/(?:pricing|plans)", re.I)
LATE_RANK = 10  # a mention below this rank is reported as "mentioned late", not shortlisted
CAUSES = {
    "price_in_html": "Your prices weren't readable in the pricing page HTML; budget questions favour vendors whose "
                     "prices an AI can read.",
    "sales_gate": "Your pricing page shows \"contact sales\" with no price, so there is nothing to compare against a budget.",
    "robots_ai": "robots.txt blocks some AI search agents, so those engines can't read or cite your pages.",
    "reachable": "A plain fetch of your site hit a block or bot challenge, which can stop AI agents reading it.",
    "page_text": "Key pages have almost no text without JavaScript, so most AI fetchers see little.",
    "comparison_pages": "No comparison or alternatives pages were found, and comparison pages are what these answers "
                        "often cite.",
    "audience": "No clear \"who it's for\" sentence was found, so the AI has less to match you to the buyer in the task.",
    "price_schema": "No price in structured data (JSON-LD), so prices depend on reading the page text.",
    "free_plan": "No free plan or trial wording was found, and the tasks ask for one.",
}


# ─── names ────────────────────────────────────────────────────────────────────

def compact(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def same_name(a, b):
    ca, cb = compact(a), compact(b)
    if not ca or not cb:
        return False
    if ca == cb:
        return True
    short, long_ = sorted((ca, cb), key=len)
    return len(short) >= 4 and long_.startswith(short)


def position(name, names):
    for i, n in enumerate(names, 1):
        if same_name(name, n):
            return i
    return None


def names_in(text, lexicon):
    """Lexicon names in order of first appearance in text (case-insensitive, whole word)."""
    hits = []
    for name in lexicon:
        mt = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text or "", re.I)
        if mt:
            hits.append((mt.start(), name))
    out = []
    for _, n in sorted(hits):
        if not any(same_name(n, o) for o in out):
            out.append(n)
    return out


def domain_brand(url, lexicon):
    """Brand behind a vendor page (pricing, features or home page on the vendor's own domain)."""
    h = m.host(url)
    label = h.split(".")[-2] if h.count(".") >= 1 else h
    for name in lexicon:
        if compact(name) and (compact(name) == compact(label) or compact(label).startswith(compact(name))
                              or compact(name).startswith(compact(label)) and len(compact(label)) >= 4):
            return name
    path = "/" + url.split("//", 1)[-1].split("/", 1)[-1] if "/" in url.split("//", 1)[-1] else "/"
    if VENDOR_PATH_RX.search(path) and "/blog" not in path:
        return label.capitalize() if label.islower() else label
    return None


def markdown_names(text):
    """Brand-looking names from numbered/bulleted bold items and headings: '1. **Pipedrive**', '### HubSpot'."""
    out = []
    for mt in re.finditer(r"(?m)^\s*(?:#{2,4}\s*|\d+[.)]\s*|[-*]\s+)(?:\*\*|__)?([A-Z][\w.&+' -]{1,30}?)(?:\*\*|__|:| [-–—(]|$)",
                          text or ""):
        name = mt.group(1).strip(" .:-")
        if 1 <= len(name.split()) <= 3 and not re.match(r"(?i)(?:step|option|plan|pros|cons|price|pricing|best|"
                                                       r"summary|bottom|why|how|what|note|tip|free|pro|basic|starter|"
                                                       r"premium|business|enterprise|team|cost|features?)\b", name):
            out.append(name)
    return list(dict.fromkeys(out))


# ─── classification ───────────────────────────────────────────────────────────

def classify(mentioned, rank, context, brand, cited=False):
    """shortlisted | mentioned in passing | mentioned late (rank N) | cited but not named | not mentioned."""
    if not mentioned:
        return "cited but not named" if cited else "not mentioned"
    mt = re.search(re.escape(brand), context or "", re.I)
    if mt and PASSING_RX.search(context[max(0, mt.start() - 90): mt.end() + 40]):
        return "mentioned in passing"
    if rank and rank > LATE_RANK:
        return f"mentioned late (rank {rank})"
    return "shortlisted"


# ─── prices quoted for the brand ──────────────────────────────────────────────

def brand_lines(text, brand, lexicon):
    """Lines of the answer that talk about the brand: from a line naming it (or a heading naming it)
    until a heading or list item names a different brand."""
    owner, out = None, []
    for line in (text or "").splitlines():
        names = names_in(line, lexicon)
        header = bool(re.match(r"\s*(?:#{1,4}\s|\d+[.)]\s|[-*]\s+\*\*|\*\*|\|)", line))
        if header and names:
            owner = names[0]
        elif owner is None and len(names) == 1:
            owner = names[0]
        if (owner and same_name(owner, brand)) or any(same_name(n, brand) for n in names):
            out.append(line)
    return out


def quoted_prices(text, brand, lexicon, task):
    """Prices the answer states for the brand (ignoring numbers that just echo the task's budget)."""
    lines = brand_lines(text, brand, lexicon)
    echo = {p["amount"] for p in sp.prices(task)}
    found = [p for p in sp.prices("\n".join(lines)) if p["amount"] not in echo]
    body = "\n".join(lines)
    free_no = sorted(sp.free_kinds(mt.group(0) for mt in sp.NO_FREE_RX.finditer(body)))
    free_yes = sorted(sp.free_kinds(mt.group(0) for mt in sp.FREE_RX.finditer(body)))
    return found, free_yes, free_no, lines


def compare_prices(quoted, site_prices):
    """(mismatched quoted prices, site amounts). Amounts match within 1% (or a cent)."""
    site = sorted({round(p["amount"], 2) for p in site_prices})
    # Team totals and usage rates are derived numbers, not list prices: don't call them mismatches.
    listed = [q for q in quoted if not q.get("total") and not q.get("usage")]
    bad = [q for q in listed if not any(abs(q["amount"] - s) <= max(0.01, s * 0.01) for s in site)]
    return bad, site


# ─── analysis ─────────────────────────────────────────────────────────────────

def _cites(slot, domain):
    cites = [{"url": c["url"], "title": c.get("title", ""), "domain": m.host(c["url"])} for c in m.citations(slot)]
    return cites, bool(domain) and any(m.same_site(c["url"], domain) for c in cites)


def analyse(results, brand, domain, competitors):
    seen = []
    for call, resp in results:
        if call.get("mode") == "chatgpt_live" and not resp.get("_error"):
            for _, slot in m.slots(resp):
                seen += [n for n in m.entity_names(slot) if not any(same_name(n, s) for s in seen)]
    lexicon = [brand] + [c for c in competitors if c] + seen
    rows = []
    for call, resp in results:
        surface = "ask" if call.get("endpoint") == "ask" else ("chatgpt" if call["mode"] == "chatgpt_live" else "ai_mode")
        base = {"task": call["query"], "surface": surface}
        if resp.get("_error"):
            rows.append(dict(base, error=resp["_error"]))
            continue
        errs = m.slot_errors(resp)
        got = list(m.slots(resp))
        for _, err in errs.items():
            rows.append(dict(base, error=str(err or "no answer")))
        if not got and not errs:
            rows.append(dict(base, error="no answer captured"))
        for name, slot in got:
            if slot.get("surface_present") is False:
                rows.append(dict(base, error="no AI answer shown for this query"))
                continue
            cites, yours = _cites(slot, domain)
            text = m.answer_text(slot)
            if surface == "chatgpt":
                shortlist = m.entity_names(slot)
                source = "brands named, in answer order"
                if not shortlist:
                    shortlist = names_in(text + " " + " ".join(c["title"] for c in cites), lexicon)
                    source = "excerpt and citation titles (approximate)"
            elif surface == "ai_mode":
                shortlist = names_in(text, lexicon)
                for c in cites:
                    for n in names_in(c["title"], lexicon) + [domain_brand(c["url"], lexicon)]:
                        if n and not any(same_name(n, s) for s in shortlist):
                            shortlist.append(n)
                source = "brands detected in the excerpt and citations (approximate)"
            else:
                shortlist = names_in(text, lexicon)
                for n in markdown_names(text):
                    if not any(same_name(n, s) for s in shortlist):
                        shortlist.append(n)
                source = "full answer text"
            pos = position(brand, shortlist)
            if surface == "ai_mode":  # its shortlist is partly inferred from citations; trust the API's flag
                mentioned = bool(slot.get("mentioned"))
            else:
                mentioned = bool(slot.get("mentioned")) or pos is not None or m.mentions(text, brand)
            rank = pos if surface != "ai_mode" else (slot.get("rank") or pos)
            context = slot.get("context") or ""
            if surface == "ask" and mentioned:
                mt = re.search(re.escape(brand), text, re.I)
                context = text[max(0, mt.start() - 120): mt.end() + 120] if mt else ""
            status = classify(mentioned, rank, context, brand, cited=yours)
            row = dict(base, status=status, shortlisted=status == "shortlisted", position=pos,
                       api_rank=slot.get("rank"), shortlist=shortlist, shortlist_source=source,
                       context=" ".join(context.split())[:300], citations=cites, domain_cited=yours, error=None)
            if surface == "ask":
                q, fy, fn, lines = quoted_prices(text, brand, lexicon, call["query"])
                row.update(quoted_prices=[{k: v for k, v in p.items() if k != "pos"} for p in q],
                           says_free=fy, says_no_free=fn, answer_excerpt=text[:800])
            rows.append(row)
    return rows


def verdict(rows):
    ok = [r for r in rows if not r.get("error")]
    hits = sum(1 for r in ok if r["shortlisted"])
    if not ok:
        return "INCONCLUSIVE", hits, 0
    if hits * 2 > len(ok):
        return "PASS", hits, len(ok)
    return ("PARTIAL" if hits else "FAIL"), hits, len(ok)


def knocked_out(rows, brand, domain):
    """(winning brands, winning pages) from the answers where the brand was not shortlisted."""
    winners, pages = Counter(), Counter()
    for r in rows:
        if r.get("error") or r["shortlisted"]:
            continue
        for n in [x for x in r["shortlist"] if not same_name(x, brand)][:3]:
            winners[n] += 1
        for c in r["citations"]:
            if not (domain and m.same_site(c["url"], domain)):
                pages[c["url"]] += 1
    return winners.most_common(8), pages.most_common(8)


def likely_causes(readiness, tasks):
    if not readiness:
        return []
    checks = readiness.get("checks", {})
    out = []
    for cid, text in CAUSES.items():
        st = checks.get(cid, {}).get("status")
        if cid == "free_plan" and not any("free" in t.lower() for t in tasks):
            continue
        if st == "fail" or (st == "warn" and cid in ("comparison_pages", "audience", "price_schema", "free_plan")):
            out.append((cid, st, text))
    return out


def price_finding(rows, readiness, brand):
    ask = next((r for r in rows if r["surface"] == "ask" and not r.get("error")), None)
    if not ask:
        return None
    site = (readiness or {}).get("pricing", {}).get("prices") or []
    site_kinds = sp.free_kinds((readiness or {}).get("pricing", {}).get("free_plan_wording") or [])
    q = ask.get("quoted_prices") or []
    f = {"task": ask["task"], "quoted": q, "site": sorted({round(p["amount"], 2) for p in site}),
         "mismatched": [], "free_conflict": None, "compared": bool(site and q)}
    if site and q:
        f["mismatched"], _ = compare_prices(q, site)
    said_no = set(ask.get("says_no_free") or [])
    said_yes = set(ask.get("says_free") or []) - said_no
    if readiness and said_no & site_kinds:
        k = sorted(said_no & site_kinds)[0]
        f["free_conflict"] = f"the answer says {brand} has no free {k}, but your site mentions one"
    elif readiness and said_yes - site_kinds:
        k = sorted(said_yes - site_kinds)[0]
        f["free_conflict"] = f"the answer says {brand} has a free {k}; no such wording was found on your site"
    return f


# ─── output ───────────────────────────────────────────────────────────────────

def money(p):
    sym = sp.SYMBOL.get(p.get("currency"), "$")
    return f"{sym}{p['amount']:g}" + (" /seat" if p.get("seat") else "") + (f" /{p['period']}" if p.get("period") else "")


def write_csv(path, rows):
    cols = ["task", "surface", "status", "position", "api_rank", "shortlist", "your_domain_cited", "citations", "error"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r["task"], SURFACE[r["surface"]], r.get("status") or "", r.get("position") or "",
                        r.get("api_rank") or "", " > ".join(r.get("shortlist") or []),
                        "" if r.get("error") else ("yes" if r.get("domain_cited") else "no"),
                        " ".join(c["url"] for c in r.get("citations") or []), r.get("error") or ""])


def write_report(path, rows, args, domain, readiness, tasks, unrun):
    v, hits, n = verdict(rows)
    winners, pages = knocked_out(rows, args.brand, domain)
    causes = likely_causes(readiness, tasks)
    pf = price_finding(rows, readiness, args.brand)
    L = [f"# Will an AI shopper pick {args.brand}?", ""]
    head = f"**Verdict: {v}.** {args.brand} made the shortlist in {hits} of {n} answer(s)"
    if winners and v != "PASS":
        head += "; where it didn't, " + ", ".join(f"{w} ({c})" for w, c in winners[:3]) + " were named instead"
    L += [head + ".", ""]
    if pf and pf["mismatched"]:
        L += [f"**Price mismatch:** ChatGPT quoted {', '.join(money(p) for p in pf['mismatched'][:4])} for "
              f"{args.brand}, which isn't on your pricing page.", ""]
    L += [f"- Brand: {args.brand}" + (f" ({domain})" if domain else ""),
          f"- Competitors tracked: {', '.join(args.competitor_names) or 'none'}",
          f"- Region: {args.region} · Date: {datetime.date.today().isoformat()}", "",
          "PASS means shortlisted in more than half of the answers captured, PARTIAL at least once, FAIL never. "
          "AI answers change from run to run and by location; this is a small sample of real answers, not a rate.", ""]
    L += ["## Per task", "", "| Task | Surface | Result | Shortlist (first 5) | Your site cited |", "|---|---|---|---|---|"]
    for r in rows:
        if r.get("error"):
            L.append(f"| {r['task'][:70]} | {SURFACE[r['surface']]} | no answer captured ({r['error'][:40]}) | | |")
            continue
        res = r["status"] + (f", #{r['position']}" if r.get("position") and r["shortlisted"] else "")
        L.append(f"| {r['task'][:70]} | {SURFACE[r['surface']]} | {res} | {', '.join(r['shortlist'][:5]) or 'none detected'} | "
                 f"{'yes' if r['domain_cited'] else 'no'} |")
    L += ["", "ChatGPT shortlists are the brands it named, in order. AI Mode doesn't return a brand list, so its "
          "shortlist is detected from the answer excerpt and the cited pages (approximate); the shortlisted/mentioned "
          f"result there uses the API's own mention flag and rank (mentions below rank {LATE_RANK} count as late)."]
    L += ["", "## What knocked you out", ""]
    if v == "PASS" and not winners:
        L += [f"Nothing in this sample: {args.brand} was shortlisted in every answer captured."]
    else:
        if winners:
            L += ["Brands named where you weren't:", ""] + [f"- {w}: {c} answer(s)" for w, c in winners]
        if pages:
            L += ["", "Pages those answers cited:", ""] + [f"- {u} ({c})" for u, c in pages]
        if causes:
            L += ["", "Readiness issues that may explain it (likely causes, not proven):", ""]
            L += [f"- {text} ({cid}: {st.upper()})" for cid, st, text in causes]
        elif readiness is None:
            L += ["", "Run readiness.py first to see which site issues may explain this."]
    if pf:
        L += ["", "## What ChatGPT says you cost", "", f"Task: \"{pf['task']}\"", ""]
        if pf["quoted"]:
            L.append("- Quoted for you: " + ", ".join(money(p) for p in pf["quoted"][:8]))
        else:
            L.append(f"- No price was quoted for {args.brand} in this answer.")
        if pf["site"]:
            L.append("- Your pricing page: " + ", ".join(f"{a:g}" for a in pf["site"][:12]))
        elif readiness is None:
            L.append("- Your pricing page: not compared (run readiness.py first)")
        else:
            L.append("- Your pricing page: no prices were readable, so nothing to compare")
        if pf["compared"]:
            L.append("- Not on your pricing page: " + (", ".join(money(p) for p in pf["mismatched"]) or "none, the quote matches"))
        if pf["free_conflict"]:
            L.append(f"- Free plan: {pf['free_conflict']}")
        L += ["", "Check mismatches by hand: annual-vs-monthly prices, regional prices and old plans are the usual causes. "
              "Stale prices usually come from third-party pages, so look at the cited pages above."]
    if unrun:
        L += ["", "## Not run", "", "The run stopped early (out of credits or a bad key). These calls did not run:", ""]
        L += [f"- {m.call_label(c)}: {c['query']}" for c in unrun]
    L += ["", "## Task details", ""]
    for i, r in enumerate(rows, 1):
        L += [f"### {i}. {r['task']} ({SURFACE[r['surface']]})", ""]
        if r.get("error"):
            L += [f"No answer captured ({r['error']}). Not counted as \"not shortlisted\".", ""]
            continue
        L.append(f"- Result: {r['status']}" + (f" (API rank {r['api_rank']})" if r.get("api_rank") else ""))
        L.append(f"- Shortlist ({r['shortlist_source']}): {' > '.join(r['shortlist']) or 'none detected'}")
        if r.get("context"):
            L.append(f"- Excerpt: \"{r['context'][:260]}\"")
        if r["citations"]:
            L.append("- Cited:")
            L += [f"  - {c['title'] or c['domain']}: {c['url']}" for c in r["citations"][:8]]
        L.append("")
    L += ["## Not measured", "",
          "- Perplexity, Gemini, Copilot and agentic checkout flows.",
          "- Personalised answers (signed-in users, memory, location beyond the region setting)."]
    L.append(m.footer(SKILL))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return v, hits, n, winners, pf


# ─── main ─────────────────────────────────────────────────────────────────────

def read_tasks(args):
    tasks = list(args.task)
    if args.tasks:
        with open(args.tasks, encoding="utf-8") as f:
            tasks += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    return list(dict.fromkeys(tasks))


def build_calls(tasks, brand, competitors, live_n, modes, ask_n):
    calls = [m.make_call(t, brand, mode, tag=f"{mode}:{i}") for i, t in enumerate(tasks[:live_n], 1) for mode in modes]
    track = [brand] + [c for c in competitors if c][:9]
    calls += [m.make_ask(t, providers=("openai",), web_search=True, track_brands=track, tag=f"ask:{i}")
              for i, t in enumerate(tasks[:ask_n], 1)]
    return calls


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brand", required=True, help="Your brand, e.g. Pipedrive")
    ap.add_argument("--domain", help="Your domain, e.g. pipedrive.com (default: from readiness.json)")
    ap.add_argument("--tasks", help="File with one buyer task per line (readiness.py writes tasks.txt)")
    ap.add_argument("-t", "--task", action="append", default=[], help="A buyer task (repeatable)")
    ap.add_argument("--competitor", action="append", default=[], help="Competitor brand (repeatable)")
    ap.add_argument("--readiness", help="readiness.json for the price comparison (default: next to --out)")
    ap.add_argument("--live-tasks", type=int, default=3, help="Tasks to run on the live surfaces (default 3)")
    ap.add_argument("--modes", default="chatgpt_live,ai_mode", help="Live surfaces (default chatgpt_live,ai_mode)")
    ap.add_argument("--ask-tasks", type=int, default=1,
                    help="Tasks to also run as a full-text ChatGPT answer, about 80 credits each (default 1)")
    ap.add_argument("--out", help="Output folder (default: the folder of --tasks, else runs/ai-shopper-test/<brand>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    tasks = read_tasks(args)
    if not tasks:
        ap.error("No tasks. Pass --tasks tasks.txt (from readiness.py) or -t \"Find me a CRM under $50 per seat\".")
    modes = [x.strip() for x in args.modes.split(",") if x.strip()]
    bad = [x for x in modes if x not in m.COST]
    if bad:
        ap.error(f"Unknown mode(s): {', '.join(bad)}. Valid: {', '.join(m.COST)}")
    out = args.out or (os.path.dirname(os.path.abspath(args.tasks)) if args.tasks else
                       os.path.join("runs", SKILL, m.slugify(args.brand)))
    os.makedirs(out, exist_ok=True)
    rpath = args.readiness or os.path.join(out, "readiness.json")
    readiness = None
    if os.path.exists(rpath):
        with open(rpath, encoding="utf-8") as f:
            readiness = json.load(f)
    domain = m.host(args.domain) if args.domain else (m.host(readiness.get("site", "")) if readiness else "")
    comps = [c.strip() for c in args.competitor if c.strip()]
    args.competitor_names = comps

    calls = build_calls(tasks, args.brand, comps, args.live_tasks, modes, args.ask_tasks)
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return 0
    rows = analyse(results, args.brand, domain, comps)
    unrun = calls[len(results):]
    path = os.path.join(out, "shortlist.md")
    v, hits, n, winners, pf = write_report(path, rows, args, domain, readiness, tasks, unrun)
    write_csv(os.path.join(out, "shortlist.csv"), rows)
    m.save_json(os.path.join(out, "shortlist.json"), {
        "skill": SKILL, "brand": args.brand, "domain": domain, "competitors": comps, "region": args.region,
        "date": datetime.date.today().isoformat(), "verdict": v, "shortlisted": hits, "answers": n,
        "knocked_out_by": winners, "likely_causes": [{"check": c, "status": s, "cause": t}
                                                     for c, s, t in likely_causes(readiness, tasks)],
        "price_check": pf, "rows": rows, "not_run": [c["query"] for c in unrun]})
    print(f"Verdict: {v} ({args.brand} shortlisted in {hits} of {n} answers).")
    print(f"Report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
