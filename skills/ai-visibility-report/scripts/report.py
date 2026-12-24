#!/usr/bin/env python3
"""The client report: where a brand shows up when buyers ask AI assistants.

Asks each buyer question once on six AI engines (ChatGPT, Gemini, Perplexity, Google AI Overview,
Google AI Mode, Microsoft Copilot) through MentionsAPI and writes a report a client can read:
report.html (one file, print-ready), report.md, report.json and report.csv. The client-facing files
carry no tool name; --agency puts "Prepared by <name>" on them.

The default run is a preview: question 1 only, one check, 165 credits, which fits the 300 free
credits of a new account. --full asks every question.

Cost: 165 credits per question (5 questions = 825, 10 = 1,650). --with-grok adds 35 per question.
Each --competitor adds 165 per question. --dry-run prints the exact cost and spends nothing.

Examples:
  report.py --brand "Acme CRM" --domain acmecrm.example --questions questions.txt --dry-run
  report.py --brand "Acme CRM" --domain acmecrm.example --questions questions.txt
  report.py --brand "Acme CRM" --domain acmecrm.example --questions questions.txt \\
      --agency "Northwind SEO" --full --max-credits 825
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _agency as a  # noqa: E402
import _mentionsapi as m  # noqa: E402

SKILL = "ai-visibility-report"
MAX_QUESTIONS = 25
MAX_COMPETITORS = 5
SIX = [slot for slot, _ in a.ENGINES]


# ─── the plan ─────────────────────────────────────────────────────────────────

def make(question, brand, mode, index, who, kind):
    call = m.make_call(question, brand, mode, tag=SKILL)
    call.update({"_q": index, "_who": who, "_kind": kind, "_for": brand})
    return call


def plan(questions, brand, competitors, grok):
    """One six-engine check per question for the brand, then Grok, then each competitor."""
    calls = []
    for i, q in enumerate(questions):
        calls.append(make(q, brand, a.MODE, i, "", "six"))
        if grok:
            calls.append(make(q, brand, "grok_live", i, "", "grok"))
        for name in competitors:
            calls.append(make(q, name, a.MODE, i, name, "six"))
    return calls


def describe(n_questions, competitors, grok):
    bits = [a.plural(n_questions, "question")]
    if grok:
        bits.append("with Grok")
    if competitors:
        bits.append(a.plural(len(competitors), "competitor"))
    return "report (" + ", ".join(bits) + ")"


# ─── analysis ─────────────────────────────────────────────────────────────────

def page(p):
    return {"url": p["url"], "title": p["title"], "domain": p["domain"], "answers": p["n"]}


def analyse(questions, total_questions, results, cfg):
    by = {(c["_q"], c["_who"], c["_kind"]): r for c, r in results}
    engines = list(a.ENGINES) + ([a.GROK] if cfg["grok"] else [])
    rows = []
    for i, q in enumerate(questions):
        row = a.cells(by.get((i, "", "six")))
        if cfg["grok"]:
            row["grok"] = a.cell(by.get((i, "", "grok")), "grok")
        t = a.tally(row.values())
        rows.append(dict({"question": q, "cells": row}, **t))
    every = [c for r in rows for c in r["cells"].values()]
    headline = a.tally(every)

    scoreboard = []
    for slot, label in engines:
        col = [r["cells"][slot] for r in rows]
        scoreboard.append(dict({"id": slot, "label": label,
                                "typical_position": a.typical_position(col)}, **a.tally(col)))

    entity_cells = [r["cells"][s] for r in rows for s in a.ENTITY_ENGINES if r["cells"][s]["state"] in a.ANSWERED]
    others = a.others_named(entity_cells, cfg["brand"], cfg["domain"])
    src = a.source_counts(every, cfg["domain"])
    left_out = a.source_counts([c for c in every if c["state"] == "absent"], cfg["domain"])

    competitors = []
    for name in cfg["competitors"]:
        comp_rows = [a.cells(by.get((i, name, "six"))) for i in range(len(questions))]
        competitors.append({
            "name": name,
            "headline": a.tally([c for r in comp_rows for c in r.values()]),
            "engines": {s: a.tally([r[s] for r in comp_rows]) for s in SIX},
        })
    six = {s: a.tally([r["cells"][s] for r in rows]) for s in SIX}
    head_to_head = {"headline": a.tally([r["cells"][s] for r in rows for s in SIX]), "engines": six}

    return {
        "tool": SKILL, "tool_version": m.CLIENT_VERSION, "data_source": "MentionsAPI",
        "date": cfg["date"], "region": cfg["region"], "client": cfg["client"], "brand": cfg["brand"],
        "domain": cfg["domain"], "agency": cfg["agency"],
        "preview": cfg["preview"], "preview_note": cfg["preview_note"],
        "questions_total": total_questions, "questions_asked": len(questions),
        "complete": headline["running"] + headline["not_run"] == 0,
        "engines": [{"id": s, "label": lab} for s, lab in engines],
        "headline": headline,
        "scoreboard": scoreboard,
        "questions": rows,
        "other_brands": {"answers": len(entity_cells),
                         "brands": [{"name": n, "answers": k} for n, k in others[:12]]},
        "sources": {
            "answers_with_sources": src["with_sources"],
            "own_site_answers": src["own"] if cfg["domain"] else None,
            "sites": [{"domain": d, "answers": n} for d, n in src["domains"][:10]],
            "pages": [page(p) for p in src["pages"][:8]],
        },
        "competitors": competitors,
        "head_to_head": head_to_head,
        "changes": None,
        "act": {
            "no_presence": [{"question": r["question"], "answered": r["answered"]}
                            for r in rows if r["answered"] and not r["named"]],
            "pages": [page(p) for p in left_out["pages"][:8]],
        },
        "method": a.method_lines(cfg["date"], cfg["region"], engines, cfg["brand"], extra=[
            "Other brands named come from ChatGPT only, the one engine that reports which brands an "
            "answer names. It does not list them for every answer.",
        ] + (["Each competitor was checked in its own run of the same questions, so two brands' "
              "results come from separate answers to the same question."] if cfg["competitors"] else [])),
    }


def load_previous(path):
    if os.path.isdir(path):
        path = os.path.join(path, "report.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("questions"), list) else None


def compare(data, prev):
    """What moved since an earlier report, on the answers both reports captured."""
    label = {e["id"]: e["label"] for e in data["engines"]}

    def states(report):
        out = {}
        for r in report.get("questions") or []:
            for slot, c in (r.get("cells") or {}).items():
                out[(m.norm(r.get("question")), slot)] = (c or {}).get("state")
        return out

    now, then = states(data), states(prev)
    text = {m.norm(r["question"]): r["question"] for r in data["questions"]}
    order = [(m.norm(r["question"]), e["id"]) for r in data["questions"] for e in data["engines"]]
    both = [k for k in order if now.get(k) in a.ANSWERED and then.get(k) in a.ANSWERED]
    gained = [k for k in both if now[k] == "named" and then[k] == "absent"]
    lost = [k for k in both if now[k] == "absent" and then[k] == "named"]
    before = {m.norm(r.get("question")) for r in prev.get("questions") or []}
    ph = prev.get("headline") or {}
    return {
        "previous_date": prev.get("date") or "",
        "previous_headline": {"named": ph.get("named"), "answered": ph.get("answered")},
        "previous_was_preview": bool(prev.get("preview")),
        "comparable": len(both),
        "named_now": sum(1 for k in both if now[k] == "named"),
        "named_then": sum(1 for k in both if then[k] == "named"),
        "gained": [{"question": text[q], "engine": label.get(s, s)} for q, s in gained],
        "lost": [{"question": text[q], "engine": label.get(s, s)} for q, s in lost],
        "new_questions": [r["question"] for r in data["questions"] if m.norm(r["question"]) not in before],
    }


# ─── wording shared by the Markdown and HTML reports ──────────────────────────

def headline_text(d):
    t = d["headline"]
    pct = a.share(t)
    return (f"{d['brand']} was named in {a.of(t)} AI answers" + (f" ({pct})" if pct else "") + ".")


def headline_detail(d):
    t = d["headline"]
    n = d["questions_asked"]
    asked = (f"{a.plural(n, 'question')}, {'each ' if n != 1 else ''}asked once on "
             f"{a.plural(len(d['engines']), 'AI engine')}. "
             f"{a.plural(t['answered'], 'answer was', 'answers were')} captured.")
    return (asked + " " + a.missing_note(t)).strip()


def preview_note(n_questions, extras):
    """The banner on a preview: what this file covers and what the full report adds."""
    if n_questions > 1:
        rest = "both questions" if n_questions == 2 else f"all {n_questions} questions"
        return (f"Preview: question 1 of {n_questions}. The full report covers {rest}"
                + (f" and adds {a.join(extras)}." if extras else "."))
    return f"Preview: the six-engine check only. The full report adds {a.join(extras)}."


def engine_notes(e):
    bits = []
    if e["failed"]:
        bits.append(f"{e['failed']} no answer captured")
    if e["no_answer"]:
        bits.append(f"{e['no_answer']} no AI answer shown")
    if e["running"]:
        bits.append(f"{e['running']} still running")
    if e["not_run"]:
        bits.append(f"{e['not_run']} not run")
    return ", ".join(bits)


def excerpts(d, limit=6):
    """One short excerpt per question: the answer that placed the brand highest."""
    label = {e["id"]: e["label"] for e in d["engines"]}
    out = []
    for r in d["questions"]:
        named = [(c["rank"] or 99, i, slot) for i, (slot, c) in enumerate(r["cells"].items())
                 if c["state"] == "named" and c["context"]]
        if named:
            slot = min(named)[2]
            out.append((r["question"], label.get(slot, slot), r["cells"][slot]["context"]))
    return out[:limit]


def named_in(t, unit="question"):
    if not t["answered"]:
        return "no answers captured"
    return f"{a.of(t)} {unit}{'s' if t['answered'] != 1 else ''}"


def change_lines(d):
    ch = d["changes"]
    if not ch:
        return []
    out = []
    if not ch["comparable"]:
        return [f"The report of {ch['previous_date']} shares no captured answers with this one, so there "
                "is nothing to compare yet."]
    diff = ch["named_now"] - ch["named_then"]
    word = "up from" if diff > 0 else "down from" if diff < 0 else "the same as"
    out.append(f"On the {a.plural(ch['comparable'], 'answer')} both reports captured, {d['brand']} is named in "
               f"{ch['named_now']}, {word} {ch['named_then']} on {ch['previous_date']}.")
    if ch["previous_was_preview"]:
        out.append("The earlier report was a one-question preview, so only that question is compared.")
    return out


def no_presence_line(d, item):
    return (f"\"{item['question']}\": none of the {a.plural(item['answered'], 'engine')} that answered "
            f"named {d['brand']}.")


ACT_NOTE = ("These are the pages those answers drew on. They are the places to earn a mention or get "
            "a fact corrected. Nothing here guarantees a change in what the engines say.")


# ─── report.md ────────────────────────────────────────────────────────────────

def render_md(d):
    brand, engines = d["brand"], d["engines"]
    L = [f"# AI visibility report: {a.md(d['client'])}", ""]
    meta = ([f"Prepared by {a.md(d['agency'])}"] if d["agency"] else []) + [d["date"], f"Region {d['region'].upper()}"]
    L += [" · ".join(meta), ""]
    if d["preview"]:
        L += [f"> **{a.md(d['preview_note'])}**", ""]
    if not d["complete"]:
        L += [f"> {a.md(incomplete_text(d))}", ""]
    L += ["## Headline", "", f"**{a.md(headline_text(d))}**", "", a.md(headline_detail(d)), ""]

    L += ["## Engine by engine", ""]
    L += [a.md_table(["Engine", "Named in", "Typical position", "Missing"],
                     [[e["label"], named_in(e), a.fmt_pos(e["typical_position"]) or "-", engine_notes(e) or "-"]
                      for e in d["scoreboard"]]), ""]

    L += ["## Question by question", ""]
    L += [a.md_table(["Question"] + [e["label"] for e in engines] + ["Named on"],
                     [[r["question"]] + [a.cell_text(r["cells"][e["id"]]) for e in engines]
                      + [f"{a.of(r)}" if r["answered"] else "-"] for r in d["questions"]]), ""]
    L += ["`#2` means named, second in the order the answer presents brands.", ""]
    quotes = excerpts(d)
    if quotes:
        L += ["What the answers said (a short excerpt around the name, from the answer that placed it highest):", ""]
        L += [f"- {a.md(lab)}, \"{a.md(q)}\": \"{a.md(a.clip(ctx, 220))}\"" for q, lab, ctx in quotes]
        L += [""]

    ob = d["other_brands"]
    L += ["## Other brands named (ChatGPT)", ""]
    if ob["brands"]:
        L += [a.md_table(["Brand", "Answers naming it"],
                         [[b["name"], f"{b['answers']} of {ob['answers']}"] for b in ob["brands"]]), ""]
        L += ["Only ChatGPT reports which brands an answer names, so this list covers that one engine.", ""]
    else:
        L += ["ChatGPT listed no other brands in the answers captured." if ob["answers"] else
              "No ChatGPT answer was captured, so there is nothing to list.", ""]

    s = d["sources"]
    L += ["## Sources the answers cite", ""]
    if s["own_site_answers"] is not None:
        L += [f"{a.md(brand)}'s own site ({a.md(d['domain'])}) was cited in {s['own_site_answers']} of the "
              f"{a.plural(s['answers_with_sources'], 'answer')} that showed sources.", ""]
    else:
        L += ["No client domain was given, so whether the client's own site is cited was not checked.", ""]
    if s["sites"]:
        L += [a.md_table(["Other sites cited", "Answers citing it"], [[x["domain"], x["answers"]] for x in s["sites"]]), ""]
        L += ["Most-cited pages on other sites:", ""]
        L += [f"{i}. {a.md_link(p['title'] or p['url'], p['url'])} ({a.plural(p['answers'], 'answer')})"
              for i, p in enumerate(s["pages"], 1)]
        L += [""]
    else:
        L += ["The answers captured showed no sources from other sites.", ""]

    if d["competitors"]:
        L += ["## Head to head", ""]
        six = [e for e in engines if e["id"] in SIX]
        rows = [[brand, a.of(d["head_to_head"]["headline"]) + " answers"]
                + [short(d["head_to_head"]["engines"][e["id"]]) for e in six]]
        rows += [[c["name"], a.of(c["headline"]) + " answers"] + [short(c["engines"][e["id"]]) for e in six]
                 for c in d["competitors"]]
        L += [a.md_table(["Brand", "Named in"] + [e["label"] for e in six], rows), ""]
        L += ["Each cell: questions where the engine named the brand, out of the questions it answered.", ""]

    if d["changes"]:
        ch = d["changes"]
        L += [f"## What changed since {ch['previous_date']}", ""]
        L += [a.md(x) for x in change_lines(d)] + [""]
        if ch["gained"]:
            L += ["Now named:", ""] + [f"- {a.md(g['engine'])}, \"{a.md(g['question'])}\"" for g in ch["gained"]] + [""]
        if ch["lost"]:
            L += ["No longer named:", ""] + [f"- {a.md(g['engine'])}, \"{a.md(g['question'])}\"" for g in ch["lost"]] + [""]
        if ch["new_questions"] and ch["comparable"]:
            L += [f"New this time: {a.plural(len(ch['new_questions']), 'question')} not in the earlier report.", ""]

    act = d["act"]
    L += ["## Where to act", ""]
    L += ["### Questions with no presence", ""]
    L += ([f"- {a.md(no_presence_line(d, x))}" for x in act["no_presence"]]
          or [f"None: {a.md(brand)} was named by at least one engine on every question asked."]) + [""]
    L += [f"### Pages behind the answers that leave {a.md(brand)} out", ""]
    if act["pages"]:
        L += [f"{i}. {a.md_link(p['title'] or p['url'], p['url'])} ({a.plural(p['answers'], 'answer')})"
              for i, p in enumerate(act["pages"], 1)]
        L += ["", ACT_NOTE, ""]
    else:
        L += ["No sources were shown in the answers that left the brand out.", ""]

    L += ["## Method and limits", ""] + [f"- {a.md(x)}" for x in d["method"]] + [""]
    return "\n".join(L)


def short(t):
    return f"{t['named']}/{t['answered']}" if t["answered"] else "-"


def incomplete_text(d):
    t = d["headline"]
    bits = []
    if t["not_run"]:
        bits.append(f"{t['not_run']} engine answers were not run")
    if t["running"]:
        bits.append(f"{t['running']} had not finished when this report was written")
    return "This report is incomplete: " + a.join(bits) + ". Run the report again to fill them in."


# ─── report.html ──────────────────────────────────────────────────────────────

def render_html(d):
    brand, engines = d["brand"], d["engines"]
    B = [a.page_header("AI visibility report", d["client"], d["agency"], d["date"], d["region"])]
    if d["preview"]:
        B.append(a.tag("p", d["preview_note"], class_="preview"))
    if not d["complete"]:
        B.append(a.tag("p", incomplete_text(d), class_="preview"))
    t = d["headline"]
    big = a.tag("p", brand, " was named in ", a.tag("b", a.of(t)), " AI answers"
                + (f" ({a.share(t)})" if a.share(t) else "") + ".", class_="big")
    B.append(a.tag("div", big, a.tag("p", headline_detail(d)), class_="headline"))

    B.append(a.section("Engine by engine", a.table(
        ["Engine", "Named in", "Typical position", "Missing"],
        [[e["label"], named_in(e), a.fmt_pos(e["typical_position"]) or "\u2013", engine_notes(e) or "\u2013"]
         for e in d["scoreboard"]])))

    grid = a.table(["Question"] + [e["label"] for e in engines] + ["Named on"],
                   [[r["question"]] + [a.cell_html(r["cells"][e["id"]]) for e in engines]
                    + [a.of(r) if r["answered"] else "\u2013"] for r in d["questions"]], cls="grid")
    quotes = excerpts(d)
    said = []
    if quotes:
        said = [a.tag("h3", "What the answers said"),
                a.tag("p", "A short excerpt around the name, from the answer that placed it highest.", class_="note"),
                a.bullets([a.tag("span", a.tag("b", lab), ", ", a.tag("span", f"\u201c{q}\u201d", class_="q"),
                                 f": \u201c{a.clip(ctx, 220)}\u201d") for q, lab, ctx in quotes])]
    B.append(a.section("Question by question", grid, a.tag(
        "p", "#2 means named, second in the order the answer presents brands.", class_="note"), *said))

    ob = d["other_brands"]
    if ob["brands"]:
        other = [a.table(["Brand", "Answers naming it"],
                         [[b["name"], f"{b['answers']} of {ob['answers']}"] for b in ob["brands"]])]
        note = "Only ChatGPT reports which brands an answer names, so this list covers that one engine."
    else:
        other = [a.tag("p", "ChatGPT listed no other brands in the answers captured." if ob["answers"]
                       else "No ChatGPT answer was captured, so there is nothing to list.")]
        note = ""
    B.append(a.section("Other brands named (ChatGPT)", *other, note=note))

    s = d["sources"]
    src = []
    if s["own_site_answers"] is not None:
        src.append(a.tag("p", f"{brand}'s own site ({d['domain']}) was cited in ",
                         a.tag("b", str(s["own_site_answers"])),
                         f" of the {a.plural(s['answers_with_sources'], 'answer')} that showed sources."))
    else:
        src.append(a.tag("p", "No client domain was given, so whether the client's own site is cited was "
                              "not checked."))
    if s["sites"]:
        sites = a.table(["Other sites cited", "Answers citing it"], [[x["domain"], x["answers"]] for x in s["sites"]])
        pages = a.tag("ol", *[a.tag("li", a.link(p["title"] or p["url"], p["url"]),
                                    f" ({a.plural(p['answers'], 'answer')})") for p in s["pages"]])
        src.append(a.tag("div", a.tag("div", sites), a.tag("div", a.tag("h3", "Most-cited pages on other sites"), pages),
                         class_="cols"))
    else:
        src.append(a.tag("p", "The answers captured showed no sources from other sites."))
    B.append(a.section("Sources the answers cite", *src))

    if d["competitors"]:
        six = [e for e in engines if e["id"] in SIX]
        rows = [[brand, a.of(d["head_to_head"]["headline"]) + " answers"]
                + [short(d["head_to_head"]["engines"][e["id"]]) for e in six]]
        rows += [[c["name"], a.of(c["headline"]) + " answers"] + [short(c["engines"][e["id"]]) for e in six]
                 for c in d["competitors"]]
        B.append(a.section("Head to head", a.table(["Brand", "Named in"] + [e["label"] for e in six], rows, cls="grid"),
                           note="Each cell: questions where the engine named the brand, out of the questions it answered."))

    if d["changes"]:
        ch = d["changes"]
        parts = [a.tag("p", x) for x in change_lines(d)]
        if ch["gained"]:
            parts += [a.tag("h3", a.tag("span", "Now named", class_="up")),
                      a.bullets([a.tag("span", a.tag("b", g["engine"]), f", \u201c{g['question']}\u201d") for g in ch["gained"]])]
        if ch["lost"]:
            parts += [a.tag("h3", a.tag("span", "No longer named", class_="down")),
                      a.bullets([a.tag("span", a.tag("b", g["engine"]), f", \u201c{g['question']}\u201d") for g in ch["lost"]])]
        if ch["new_questions"] and ch["comparable"]:
            parts.append(a.tag("p", f"New this time: {a.plural(len(ch['new_questions']), 'question')} not in the "
                                    "earlier report.", class_="note"))
        B.append(a.section(f"What changed since {ch['previous_date']}", *parts))

    act = d["act"]
    parts = [a.tag("h3", "Questions with no presence")]
    parts.append(a.bullets([no_presence_line(d, x) for x in act["no_presence"]]) if act["no_presence"] else
                 a.tag("p", f"None: {brand} was named by at least one engine on every question asked."))
    parts.append(a.tag("h3", f"Pages behind the answers that leave {brand} out"))
    if act["pages"]:
        parts.append(a.tag("ol", *[a.tag("li", a.link(p["title"] or p["url"], p["url"]),
                                         f" ({a.plural(p['answers'], 'answer')})") for p in act["pages"]]))
        parts.append(a.tag("p", ACT_NOTE, class_="note"))
    else:
        parts.append(a.tag("p", "No sources were shown in the answers that left the brand out."))
    B.append(a.section("Where to act", *parts))

    B.append(a.section("Method and limits", a.bullets(d["method"], cls="method")))
    B.append(a.page_footer(d["agency"], d["date"]))
    return a.page(f"AI visibility report: {d['client']}", B)


# ─── report.csv ───────────────────────────────────────────────────────────────

def render_csv(d, competitor_rows):
    head = ["brand", "question", "engine", "status", "position", "excerpt", "sources_cited", "own_site_cited"]
    rows = []

    def add(name, question, label, c, domain):
        own = ""
        if domain and c["state"] in a.ANSWERED:
            own = "yes" if any(m.same_site(s["domain"], domain) for s in c["citations"]) else "no"
        rows.append([name, question, label, a.CSV_STATUS[c["state"]], c["rank"] or "", c["context"],
                     len(c["citations"]) if c["state"] in a.ANSWERED else "", own])

    for r in d["questions"]:
        for e in d["engines"]:
            add(d["brand"], r["question"], e["label"], r["cells"][e["id"]], d["domain"])
    for name, question, row in competitor_rows:
        for slot, label in a.ENGINES:
            add(name, question, label, row[slot], "")
    return a.csv_text(head, rows)


# ─── main ─────────────────────────────────────────────────────────────────────

def fail(msg):
    m.eprint(f"[{SKILL}] {msg}")
    sys.exit(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brand", required=True, help="Brand name to look for in the answers")
    ap.add_argument("--domain", default="", help="The client's site, to see whether the answers cite it")
    ap.add_argument("--questions", metavar="FILE", help="Text file with one buyer question per line (up to 25)")
    ap.add_argument("-q", "--question", action="append", default=[], metavar="TEXT",
                    help="A buyer question (repeatable)")
    ap.add_argument("--client", default="", help="Client name shown on the report (default: the brand)")
    ap.add_argument("--agency", default="", help="Puts \"Prepared by <name>\" on the report")
    ap.add_argument("--competitor", action="append", default=[], metavar="NAME",
                    help="Also check this competitor on every question, +165 credits per question "
                         f"(repeatable, up to {MAX_COMPETITORS}; full run only)")
    ap.add_argument("--with-grok", action="store_true",
                    help="Also ask Grok, +35 credits per question (full run only)")
    ap.add_argument("--previous", metavar="PATH",
                    help="An earlier report.json to compare with (default: the latest earlier run in --out)")
    ap.add_argument("--full", action="store_true",
                    help="Ask every question. Without it only question 1 is asked (the preview)")
    ap.add_argument("--out", metavar="DIR",
                    help="Folder that keeps this client's reports; each run gets a dated folder inside "
                         "(default runs/ai-visibility-report/<brand>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    brand = a.clean_name(args.brand)
    if not brand:
        fail("--brand is empty.")
    try:
        from_file = a.read_questions(args.questions) if args.questions else []
    except OSError as e:
        fail(f"Can't read {args.questions}: {e.strerror or e}.")
    questions = a.clean_questions(from_file + args.question)
    if not questions:
        fail("Give at least one buyer question: --questions FILE (one per line) or -q \"...\".")
    if len(questions) > MAX_QUESTIONS:
        fail(f"A report takes up to {MAX_QUESTIONS} questions; you gave {len(questions)}. Keep the ones "
             "buyers ask most.")
    for i, q in enumerate(questions, 1):
        for problem in a.question_problems(q):
            fail(f"Question {i} {problem}.")
        for note in a.question_notes(q, brand):
            m.eprint(f"[{SKILL}] Note: question {i} {note}.")
    competitors = []
    for name in args.competitor:
        name = a.clean_name(name)
        if name and a.brand_key(name) != a.brand_key(brand) and a.brand_key(name) not in map(a.brand_key, competitors):
            competitors.append(name)
    if len(competitors) > MAX_COMPETITORS:
        fail(f"Up to {MAX_COMPETITORS} competitors; you gave {len(competitors)}.")
    region = a.region_code(args.region)
    if not region:
        fail(f"--region {args.region!r} is not a two-letter country code (us, gb, de, ...).")
    args.region = region

    root = args.out or os.path.join("runs", SKILL, m.slugify(brand))
    out, date = a.run_folder(root, a.today(), SKILL)
    full_calls = plan(questions, brand, competitors, args.with_grok)
    preview = not args.full and len(full_calls) > 1
    extras = (["Grok"] if args.with_grok else []) + (
        [f"the head-to-head with {a.join(competitors)}"] if competitors else [])
    note = preview_note(len(questions), extras) if preview else ""
    if preview:
        asked, calls = questions[:1], plan(questions[:1], brand, [], False)
        m.eprint(f"[{SKILL}] Preview (the default run): question 1 of {len(questions)} on six AI engines, "
                 "one check. --full runs the whole report.")
    else:
        asked, calls = questions, full_calls

    results = m.run_plan_background(calls, args, SKILL, out)
    what = describe(len(questions), competitors, args.with_grok)
    if results is None:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=preview)
        return 0

    cfg = {"brand": brand, "client": a.clean_name(args.client, 120) or brand, "domain": m.host(args.domain),
           "agency": a.clean_name(args.agency, 120), "region": args.region, "date": date, "preview": preview,
           "preview_note": note,
           "grok": args.with_grok and not preview, "competitors": competitors if not preview else []}
    data = analyse(asked, len(questions), results, cfg)
    a.explain_stops(SKILL, results)
    if not data["headline"]["answered"]:
        m.eprint(f"[{SKILL}] No answer was captured, so no report was written. "
                 + ("Checks are still running: re-run the same command to collect them."
                    if data["headline"]["running"] else "Nothing was charged for answers that did not arrive."))
        return 1

    prev = None
    if args.previous:
        prev = load_previous(args.previous)
        if prev is None:
            m.eprint(f"[{SKILL}] Can't read an earlier report at {args.previous}; skipping the comparison.")
    else:
        earlier = a.earlier_runs(root, date, "report.json")
        prev = load_previous(earlier[0][1]) if earlier else None
    if prev and a.brand_key(prev.get("brand")) != a.brand_key(brand):
        m.eprint(f"[{SKILL}] The earlier report is for {prev.get('brand')!r}, not {brand!r}; skipping the comparison.")
        prev = None
    if prev:
        data["changes"] = compare(data, prev)

    by = {(c["_q"], c["_who"], c["_kind"]): r for c, r in results}
    competitor_rows = [(name, q, a.cells(by.get((i, name, "six"))))
                       for name in cfg["competitors"] for i, q in enumerate(asked)]
    a.write(os.path.join(out, "report.md"), render_md(data))
    a.write(os.path.join(out, "report.html"), render_html(data))
    a.write(os.path.join(out, "report.csv"), render_csv(data, competitor_rows))
    m.save_json(os.path.join(out, "report.json"), data)

    t = data["headline"]
    m.eprint(f"[{SKILL}] {brand}: named in {a.of(t)} AI answers"
             + (f" (preview: question 1 of {len(questions)})" if preview else "") + ".")
    m.eprint(f"[{SKILL}] Report: {os.path.join(out, 'report.html')} (also report.md, report.json, report.csv)")
    if preview:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=True)
    print(os.path.join(out, "report.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
