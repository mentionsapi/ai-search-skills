#!/usr/bin/env python3
"""
recon.py - who do Google's AI Overview, AI Mode and ChatGPT cite for your money question right now?

Runs one MentionsAPI check per surface (Google AI Overview 15 + Google AI Mode 35 + ChatGPT 35 = 85
credits), lists what each cites, whether you're cited, and the pages ChatGPT found while searching but
didn't cite (if yours is one of them, you're close). Saves baseline.json with a timestamp for recheck.py,
picks the most-cited competitor page and prints the compare_pages.py command to run next.

Requires a MentionsAPI key (new accounts get 300 free credits, no card):
  export MENTIONSAPI_KEY=lvk_live_...

Usage:
  python3 recon.py --question "how do I stop my dog pulling on the leash" --domain example.com --dry-run
  python3 recon.py --question "..." --domain example.com --page https://example.com/leash-guide

Writes to --out (default runs/citation-heist/<question-slug>): report.md, baseline.json, citations.csv.
"""
import argparse
import csv
import datetime
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "citation-heist"
MODES = ("ai_overview", "ai_mode", "chatgpt_live")
MODE_SLOT = {"ai_overview": "ai_overview", "ai_mode": "ai_mode", "chatgpt_live": "chatgpt"}
SLOT_ORDER = ("ai_overview", "ai_mode", "chatgpt")
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com", "tiktok.com")


def build_calls(question, brand):
    return [m.make_call(question, brand, mode, tag=SKILL) for mode in MODES]


def norm_url(url):
    """Comparable form: host without www, path without trailing slash, no query or fragment."""
    u = (url or "").split("#")[0].split("?")[0]
    path = re.sub(r"^https?://[^/]+", "", u).rstrip("/")
    return m.host(u) + path


def summarise(results, domain):
    """{slot: surface summary} for the three surfaces, including failed ones."""
    out = {}
    for call, resp in results:
        slot_name = MODE_SLOT.get(call["mode"], call["mode"])
        base = {"label": m.SLOT_LABEL.get(slot_name, slot_name), "mode": call["mode"], "status": "failed",
                "error": None, "citations": [], "cited_you": False, "your_urls": [], "mentioned": False,
                "rank": None, "retrieved_not_cited": [], "yours_retrieved_not_cited": []}
        slots = dict(m.slots(resp)) if not resp.get("_error") else {}
        slot = slots.get(slot_name) or (next(iter(slots.values())) if slots else None)
        if slot is None:
            errs = m.slot_errors(resp)
            base["error"] = resp.get("_error") or errs.get(slot_name) or next(iter(errs.values()), None) or "no answer"
            out[slot_name] = base
            continue
        cites = [{"url": c["url"], "title": c.get("title") or ""} for c in m.citations(slot)]
        yours = [c["url"] for c in cites if m.same_site(c["url"], domain)]
        cited_norm = {norm_url(c["url"]) for c in cites}
        not_cited = [{"url": r["url"], "title": r.get("title") or "", "domain": r.get("domain") or m.host(r["url"])}
                     for r in m.retrieved(slot)
                     if not r.get("cited") and norm_url(r["url"]) not in cited_norm]
        out[slot_name] = dict(
            base, status="no_ai_answer" if slot.get("surface_present") is False else "answered",
            citations=cites, cited_you=bool(yours), your_urls=yours, mentioned=bool(slot.get("mentioned")),
            rank=slot.get("rank"), retrieved_not_cited=not_cited,
            yours_retrieved_not_cited=[r["url"] for r in not_cited if m.same_site(r["url"], domain)])
    return out


def fill_missing(surfaces):
    """Surfaces the run never reached (out of credits mid-run) are recorded as not checked."""
    for mode in MODES:
        name = MODE_SLOT[mode]
        if name not in surfaces:
            surfaces[name] = {"label": m.SLOT_LABEL[name], "mode": mode, "status": "failed",
                              "error": "not checked (run stopped early)", "citations": [], "cited_you": False,
                              "your_urls": [], "mentioned": False, "rank": None, "retrieved_not_cited": [],
                              "yours_retrieved_not_cited": []}
    return surfaces


def top_competitor(surfaces, domain):
    """Most-cited non-you, non-video page across surfaces (AI Overview breaks ties, then position)."""
    tally = {}
    for si, name in enumerate(SLOT_ORDER):
        s = surfaces.get(name)
        if not s:
            continue
        seen = set()
        for pos, c in enumerate(s["citations"]):
            key = norm_url(c["url"])
            h = m.host(c["url"])
            if key in seen or m.same_site(c["url"], domain) or any(h == v or h.endswith("." + v) for v in VIDEO_HOSTS):
                continue
            seen.add(key)
            t = tally.setdefault(key, {"url": c["url"].split("#")[0], "title": c["title"], "surfaces": [],
                                       "best": (si, pos)})
            t["surfaces"].append(s["label"])
            t["best"] = min(t["best"], (si, pos))
    if not tally:
        return None
    best = sorted(tally.values(), key=lambda t: (-len(t["surfaces"]), t["best"]))[0]
    return {"url": best["url"], "title": best["title"], "surfaces": best["surfaces"]}


def pick_page(surfaces, given=None):
    if given:
        return given
    for name in SLOT_ORDER:
        s = surfaces.get(name) or {}
        if s.get("your_urls"):
            return s["your_urls"][0]
        if s.get("yours_retrieved_not_cited"):
            return s["yours_retrieved_not_cited"][0]
    return None


def headline(surfaces):
    answered = [s for s in surfaces.values() if s["status"] == "answered"]
    cited = [s["label"] for s in answered if s["cited_you"]]
    close = [s["label"] for s in answered if s["yours_retrieved_not_cited"] and not s["cited_you"]]
    if not answered:
        return "No surface returned an AI answer this run; nothing to compare yet."
    if cited:
        text = f"You're cited on {len(cited)} of {len(answered)} surfaces ({', '.join(cited)})."
    else:
        text = f"You're not cited on any of the {len(answered)} surfaces that answered."
    if close:
        text += f" {close[0]} found your page while searching but didn't cite it: you're close."
    return text


def snapshot(question, domain, brand, region, surfaces, now=None, page=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return {"question": question, "domain": domain, "brand": brand, "region": region,
            "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "modes": list(MODES), "surfaces": surfaces,
            "top_competitor_url": (top_competitor(surfaces, domain) or {}).get("url"), "page": page}


def surface_lines(s):
    L = [f"### {s['label']}", ""]
    if s["status"] == "failed":
        return L + [f"No answer captured ({s['error']}). Not counted as cited or not cited; refunded.", ""]
    if s["status"] == "no_ai_answer":
        return L + ["Google showed no AI answer for this question.", ""]
    you = "**yes**: " + ", ".join(s["your_urls"]) if s["cited_you"] else "no"
    L.append(f"Cites {len(s['citations'])} page(s). You cited: {you}."
             + (" Your brand is named in the answer." if s["mentioned"] else ""))
    L.append("")
    L += [f"{i}. {c['url']}" + (f" ({c['title'][:80]})" if c["title"] else "") for i, c in enumerate(s["citations"], 1)]
    if s["retrieved_not_cited"]:
        L += ["", "Found while searching but not cited:", ""]
        for r in s["retrieved_not_cited"][:12]:
            mark = " **(yours: you're close)**" if r["url"] in s["yours_retrieved_not_cited"] else ""
            L.append(f"- {r['url']}{mark}")
    return L + [""]


def write_outputs(base, out, script_dir):
    os.makedirs(out, exist_ok=True)
    surfaces, domain, question = base["surfaces"], base["domain"], base["question"]
    path_baseline = os.path.join(out, "baseline.json")
    m.save_json(path_baseline, base)
    with open(os.path.join(out, "citations.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["surface", "position", "url", "domain", "title", "cited", "yours"])
        for name in SLOT_ORDER:
            s = surfaces.get(name)
            if not s:
                continue
            for i, c in enumerate(s["citations"], 1):
                w.writerow([s["label"], i, c["url"], m.host(c["url"]), c["title"], "yes",
                            "yes" if m.same_site(c["url"], domain) else "no"])
            for r in s["retrieved_not_cited"]:
                w.writerow([s["label"], "", r["url"], r["domain"], r["title"], "no",
                            "yes" if m.same_site(r["url"], domain) else "no"])
    comp = top_competitor(surfaces, domain)
    page = base.get("page")
    L = [f"# Citation recon: \"{question}\"", "", f"**{headline(surfaces)}**", "",
         f"Checked {base['created_at']} · region `{base['region']}` · domain `{domain}`", ""]
    L += ["## What each surface cites", ""]
    for name in SLOT_ORDER:
        if name in surfaces:
            L += surface_lines(surfaces[name])
    L += ["## The page to beat", ""]
    cmd_compare = None
    if comp:
        L.append(f"{comp['url']}" + (f" (\"{comp['title'][:80]}\")" if comp["title"] else "")
                 + f", cited on {len(comp['surfaces'])} of 3 surfaces: {', '.join(comp['surfaces'])}.")
        cmd_compare = (f"python3 {shlex.quote(os.path.join(script_dir, 'compare_pages.py'))} "
                       f"--baseline {shlex.quote(os.path.abspath(path_baseline))} "
                       f"--page {shlex.quote(page or 'https://' + domain + '/your-page')}")
        L += ["", "Next, compare your page with it (free):", "", "```bash", cmd_compare, "```"]
        if not page:
            L.append("Replace the --page URL with the page you want cited for this question.")
    else:
        L.append("No competitor page was cited (or every surface failed). Re-run later, or pick the page "
                 "you see cited in Google yourself and run compare_pages.py with --cited.")
    L += ["", "## Then re-check", "",
          "Publish the changes from the brief, wait at least 7 days, then re-check the same three surfaces "
          "(85 credits). AI answers vary from run to run, so treat one re-check as a signal and re-check "
          "twice before calling it.", "", "```bash",
          f"python3 {shlex.quote(os.path.join(script_dir, 'recheck.py'))} --baseline "
          f"{shlex.quote(os.path.abspath(path_baseline))}", "```", "",
          "## What this measured", "",
          "- One snapshot per surface at the time above. Answers differ between runs, regions and users.",
          "- \"Found but not cited\" comes from ChatGPT's search step; Google surfaces don't expose it.",
          "- A failed surface means no answer was captured; it is refunded and not counted either way."]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path, cmd_compare


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--question", required=True, help="Your money question, as people ask it")
    ap.add_argument("--domain", required=True, help="Your domain, e.g. example.com")
    ap.add_argument("--page", help="Your page that should be cited (saved in the baseline)")
    ap.add_argument("--brand", help="Your brand name as people write it (default: from the domain)")
    ap.add_argument("--out", help="Output folder (default runs/citation-heist/<question-slug>)")
    m.add_api_args(ap)
    args = ap.parse_args()
    domain = m.host(args.domain)
    brand = args.brand or domain.split(".")[0]
    out = args.out or os.path.join("runs", SKILL, m.slugify(args.question))
    results = m.run_plan(build_calls(args.question, brand), args, SKILL, out)
    if results is None:
        return
    surfaces = fill_missing(summarise(results, domain))
    base = snapshot(args.question, domain, brand, args.region, surfaces, page=pick_page(surfaces, args.page))
    path, cmd = write_outputs(base, out, os.path.dirname(os.path.abspath(__file__)))
    m.eprint(f"[{SKILL}] {headline(surfaces)}")
    if cmd:
        m.eprint(f"[{SKILL}] Next (free): {cmd}")
    print(path)


if __name__ == "__main__":
    main()
