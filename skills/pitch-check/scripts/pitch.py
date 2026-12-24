#!/usr/bin/env python3
"""The one-page pitch: where a prospect stands in AI answers next to the competitors it names.

Asks up to three buyer questions once on six AI engines (ChatGPT, Gemini, Perplexity, Google AI
Overview, Google AI Mode, Microsoft Copilot) for the prospect and for each competitor, through
MentionsAPI, and writes pitch.html (one page, print-ready), pitch.md and pitch.json. The page leads
with the gap ("Acme Roofing is named in 4 of 18 AI answers; Globex Roofing in 13"), then
the engine-by-engine head-to-head, the questions where the prospect is missing and who is named
there, and the pages those answers cite. The page carries no tool name; --agency puts
"Prepared by <name>" on it.

The default run is a preview: question 1 for the prospect only, one check, 165 credits, which fits
the 300 free credits of a new account. --full asks every question for every brand.

Cost: 165 credits per question per brand. 3 questions and 2 competitors = 9 checks = 1,485 credits.
--dry-run prints the exact cost and spends nothing.

Examples:
  pitch.py --prospect "Acme Roofing" -q "who is the best roofer for storm damage repair in Tulsa" --dry-run
  pitch.py --prospect "Acme Roofing" --domain acmeroofing.example --questions questions.txt \\
      --competitor "Globex Roofing" --competitor "Initech Exteriors"
  pitch.py --prospect "Acme Roofing" --domain acmeroofing.example --questions questions.txt \\
      --competitor "Globex Roofing" --competitor "Initech Exteriors" \\
      --agency "Northwind SEO" --full --max-credits 1485
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _agency as a  # noqa: E402
import _mentionsapi as m  # noqa: E402

SKILL = "pitch-check"
MAX_QUESTIONS = 3
MAX_COMPETITORS = 3
SIX = [slot for slot, _ in a.ENGINES]
LABEL = dict(a.ENGINES)


def plan(questions, brands):
    """One six-engine check per question for each brand. brands[0] is the prospect."""
    calls = []
    for i, q in enumerate(questions):
        for b, name in enumerate(brands):
            call = m.make_call(q, name, a.MODE, tag=SKILL)
            call.update({"_q": i, "_b": b, "_for": name})
            calls.append(call)
    return calls


def describe(n_questions, n_competitors):
    bits = [a.plural(n_questions, "question")] + (
        [a.plural(n_competitors, "competitor")] if n_competitors else [])
    return "pitch (" + ", ".join(bits) + ")"


# ─── analysis ─────────────────────────────────────────────────────────────────

def page(p):
    return {"url": p["url"], "title": p["title"], "domain": p["domain"], "answers": p["n"]}


def analyse(questions, total_questions, results, cfg):
    by = {(c["_q"], c["_b"]): r for c, r in results}
    names = cfg["brands"]
    prospect = names[0]
    grid = [[a.cells(by.get((i, b))) for i in range(len(questions))] for b in range(len(names))]

    brands = []
    for b, name in enumerate(names):
        rows = grid[b]
        brands.append({"name": name, "role": "prospect" if b == 0 else "competitor",
                       "headline": a.tally([c for r in rows for c in r.values()]),
                       "engines": {s: a.tally([r[s] for r in rows]) for s in SIX}})

    rows = []
    for i, q in enumerate(questions):
        cells = grid[0][i]
        left_out = [s for s in SIX if cells[s]["state"] == "absent"]
        told = [s for s in a.ENTITY_ENGINES if s in left_out]
        there = [n for n, _ in a.others_named([cells[s] for s in told], prospect, cfg["domain"])]
        rows.append(dict({
            "question": q, "cells": cells,
            "missing_on": [LABEL[s] for s in left_out],
            "named_there": {"engines": [LABEL[s] for s in told] if there else [], "brands": there[:5]},
            "by_brand": [dict({"name": names[b]}, **a.tally(grid[b][i].values())) for b in range(len(names))],
        }, **a.tally(cells.values())))

    states = [a.tally(grid[b][i].values()) for b in range(len(names)) for i in range(len(questions))]
    checks = {"planned": len(states),
              "not_run": sum(1 for t in states if t["not_run"] and not t["answered"]),
              "running": sum(1 for t in states if t["running"] and not t["answered"])}
    mine = [c for r in grid[0] for c in r.values()]
    src = a.source_counts(mine, cfg["domain"])
    behind = a.source_counts([c for c in mine if c["state"] == "absent"], cfg["domain"])
    headline = brands[0]["headline"]
    data = {
        "tool": SKILL, "tool_version": m.CLIENT_VERSION, "data_source": "MentionsAPI",
        "date": cfg["date"], "region": cfg["region"], "prospect": prospect, "domain": cfg["domain"],
        "agency": cfg["agency"], "preview": cfg["preview"], "preview_note": cfg["preview_note"],
        "questions_total": total_questions, "questions_asked": len(questions),
        "checks": checks, "complete": not (checks["not_run"] or checks["running"]),
        "engines": [{"id": s, "label": lab} for s, lab in a.ENGINES],
        "brands": brands,
        "questions": rows,
        "sources": {
            "answers_with_sources": src["with_sources"],
            "own_site_answers": src["own"] if cfg["domain"] else None,
            "answers_that_leave_it_out_with_sources": behind["with_sources"],
            "pages": [page(p) for p in behind["pages"][:5]],
        },
        "method": [
            f"Asked on {cfg['date']}, region {cfg['region'].upper()}. Each question was put once to "
            f"{a.join(label for _, label in a.ENGINES)}"
            + (", separately for each brand, so two brands' numbers come from separate answers to the same "
               "question." if len(names) > 1 else "."),
            "One sample per engine. AI answers change between days, places and people, so this is a snapshot "
            "of one day. It is not a forecast and it promises no result.",
            "\"Named\" means the answer mentioned the brand by name. An engine that could not be read is "
            "\"no answer captured\": it is left out of every total and never counted as \"not named\".",
            "Brands \"named there\" come from ChatGPT only, the one engine that reports which brands an "
            "answer names.",
            a.method_lines(cfg["date"], cfg["region"], a.ENGINES, prospect)[-1],
        ],
    }
    data["headline"] = dict(headline, text=headline_text(data), detail=headline_detail(data))
    return data


# ─── wording shared by the Markdown and HTML pages ────────────────────────────

def rivals(d):
    """Competitors that have at least one captured answer, most-named first."""
    got = [b for b in d["brands"][1:] if b["headline"]["answered"]]
    return sorted(got, key=lambda b: -b["headline"]["named"])


def headline_parts(d):
    """(prospect, "4 of 18", rest) where rest is "; Globex Roofing in 13." or "."."""
    p = d["brands"][0]
    top = rivals(d)[:1]
    rest = "."
    if top:
        t = top[0]["headline"]
        same = t["answered"] == p["headline"]["answered"]
        rest = f"; {top[0]['name']} in {t['named'] if same else a.of(t)}."
    return p["name"], a.of(p["headline"]), rest


def headline_text(d):
    name, count, rest = headline_parts(d)
    return f"{name} is named in {count} AI answers{rest}"


def headline_detail(d):
    n, t = d["questions_asked"], d["brands"][0]["headline"]
    several = len(d["brands"]) > 1
    text = (f"{a.plural(n, 'question')}, {'each ' if n != 1 else ''}asked once on six AI engines"
            + (" for each brand." if several else "."))
    others = [f"{b['name']} is named in {a.of(b['headline'])}" for b in rivals(d)[1:]]
    if others:
        text += " " + a.join(others) + "."
    note = a.missing_note(t)
    if note:
        text += " " + (note.replace("Not in the totals:", f"Not in {d['prospect']}'s total:") if several else note)
    return text


def preview_note(prospect, n_questions, competitors):
    covers = []
    if n_questions > 1:
        covers.append("covers both questions" if n_questions == 2 else f"covers all {n_questions} questions")
    if competitors:
        covers.append(f"adds the head-to-head with {a.join(competitors)}")
    first = f"Preview: question 1 of {n_questions}" if n_questions > 1 else "Preview"
    return f"{first}, {prospect} only. The full pitch {' and '.join(covers)}."


def short(t):
    return f"{t['named']}/{t['answered']}" if t["answered"] else "-"


def count(t):
    if t["answered"]:
        return a.of(t)
    return "still running" if t["running"] else "not run" if t["not_run"] else "no answer captured"


def missing_lines(d):
    """One line per question where an engine that answered left the prospect out."""
    out = []
    for r in d["questions"]:
        if not r["missing_on"]:
            continue
        if not r["named"]:
            where = (f"not named by any of the {a.plural(r['answered'], 'engine')} that answered"
                     if r["answered"] > 1 else "not named by the one engine that answered")
        else:
            where = f"not named by {a.join(r['missing_on'], last='or')}"
        there = r["named_there"]
        tail = (f" {a.join(there['engines'])} named {a.join(there['brands'])} there."
                if there["brands"] else "")
        out.append((r["question"], f"{where}.{tail}"))
    return out


def everywhere_text(d):
    return f"{d['prospect']} was named by every engine that answered, on every question asked."


def own_site_text(d):
    s = d["sources"]
    if s["own_site_answers"] is None:
        return "No site was given for the prospect, so whether the answers cite it was not checked."
    return (f"{d['prospect']}'s own site ({d['domain']}) is cited in {s['own_site_answers']} of the "
            f"{a.plural(s['answers_with_sources'], 'answer')} that showed sources.")


def incomplete_text(d):
    c = d["checks"]
    bits = ([f"{a.plural(c['not_run'], 'check was', 'checks were')} not run"] if c["not_run"] else []) + (
        [f"{a.plural(c['running'], 'check')} had not finished"] if c["running"] else [])
    return (f"This page is incomplete: of {a.plural(c['planned'], 'check')}, " + a.join(bits)
            + ". Run the same command again to fill them in.")


CELL_NOTE = "Each cell: questions where the engine named the brand, out of the questions it answered."
PAGES_NOTE = ("These are the pages those answers drew on: the places to earn a mention or get a fact "
              "corrected.")


# ─── pitch.md ─────────────────────────────────────────────────────────────────

def render_md(d):
    prospect, engines, brands = d["prospect"], d["engines"], d["brands"]
    L = [f"# AI search snapshot: {a.md(prospect)}", ""]
    meta = ([f"Prepared by {a.md(d['agency'])}"] if d["agency"] else []) + [d["date"], f"Region {d['region'].upper()}"]
    L += [" · ".join(meta), ""]
    if d["preview"]:
        L += [f"> **{a.md(d['preview_note'])}**", ""]
    if not d["complete"]:
        L += [f"> {a.md(incomplete_text(d))}", ""]
    L += ["## Headline", "", f"**{a.md(d['headline']['text'])}**", "", a.md(d["headline"]["detail"]), ""]

    L += ["## Engine by engine", ""]
    L += [a.md_table(["Brand", "Named in"] + [e["label"] for e in engines],
                     [[b["name"], (a.of(b["headline"]) + " answers") if b["headline"]["answered"] else count(b["headline"])]
                      + [short(b["engines"][e["id"]]) for e in engines] for b in brands]), ""]
    L += [CELL_NOTE, ""]

    L += ["## Question by question", ""]
    L += [a.md_table(["Question"] + [b["name"] for b in brands],
                     [[r["question"]] + [count(x) for x in r["by_brand"]] for r in d["questions"]]), ""]
    L += ["Engines that named the brand, out of the engines that answered.", ""]

    L += [f"## Where {a.md(prospect)} is missing", ""]
    lines = missing_lines(d)
    L += ([f"- \"{a.md(q)}\": {a.md(text)}" for q, text in lines] or [a.md(everywhere_text(d))]) + [""]

    L += ["## Pages behind those answers", "", a.md(own_site_text(d)), ""]
    pages = d["sources"]["pages"]
    if pages:
        L += [f"Most-cited pages in the answers that leave {a.md(prospect)} out:", ""]
        L += [f"{i}. {a.md_link(p['title'] or p['url'], p['url'])} ({a.plural(p['answers'], 'answer')})"
              for i, p in enumerate(pages, 1)]
        L += ["", PAGES_NOTE, ""]
    elif lines:
        L += [f"The answers that leave {a.md(prospect)} out showed no sources.", ""]

    L += ["## Method and limits", ""] + [f"- {a.md(x)}" for x in d["method"]] + [""]
    return "\n".join(L)


# ─── pitch.html ───────────────────────────────────────────────────────────────

def render_html(d):
    prospect, engines, brands = d["prospect"], d["engines"], d["brands"]
    B = [a.page_header("AI search snapshot", prospect, d["agency"], d["date"], d["region"])]
    if d["preview"]:
        B.append(a.tag("p", d["preview_note"], class_="preview"))
    if not d["complete"]:
        B.append(a.tag("p", incomplete_text(d), class_="preview"))
    name, counted, rest = headline_parts(d)
    B.append(a.tag("div", a.tag("p", name, " is named in ", a.tag("b", counted), " AI answers" + rest, class_="big"),
                   a.tag("p", d["headline"]["detail"]), class_="headline"))

    B.append(a.section("Engine by engine", a.table(
        ["Brand", "Named in"] + [e["label"] for e in engines],
        [[b["name"], (a.of(b["headline"]) + " answers").replace(" ", "\u00a0") if b["headline"]["answered"]
          else count(b["headline"])]
         + [short(b["engines"][e["id"]]).replace("-", "\u2013") for e in engines] for b in brands], cls="grid"),
        note=CELL_NOTE))

    B.append(a.section("Question by question", a.table(
        ["Question"] + [b["name"] for b in brands],
        [[r["question"]] + [count(x) for x in r["by_brand"]] for r in d["questions"]], cls="grid"),
        note="Engines that named the brand, out of the engines that answered."))

    lines = missing_lines(d)
    B.append(a.section(f"Where {prospect} is missing", a.bullets(
        [a.tag("span", a.tag("span", f"\u201c{q}\u201d", class_="q"), f": {text}") for q, text in lines])
        if lines else a.tag("p", everywhere_text(d))))

    parts = [a.tag("p", own_site_text(d))]
    pages = d["sources"]["pages"]
    if pages:
        parts.append(a.tag("h3", f"Most-cited pages in the answers that leave {prospect} out"))
        parts.append(a.tag("ol", *[a.tag("li", a.link(p["title"] or p["url"], p["url"]),
                                         f" ({a.plural(p['answers'], 'answer')})") for p in pages]))
        parts.append(a.tag("p", PAGES_NOTE, class_="note"))
    elif lines:
        parts.append(a.tag("p", f"The answers that leave {prospect} out showed no sources."))
    B.append(a.section("Pages behind those answers", *parts))

    B.append(a.section("Method and limits", a.bullets(d["method"], cls="method")))
    B.append(a.page_footer(d["agency"], d["date"]))
    return a.page(f"AI search snapshot: {prospect}", B, one_page=True)


# ─── main ─────────────────────────────────────────────────────────────────────

def fail(msg):
    m.eprint(f"[{SKILL}] {msg}")
    sys.exit(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prospect", required=True, metavar="BRAND", help="The prospect's brand name")
    ap.add_argument("--domain", default="", help="The prospect's site, to see whether the answers cite it")
    ap.add_argument("-q", "--question", action="append", default=[], metavar="TEXT",
                    help=f"A buyer question (repeatable, up to {MAX_QUESTIONS})")
    ap.add_argument("--questions", metavar="FILE", help="Text file with one buyer question per line")
    ap.add_argument("--competitor", action="append", default=[], metavar="NAME",
                    help="A competitor to put next to the prospect, +165 credits per question "
                         f"(repeatable, up to {MAX_COMPETITORS}; full run only)")
    ap.add_argument("--agency", default="", help="Puts \"Prepared by <name>\" on the page")
    ap.add_argument("--full", action="store_true",
                    help="Ask every question for every brand. Without it only question 1 is asked, for the "
                         "prospect (the preview)")
    ap.add_argument("--out", metavar="DIR",
                    help="Folder that keeps this prospect's pitches; each run gets a dated folder inside "
                         "(default runs/pitch-check/<prospect>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    prospect = a.clean_name(args.prospect)
    if not prospect:
        fail("--prospect is empty.")
    try:
        from_file = a.read_questions(args.questions) if args.questions else []
    except OSError as e:
        fail(f"Can't read {args.questions}: {e.strerror or e}.")
    questions = a.clean_questions(from_file + args.question)
    if not questions:
        fail("Give at least one buyer question: -q \"...\" or --questions FILE (one per line).")
    if len(questions) > MAX_QUESTIONS:
        fail(f"A pitch takes up to {MAX_QUESTIONS} questions; you gave {len(questions)}. Keep the ones this "
             "prospect's buyers ask most. For a longer list, use the ai-visibility-report skill.")
    for i, q in enumerate(questions, 1):
        for problem in a.question_problems(q):
            fail(f"Question {i} {problem}.")
        for note in a.question_notes(q, prospect):
            m.eprint(f"[{SKILL}] Note: question {i} {note}.")
    competitors = []
    for name in args.competitor:
        name = a.clean_name(name)
        if name and a.brand_key(name) != a.brand_key(prospect) and a.brand_key(name) not in map(a.brand_key, competitors):
            competitors.append(name)
    if len(competitors) > MAX_COMPETITORS:
        fail(f"Up to {MAX_COMPETITORS} competitors; you gave {len(competitors)}.")
    region = a.region_code(args.region)
    if not region:
        fail(f"--region {args.region!r} is not a two-letter country code (us, gb, de, ...).")
    args.region = region

    root = args.out or os.path.join("runs", SKILL, m.slugify(prospect))
    out, date = a.run_folder(root, a.today(), SKILL)
    full_calls = plan(questions, [prospect] + competitors)
    preview = not args.full and len(full_calls) > 1
    if preview:
        asked, brands = questions[:1], [prospect]
        first = f"question 1 of {len(questions)}" if len(questions) > 1 else "the question"
        m.eprint(f"[{SKILL}] Preview (the default run): {first} for {prospect} only, on six AI engines, one "
                 "check. --full runs the whole pitch.")
    else:
        asked, brands = questions, [prospect] + competitors
    calls = plan(asked, brands)

    results = m.run_plan_background(calls, args, SKILL, out)
    what = describe(len(questions), len(competitors))
    if results is None:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=preview)
        return 0

    cfg = {"brands": brands, "domain": m.host(args.domain), "agency": a.clean_name(args.agency, 120),
           "region": args.region, "date": date, "preview": preview,
           "preview_note": preview_note(prospect, len(questions), competitors) if preview else ""}
    data = analyse(asked, len(questions), results, cfg)
    a.explain_stops(SKILL, results)
    t = data["brands"][0]["headline"]
    if not t["answered"]:
        m.eprint(f"[{SKILL}] No answer was captured for {prospect}, so no pitch was written. "
                 + ("Checks are still running: re-run the same command to collect them."
                    if t["running"] else "Nothing was charged for answers that did not arrive."))
        return 1

    a.write(os.path.join(out, "pitch.md"), render_md(data))
    a.write(os.path.join(out, "pitch.html"), render_html(data))
    m.save_json(os.path.join(out, "pitch.json"), data)

    scope = f"question 1 of {len(questions)}, {prospect} only" if len(questions) > 1 else f"{prospect} only"
    m.eprint(f"[{SKILL}] {data['headline']['text'].rstrip('.')}" + (f" (preview: {scope})." if preview else "."))
    m.eprint(f"[{SKILL}] Pitch: {os.path.join(out, 'pitch.html')} (also pitch.md, pitch.json)")
    if preview:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=True)
    print(os.path.join(out, "pitch.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
