#!/usr/bin/env python3
"""
default_stack.py - when a developer asks ChatGPT to add <category> to their app, which tool does it pick?

Runs your developer tasks (tasks.txt from docs_audit.py) through MentionsAPI:
  * live ChatGPT (chatgpt_live): the tools it names, in answer order, plus the pages it cited and the
    pages it found while searching but didn't cite;
  * the ChatGPT model API with web search (/v1/ask): the full answer text, so the install commands and
    imports in its code show which package it actually reached for.

Reports per task: the default pick, whether your product was named and at what position, and which
pages fed the answer. Writes default_stack.md, default_stack.csv and default_stack.json.

Needs MENTIONSAPI_KEY (new accounts get 300 free credits, no card). Without it, exits 2 with a signup link.

Usage:
  python3 default_stack.py --product Resend --tasks runs/ai-default-stack/resend/tasks.txt \\
      --competitor Postmark --competitor SendGrid --dry-run
  python3 default_stack.py --product Resend --domain resend.com -t "Add email to my Next.js app" ...

Default plan: 4 tasks x chatgpt_live (35) + 2 tasks x ChatGPT model API with web search (80) = 300 credits.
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
import stack_parse as sp  # noqa: E402

SKILL = "ai-default-stack"
SURFACE = {"live": "ChatGPT (live)", "ask": "ChatGPT model API + web search"}


# ─── names ────────────────────────────────────────────────────────────────────

def compact(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def same_name(a, b):
    """'Resend' == 'resend', 'Resend API' ~ 'Resend', 'Amazon SES' ~ 'Amazon Simple Email Service' (no)."""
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


def build_lexicon(product, competitors, pkg_map, extra=()):
    """[(alias, canonical, case_sensitive)]. Your product, competitors and seen names match any case;
    names from the package map match case-sensitively (so 'square' or 'loops' in prose don't count)."""
    lex = []
    for n in [product] + list(competitors) + list(extra):
        if n:
            lex.append((n, n, False))
    for prod in sorted(set(pkg_map.values())):
        base = re.sub(r"\s*\(.*?\)", "", prod).strip()
        lex.append((base, prod, True))
        inner = re.findall(r"\(([A-Za-z][\w. ]+)\)", prod)
        lex += [(i, prod, True) for i in inner if i.upper() != "SMTP"]
    return lex


def names_in_text(text, lexicon):
    """Canonical names in order of first appearance."""
    hits = []
    for alias, canon, cs in lexicon:
        rx = re.compile(r"(?<![\w-])" + re.escape(alias) + r"(?![\w-])", 0 if cs else re.I)
        mt = rx.search(text or "")
        if mt:
            hits.append((mt.start(), canon))
    out = []
    for _, canon in sorted(hits):
        if not any(same_name(canon, o) for o in out):
            out.append(canon)
    return out


# ─── code picks ───────────────────────────────────────────────────────────────

def code_picks(text, pkg_map, glue, names):
    """Products behind the packages installed or imported in the answer's code, in order.
    Returns [(product, package, basis)] where basis is 'install' or 'import'."""
    out, seen = [], set()
    for basis, pkgs in (("install", [p for _, ps, _ in sp.install_commands(text) for p in ps]),
                        ("import", [p for _, p in sp.imports(text)])):
        for pkg in pkgs:
            prod, how = sp.product_for(pkg, pkg_map, glue, names)
            if prod and compact(prod) not in seen:
                seen.add(compact(prod))
                out.append((prod, pkg, basis))
    return out


def other_packages(text, pkg_map, glue, names):
    pkgs = [p for _, ps, _ in sp.install_commands(text) for p in ps]
    return [p for p in dict.fromkeys(pkgs) if sp.product_for(p, pkg_map, glue, names)[0] is None
            and p not in glue]


# ─── analysis ─────────────────────────────────────────────────────────────────

def _cites(slot, domain):
    cites = [{"url": c["url"], "title": c.get("title", ""), "domain": m.host(c["url"])} for c in m.citations(slot)]
    retr = [{"url": r["url"], "title": r.get("title", ""), "domain": r.get("domain") or m.host(r["url"]),
             "cited": bool(r.get("cited"))} for r in m.retrieved(slot)]
    yours = bool(domain) and any(m.same_site(c["url"], domain) for c in cites)
    return cites, retr, yours


def analyse_live(task, resp, product, domain, lexicon):
    """Rows for one chatgpt_live response."""
    base = {"task": task, "surface": "live"}
    if resp.get("_error"):
        return [dict(base, error=resp["_error"])]
    rows = []
    for name, err in m.slot_errors(resp).items():
        rows.append(dict(base, error=str(err or "no answer")))
    for _, slot in m.slots(resp):
        named, source = m.entity_names(slot), "entities"
        cites, retr, yours = _cites(slot, domain)
        if not named:  # fall back to names in the excerpt and citation titles
            named = names_in_text(" ".join([m.answer_text(slot)] + [c["title"] for c in cites]), lexicon)
            source = "excerpt and citation titles (approximate)"
        pos = position(product, named)
        rows.append(dict(base, default=named[0] if named else None,
                         basis="first tool named" if named else "",
                         named=named, named_source=source,
                         product_named=bool(slot.get("mentioned")) or pos is not None,
                         product_position=pos, api_rank=slot.get("rank"),
                         context=(slot.get("context") or "")[:300], code=[], other_packages=[],
                         citations=cites, retrieved=retr, product_cited=yours,
                         fan_out=slot.get("fan_out") or [], error=None))
    if not rows:
        rows.append(dict(base, error="no answer captured"))
    return rows


def analyse_ask(task, resp, product, domain, lexicon, pkg_map, glue, names):
    base = {"task": task, "surface": "ask"}
    if resp.get("_error"):
        return [dict(base, error=resp["_error"])]
    rows = []
    for _, slot in m.slots(resp):
        text = m.answer_text(slot)
        if not text.strip():
            rows.append(dict(base, error="empty answer"))
            continue
        picks = code_picks(text, pkg_map, glue, names)
        named = names_in_text(text, lexicon)
        for prod, _, _ in picks:  # a package can name a tool the prose never spells out
            if not any(same_name(prod, n) for n in named):
                named.append(prod)
        if picks:
            default, basis = picks[0][0], f"{picks[0][2]} `{picks[0][1]}`"
        elif named:
            default, basis = named[0], "first tool named (no code)"
        else:
            default, basis = None, ""
        pos = position(product, named)
        cites, retr, yours = _cites(slot, domain)
        rows.append(dict(base, default=default, basis=basis, named=named, named_source="full answer text",
                         product_named=bool(slot.get("mentioned")) or pos is not None or m.mentions(text, product),
                         product_position=pos, api_rank=slot.get("rank"), context="",
                         code=[{"product": p, "package": k, "basis": b} for p, k, b in picks],
                         other_packages=other_packages(text, pkg_map, glue, names),
                         citations=cites, retrieved=retr, product_cited=yours, fan_out=[],
                         model=slot.get("model"), answer_excerpt=text[:600], error=None))
    if not rows:
        rows.append(dict(base, error="no answer captured"))
    return rows


def analyse(results, product, competitors, domain, pkg_map, glue):
    """results: [(call, response)]. Returns rows in call order."""
    seen_entities = []
    for call, resp in results:
        if call.get("mode") == "chatgpt_live" and not resp.get("_error"):
            for _, slot in m.slots(resp):
                seen_entities += [n for n in m.entity_names(slot) if n not in seen_entities]
    lexicon = build_lexicon(product, competitors, pkg_map, seen_entities)
    names = [product] + list(competitors) + seen_entities
    rows = []
    for call, resp in results:
        if call.get("endpoint") == "ask":
            rows += analyse_ask(call["query"], resp, product, domain, lexicon, pkg_map, glue, names)
        else:
            rows += analyse_live(call["query"], resp, product, domain, lexicon)
    return rows


def summarise(rows, product, domain):
    out = {}
    for surface in ("live", "ask"):
        ok = [r for r in rows if r["surface"] == surface and not r.get("error")]
        wins = Counter(r["default"] for r in ok if r.get("default"))
        yours = sum(1 for r in ok if r.get("default") and same_name(r["default"], product))
        out[surface] = {"answered": len(ok), "failed": sum(1 for r in rows if r["surface"] == surface and r.get("error")),
                        "product_default": yours, "product_named": sum(1 for r in ok if r["product_named"]),
                        "defaults": wins.most_common()}
    dom = Counter()
    for r in rows:
        for c in r.get("citations") or []:
            dom[c["domain"]] += 1
    near = Counter()
    for r in rows:
        for x in r.get("retrieved") or []:
            if not x["cited"]:
                near[x["url"]] += 1
    out["cited_domains"] = dom.most_common(15)
    out["found_not_cited"] = near.most_common(10)
    out["product_site_cited"] = sum(1 for r in rows if r.get("product_cited"))
    return out


def headline(summary, product, domain=""):
    parts = []
    lv = summary["live"]
    if lv["answered"]:
        rivals = [(n, c) for n, c in lv["defaults"] if not same_name(n, product)]
        s = (f"ChatGPT picked {product} as the default in {lv['product_default']} of {lv['answered']} "
             f"task{'s' if lv['answered'] != 1 else ''}")
        if rivals:
            s += "; " + ", ".join(f"{n} won {c}" for n, c in rivals[:3])
        parts.append(s + ".")
    ak = summary["ask"]
    if ak["answered"]:
        rivals = [(n, c) for n, c in ak["defaults"] if not same_name(n, product)]
        s = (f"In full answers from the ChatGPT model API with web search, {product} was the pick in "
             f"{ak['product_default']} of {ak['answered']}")
        if rivals:
            s += " (" + ", ".join(f"{n}: {c}" for n, c in rivals[:3]) + ")"
        parts.append(s + ".")
    if summary["cited_domains"]:
        parts.append("The pages behind those answers came most from: " +
                     ", ".join(f"{d} ({'yours, ' if domain and m.same_site(d, domain) else ''}{c})"
                               for d, c in summary["cited_domains"][:5]) + ".")
    return " ".join(parts) or "No answers were captured, so there is no result to report."


# ─── output ───────────────────────────────────────────────────────────────────

def write_csv(path, rows, product):
    cols = ["task", "surface", "default_pick", "pick_basis", f"{product}_named", f"{product}_position",
            "named_in_order", "your_site_cited", "citations", "found_not_cited", "error"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r["task"], SURFACE[r["surface"]], r.get("default") or "", r.get("basis") or "",
                        "" if r.get("error") else ("yes" if r.get("product_named") else "no"),
                        r.get("product_position") or "", " > ".join(r.get("named") or []),
                        "" if r.get("error") else ("yes" if r.get("product_cited") else "no"),
                        " ".join(c["url"] for c in r.get("citations") or []),
                        " ".join(x["url"] for x in r.get("retrieved") or [] if not x["cited"]),
                        r.get("error") or ""])


def write_report(path, rows, summary, args, product, domain, readiness, unrun):
    L = [f"# Which tool does ChatGPT pick? {product}", "", "**" + headline(summary, product, domain) + "**", ""]
    L += [f"- Product: {product}" + (f" ({domain})" if domain else ""),
          f"- Competitors tracked: {', '.join(args.competitor_names) or 'none'}",
          f"- Region: {args.region} · Date: {datetime.date.today().isoformat()}",
          f"- Answers captured: {summary['live']['answered']} live ChatGPT, {summary['ask']['answered']} ChatGPT "
          f"model API with web search", "",
          "AI answers vary from run to run and by account and location. Read this as a small sample of real "
          "answers, not a rate. Re-run later or add tasks before drawing firm conclusions.", ""]
    L += ["## Per task", "", f"| Task | Surface | Default pick | {product} named at | Your site cited |",
          "|---|---|---|---|---|"]
    for r in rows:
        if r.get("error"):
            L.append(f"| {r['task'][:80]} | {SURFACE[r['surface']]} | no answer captured | | |")
            continue
        pos = f"#{r['product_position']}" if r.get("product_position") else ("named" if r["product_named"] else "not named")
        L.append(f"| {r['task'][:80]} | {SURFACE[r['surface']]} | {r.get('default') or 'none'} | {pos} | "
                 f"{'yes' if r['product_cited'] else 'no'} |")
    L += ["", "\"Default pick\" for live ChatGPT is the first tool it named. For the model API it is the first "
          "package its code installs or imports (falling back to the first tool named when there is no code)."]
    L += ["", "## Task details", ""]
    for i, r in enumerate(rows, 1):
        L.append(f"### {i}. {r['task']} ({SURFACE[r['surface']]})")
        L.append("")
        if r.get("error"):
            L += [f"No answer captured ({r['error']}). Not counted as \"not named\".", ""]
            continue
        L.append(f"- Tools named, in order ({r['named_source']}): {' > '.join(r['named']) or 'none'}")
        L.append(f"- Default pick: {r.get('default') or 'none'}" + (f" ({r['basis']})" if r.get("basis") else ""))
        if r.get("code"):
            L.append("- Code uses: " + ", ".join(f"{c['product']} (`{c['package']}`, {c['basis']})" for c in r["code"]))
        if r.get("other_packages"):
            L.append("- Other packages installed: " + ", ".join(f"`{p}`" for p in r["other_packages"][:8]))
        L.append(f"- {product}: " + (f"named at #{r['product_position']}" if r.get("product_position")
                                     else ("named" if r["product_named"] else "not named")))
        if r.get("context"):
            L.append(f"- Excerpt: \"{' '.join(r['context'].split())[:240]}\"")
        if r.get("citations"):
            L.append("- Cited:")
            L += [f"  - {c['title'] or c['domain']}: {c['url']}" for c in r["citations"][:10]]
        nc = [x for x in r.get("retrieved") or [] if not x["cited"]]
        if nc:
            L.append("- Found while searching but not cited:")
            L += [f"  - {x['title'] or x['domain']}: {x['url']}" for x in nc[:8]]
        L.append("")
    L += ["## The pages behind the answers", ""]
    if summary["cited_domains"]:
        L += ["| Domain | Citations |", "|---|---|"]
        L += [f"| {d}{' (you)' if domain and m.same_site(d, domain) else ''} | {c} |"
              for d, c in summary["cited_domains"][:12]]
        L += ["", "Tutorials and comparison pages shape which tool gets picked. Open the top third-party pages: "
              f"check whether {product} is listed, described accurately and shown with a working code sample."]
    else:
        L += ["No citations were returned."]
    if summary["found_not_cited"]:
        L += ["", "Found while searching but not cited (the closest pages to earning a citation):", ""]
        L += [f"- {u}" for u, _ in summary["found_not_cited"][:8]]
    if readiness:
        bad = [f"{c['label']} ({c['status'].upper()})" for c in readiness.get("checks", {}).values()
               if c.get("status") in ("fail", "warn")]
        L += ["", "## Docs readiness (from docs_audit.py)", "",
              f"Agent-readiness score: {readiness.get('score')}/100."]
        if bad:
            L += ["Open issues that may make the product harder for an agent to pick or use (possible factors, not "
                  "proven causes): " + "; ".join(bad) + "."]
    if unrun:
        L += ["", "## Not run", "", "The run stopped early (out of credits or a bad key). These calls did not run:", ""]
        L += [f"- {SURFACE['ask' if c.get('endpoint') == 'ask' else 'live']}: {c['query']}" for c in unrun]
    L += ["", "## Not measured", "",
          "- Coding agents inside editors (Cursor, Copilot, Claude Code) and Claude, Gemini or Perplexity answers.",
          "- The ChatGPT model API with web search is close to, but not the same as, the ChatGPT app.",
          "- Package-to-product mapping uses `references/packages.md` plus your product and competitor names; "
          "unknown packages are listed but not attributed."]
    L.append(m.footer(SKILL))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


# ─── main ─────────────────────────────────────────────────────────────────────

def read_tasks(args):
    tasks = list(args.task)
    if args.tasks:
        with open(args.tasks, encoding="utf-8") as f:
            tasks += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    return list(dict.fromkeys(tasks))


def build_calls(tasks, product, competitors, live_n, ask_n, provider):
    calls = [m.make_call(t, product, "chatgpt_live", tag=f"live:{i}") for i, t in enumerate(tasks[:live_n], 1)]
    track = [product] + [c for c in competitors if c][:9]
    calls += [m.make_ask(t, providers=(provider,), web_search=True, track_brands=track, tag=f"ask:{i}")
              for i, t in enumerate(tasks[:ask_n], 1)]
    return calls


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--product", required=True, help="Your product name, e.g. Resend")
    ap.add_argument("--domain", help="Your domain, to spot citations of your own pages (default: from "
                                     "agent_readiness.json next to tasks.txt)")
    ap.add_argument("--tasks", help="File with one developer task per line (docs_audit.py writes tasks.txt)")
    ap.add_argument("-t", "--task", action="append", default=[], help="A developer task (repeatable)")
    ap.add_argument("--competitor", action="append", default=[], help="Competitor name, or Name=domain (repeatable)")
    ap.add_argument("--package", action="append", default=[], help="Extra package mapping pkg=Product (repeatable)")
    ap.add_argument("--live-tasks", type=int, default=4, help="Tasks to run in live ChatGPT (35 credits each)")
    ap.add_argument("--ask-tasks", type=int, default=2,
                    help="Tasks to run through the model API with web search, full text (about 80 credits each)")
    ap.add_argument("--ask-provider", default="openai", choices=m.ASK_PROVIDERS,
                    help="Model API for the full-text tasks (default openai = ChatGPT)")
    ap.add_argument("--out", help="Output folder (default: the folder of --tasks, else runs/ai-default-stack/<product>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    tasks = read_tasks(args)
    if not tasks:
        ap.error("No tasks. Pass --tasks tasks.txt (from docs_audit.py) or -t \"Add email to my Next.js app\".")
    out = args.out or (os.path.dirname(os.path.abspath(args.tasks)) if args.tasks else
                       os.path.join("runs", SKILL, m.slugify(args.product)))
    os.makedirs(out, exist_ok=True)
    readiness = None
    rpath = os.path.join(out, "agent_readiness.json")
    if os.path.exists(rpath):
        with open(rpath, encoding="utf-8") as f:
            readiness = json.load(f)
    domain = m.host(args.domain) if args.domain else (m.host(readiness.get("site", "")) if readiness else "")
    comps = [c.split("=", 1)[0].strip() for c in args.competitor if c.strip()]
    args.competitor_names = comps

    calls = build_calls(tasks, args.product, comps, args.live_tasks, args.ask_tasks, args.ask_provider)
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return 0
    pkg_map, glue = sp.load_package_map()
    for spec in args.package:
        k, _, v = spec.partition("=")
        if k and v:
            pkg_map[k.strip().lower()] = v.strip()
    rows = analyse(results, args.product, comps, domain, pkg_map, glue)
    summary = summarise(rows, args.product, domain)
    unrun = calls[len(results):]
    m.save_json(os.path.join(out, "default_stack.json"), {
        "skill": SKILL, "product": args.product, "domain": domain, "competitors": comps, "region": args.region,
        "date": datetime.date.today().isoformat(), "headline": headline(summary, args.product, domain),
        "summary": summary, "rows": rows, "not_run": [c["query"] for c in unrun]})
    write_csv(os.path.join(out, "default_stack.csv"), rows, args.product)
    path = os.path.join(out, "default_stack.md")
    write_report(path, rows, summary, args, args.product, domain, readiness, unrun)
    print(headline(summary, args.product, domain))
    print(f"Report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
