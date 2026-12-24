#!/usr/bin/env python3
"""Who do I call first? One line per client: where each one stands when buyers ask AI assistants.

Reads a roster file (one row per check: client, brand, domain, question, region), asks each
question once on six AI engines (ChatGPT, Gemini, Perplexity, Google AI Overview, Google AI Mode,
Microsoft Copilot) through MentionsAPI, and writes roster.html (print-ready), roster.md, roster.json
and roster.csv with a "Call first" list on top. Every run is added to history.json, so the next run
shows who gained or lost engines.

Verdicts, from the engines that answered: Strong (named on 5 to 6), Holding (3 to 4),
Slipping (1 to 2), Invisible (0). Call first: Invisible, Slipping, and anyone who lost 2 or more
engines since the last run.

The default run is a preview: the first row only, one check, 165 credits, which fits the 300 free
credits of a new account. --full checks every row.

Cost: 165 credits per row (20 clients with one question each = 3,300). --dry-run prints the exact
cost and spends nothing.

The roster file stays on this machine. A check sends one question, one brand name and a country
code. The file, the domain and the other columns are never sent.

Examples:
  init_roster.py --out clients.csv            # a starter file to fill in (free)
  roster_check.py --roster clients.csv --dry-run
  roster_check.py --roster clients.csv
  roster_check.py --roster clients.csv --agency "Northwind SEO" --full --max-credits 3300
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _agency as a  # noqa: E402
import _mentionsapi as m  # noqa: E402
import _roster as roster  # noqa: E402

SKILL = "client-roster-check"
SIX = [slot for slot, _ in a.ENGINES]
LABEL = dict(a.ENGINES)
VERDICTS = ["Strong", "Holding", "Slipping", "Invisible"]
CLASS = {"Strong": "strong", "Holding": "holding", "Slipping": "slipping", "Invisible": "invisible"}
CALL_VERDICTS = ("Invisible", "Slipping")
LOST_ENGINES = 2   # losing this many engines since the last run puts a client on the call-first list
MIN_ENGINES = 3    # fewer engines answering than this is not enough for a verdict


def verdict(named, answered):
    """With all six engines answering: Strong is named on 5 to 6, Holding 3 to 4, Slipping 1 to 2,
    Invisible 0. When an engine gave no answer the same proportions apply to the ones that did.
    "" when too few engines answered to say."""
    if answered < MIN_ENGINES:
        return ""
    if named == 0:
        return "Invisible"
    if named * 6 >= answered * 5:
        return "Strong"
    if named * 2 >= answered:
        return "Holding"
    return "Slipping"


def plan(rows):
    calls = []
    for i, r in enumerate(rows):
        call = m.make_call(r["question"], r["brand"], a.MODE, tag=SKILL)
        call.update({"_row": i, "_for": r["brand"]})
        if r["region"]:
            call["region"] = r["region"]
        calls.append(call)
    return calls


# ─── analysis ─────────────────────────────────────────────────────────────────

def rollup(col):
    """One engine across a client's questions. It counts as naming the client when it named the
    brand in at least half of the questions it answered."""
    t = a.tally(col)
    if t["answered"]:
        state = "named" if t["named"] * 2 >= t["answered"] else "absent"
    else:
        state = next((s for s in ("running", "not_run", "failed", "no_answer") if t[s]), "failed")
    ranks = [c["rank"] for c in col if c["state"] == "named" and c["rank"]]
    return {"state": state, "named": t["named"], "answered": t["answered"], "rank": min(ranks) if ranks else None}


def previous(history, key, date):
    """The client's entry from its latest earlier run, with that run's date, or None."""
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict) and isinstance(r.get("clients"), dict)]
    for run in sorted(runs, key=lambda r: str(r.get("date") or ""), reverse=True):
        entry = run["clients"].get(key)
        if str(run.get("date") or "") < date and isinstance(entry, dict):
            return dict(entry, date=run["date"])
    return None


def change_since(prev, engines, questions):
    """Engines gained and lost since the client's previous run, on engines that answered both times."""
    then = prev.get("engines") or {}
    both = [s for s in SIX if then.get(s) in a.ANSWERED and engines[s]["state"] in a.ANSWERED]
    return {
        "since": prev["date"], "previous_verdict": prev.get("verdict") or "",
        "previous_named": prev.get("named"), "previous_answered": prev.get("answered"),
        "comparable": len(both),
        "gained": [LABEL[s] for s in both if then[s] == "absent" and engines[s]["state"] == "named"],
        "lost": [LABEL[s] for s in both if then[s] == "named" and engines[s]["state"] == "absent"],
        "questions_changed": bool(prev.get("questions")) and sorted(prev["questions"]) != questions,
    }


def analyse(rows, totals, results, cfg, history):
    by = {c["_row"]: r for c, r in results}
    groups, order = {}, []
    for i, row in enumerate(rows):
        key = roster.client_key(row["client"])
        if key not in groups:
            groups[key] = {"key": key, "client": row["client"], "brand": row["brand"], "domain": row["domain"],
                           "brands": [], "rows": []}
            order.append(key)
        g = groups[key]
        if row["brand"] not in g["brands"]:
            g["brands"].append(row["brand"])
        g["domain"] = g["domain"] or row["domain"]
        cells = a.cells(by.get(i))
        g["rows"].append(dict({"question": row["question"], "brand": row["brand"],
                               "region": row["region"] or cfg["region"], "cells": cells},
                              **a.tally(cells.values())))

    clients = []
    for key in order:
        g = groups[key]
        engines = {s: rollup([r["cells"][s] for r in g["rows"]]) for s in SIX}
        named = sum(1 for e in engines.values() if e["state"] == "named")
        answered = sum(1 for e in engines.values() if e["state"] in a.ANSWERED)
        every = a.tally([c for r in g["rows"] for c in r["cells"].values()])
        v = verdict(named, answered)
        if not v:
            v = ("Still running" if every["running"] else
                 "Not run" if every["not_run"] and not every["answered"] else "No verdict")
        best = None
        for r in g["rows"]:
            for s in SIX:
                c = r["cells"][s]
                if c["state"] == "named" and c["rank"] and (best is None or c["rank"] < best["rank"]):
                    best = {"rank": c["rank"], "engine": LABEL[s]}
        entity_cells = [r["cells"][s] for r in g["rows"] for s in a.ENTITY_ENGINES
                        if r["cells"][s]["state"] in a.ANSWERED]
        mine = {a.brand_key(b) for b in g["brands"]}
        others = [n for n, _ in a.others_named(entity_cells, g["brand"], g["domain"]) if a.brand_key(n) not in mine]
        questions = sorted(m.norm(r["question"]) for r in g["rows"])
        prev = previous(history, key, cfg["date"])
        change = change_since(prev, engines, questions) if prev and answered else None
        lost = change["lost"] if change else []
        clients.append({
            "key": key, "client": g["client"], "brand": g["brand"], "domain": g["domain"],
            "verdict": v, "judged": v in VERDICTS,
            "engines_named": named, "engines_answered": answered,
            "pending": every["running"] + every["not_run"],
            "best_position": best, "engines": engines, "change": change,
            "others_named": others[:3], "questions": questions,
            "call_first": v in CALL_VERDICTS or len(lost) >= LOST_ENGINES,
            "rows": g["rows"],
        })

    def urgency(pair):
        i, c = pair
        lost = len(c["change"]["lost"]) if c["change"] else 0
        return (0 if c["verdict"] == "Invisible" else 1 if lost >= LOST_ENGINES else 2, c["engines_named"], i)

    call_first = [c for _, c in sorted([p for p in enumerate(clients) if p[1]["call_first"]], key=urgency)]
    answers = a.tally([c for cl in clients for r in cl["rows"] for c in r["cells"].values()])
    since = sorted({c["change"]["since"] for c in clients if c["change"]})
    regions = sorted({r["region"] for cl in clients for r in cl["rows"]})
    where = ("region " if len(regions) == 1 else "regions ") + a.join(r.upper() for r in regions)
    method = a.method_lines(cfg["date"], cfg["region"], a.ENGINES, "the client's brand", extra=[
        "Verdicts count the engines that answered. With all six answering: Strong is named on 5 or 6, "
        "Holding on 3 or 4, Slipping on 1 or 2, Invisible on none. When an engine gave no answer, the same "
        f"proportions apply to the ones that did. Fewer than {MIN_ENGINES} engines answering gives no verdict.",
        "A client with several questions counts as named on an engine when that engine named the brand "
        "in at least half of the client's questions it answered.",
        "\"Others named\" comes from ChatGPT only, the one engine that reports which brands an answer "
        "names. It does not list them for every answer.",
        "Changes compare each client with its own previous check, on the engines that answered both times.",
    ])
    method[0] = (f"Asked on {cfg['date']}, {where}. Each question was put once to "
                 f"{a.join(label for _, label in a.ENGINES)}.")
    return {
        "tool": SKILL, "tool_version": m.CLIENT_VERSION, "data_source": "MentionsAPI",
        "date": cfg["date"], "regions": regions, "agency": cfg["agency"],
        "preview": cfg["preview"], "preview_note": cfg["preview_note"],
        "rows_total": totals["rows"], "rows_checked": len(rows),
        "clients_total": totals["clients"], "clients_checked": len(clients),
        "complete": answers["running"] + answers["not_run"] == 0,
        "engines": [{"id": s, "label": lab} for s, lab in a.ENGINES],
        "answers": answers,
        "summary": dict({v: sum(1 for c in clients if c["verdict"] == v) for v in VERDICTS},
                        not_judged=sum(1 for c in clients if not c["judged"])),
        "compared_with": since,
        "call_first": [{"client": c["client"], "verdict": c["verdict"], "reason": call_line(c)} for c in call_first],
        "clients": clients,
        "method": method,
    }


# ─── history.json ─────────────────────────────────────────────────────────────

def load_history(path):
    data = m._read_json(path, {})
    if not isinstance(data, dict) or not isinstance(data.get("runs"), list):
        return {"tool": SKILL, "runs": []}
    return data


def update_history(path, history, d):
    """Add this run to history.json. A second run on the same date updates that date's entry."""
    runs = [r for r in history.get("runs") or [] if isinstance(r, dict)]
    entry = next((r for r in runs if r.get("date") == d["date"]), None)
    if entry is None or not isinstance(entry.get("clients"), dict):
        runs = [r for r in runs if r is not entry]
        entry = {"date": d["date"], "clients": {}}
        runs.append(entry)
    for c in d["clients"]:
        if c["engines_answered"]:
            entry["clients"][c["key"]] = {
                "client": c["client"], "brand": c["brand"], "verdict": c["verdict"] if c["judged"] else "",
                "named": c["engines_named"], "answered": c["engines_answered"],
                "engines": {s: (e["state"] if e["state"] in a.ANSWERED else None) for s, e in c["engines"].items()},
                "questions": c["questions"],
            }
    runs.sort(key=lambda r: str(r.get("date") or ""))
    m.save_json(path, {"tool": SKILL, "runs": runs})


# ─── wording shared by the Markdown and HTML rosters ──────────────────────────

def named_on(c, long=False):
    n = c["engines_answered"]
    if not n:
        return ""
    text = f"{c['engines_named']} of {n} engine{'s' if n != 1 else ''}"
    return text + (" that answered" if long and n < len(SIX) else "")


def call_line(c):
    """Why a client is on the call-first list."""
    bits = [f"{c['verdict']}: named on {named_on(c, long=True)}."]
    ch = c["change"]
    if ch and ch["lost"]:
        bits.append(f"Lost {a.join(ch['lost'])} since {ch['since']}.")
    return " ".join(bits)


def change_text(c):
    ch = c["change"]
    if not c["engines_answered"]:
        return ""
    if not ch:
        return "First check"
    if not ch["comparable"]:
        return "Nothing to compare"
    if ch["gained"] and ch["lost"]:
        text = f"Gained {a.join(ch['gained'])}; lost {a.join(ch['lost'])}"
    elif ch["lost"]:
        text = f"Lost {a.join(ch['lost'])}"
    elif ch["gained"]:
        text = f"Gained {a.join(ch['gained'])}"
    else:
        text = "No change"
    return text + (" (questions changed)" if ch["questions_changed"] else "")


def best_text(c):
    b = c["best_position"]
    return f"#{b['rank']} on {b['engine']}" if b else ""


def engine_text(c, slot):
    if len(c["rows"]) == 1:
        return a.cell_text(c["rows"][0]["cells"][slot])
    e = c["engines"][slot]
    return f"{e['named']} of {e['answered']}" if e["answered"] else a.WORDS[e["state"]]


def row_named(r):
    if r["answered"]:
        return a.of(r)
    return "still running" if r["running"] else "not run" if r["not_run"] else "no answer captured"


def headline_text(d):
    judged = [(v, d["summary"][v]) for v in VERDICTS if d["summary"][v]]
    cs = d["clients"]
    if not judged:
        return f"{a.plural(len(cs), 'client')} checked; no verdict yet."
    if len(cs) == 1:
        return f"{cs[0]['client']}: {cs[0]['verdict']}, named on {named_on(cs[0], long=True)}."
    return f"{a.plural(len(cs), 'client')}: " + ", ".join(f"{n} {v}" for v, n in judged) + "."


def headline_detail(d):
    t, n, rows = d["answers"], len(d["call_first"]), d["rows_checked"]
    first = f"{a.plural(n, 'client')} to call first. " if n else "No client is on the call-first list. "
    asked = (f"{a.plural(rows, 'question')}, {'each ' if rows != 1 else ''}asked once on six AI engines. "
             f"{a.plural(t['answered'], 'answer was', 'answers were')} captured.")
    return (first + asked + " " + a.missing_note(t)).strip()


def preview_note(rows, n_clients):
    return (f"Preview: row 1 of {len(rows)} ({rows[0]['client']}). The full check covers all "
            f"{len(rows)} rows, {a.plural(n_clients, 'client')}.")


def incomplete_text(d):
    not_run = sum(1 for c in d["clients"] for r in c["rows"] if r["not_run"] and not r["answered"])
    running = sum(1 for c in d["clients"] for r in c["rows"] if r["running"] and not r["answered"])
    bits = ([f"{a.plural(not_run, 'check was', 'checks were')} not run"] if not_run else []) + (
        [f"{a.plural(running, 'check')} had not finished"] if running else [])
    return "This roster is incomplete: " + a.join(bits) + ". Run the same command again to fill them in."


def nobody_text(d):
    if not any(c["judged"] for c in d["clients"]):
        return "No client could be given a verdict yet."
    return ("Nobody to call first: every client with a verdict is Strong or Holding, and none lost two or "
            "more engines since its last check.")


def compared_text(d):
    since = d["compared_with"]
    if not since:
        return "This is the first check for these clients, so there is nothing to compare yet."
    if len(since) == 1:
        return f"Changes are since the check of {since[0]}."
    return "Changes are since each client's previous check."


GRID_NOTE = ("#2 means named, second in the order the answer presents brands. For a client with several "
             "questions the cell counts the questions where that engine named the brand.")
ROSTER_HEAD = ["Client", "Verdict", "Named on", "Best position", "Since last check",
               "Others named (ChatGPT)"]


def not_judged(d):
    out = []
    for c in d["clients"]:
        if not c["judged"]:
            why = {"Still running": "its check had not finished", "Not run": "its check was not run"}.get(
                c["verdict"], f"only {a.plural(c['engines_answered'], 'engine')} answered")
            out.append(f"{c['client']}: no verdict, {why}.")
    return out


# ─── roster.md ────────────────────────────────────────────────────────────────

def render_md(d):
    engines = d["engines"]
    L = ["# Client roster check", ""]
    meta = ([f"Prepared by {a.md(d['agency'])}"] if d["agency"] else []) + [
        d["date"], "Region " + ", ".join(r.upper() for r in d["regions"])]
    L += [" · ".join(meta), ""]
    if d["preview"]:
        L += [f"> **{a.md(d['preview_note'])}**", ""]
    if not d["complete"]:
        L += [f"> {a.md(incomplete_text(d))}", ""]
    L += ["## Headline", "", f"**{a.md(headline_text(d))}**", "", a.md(headline_detail(d)), ""]

    L += ["## Call first", ""]
    if d["call_first"]:
        L += [f"{i}. **{a.md(x['client'])}**. {a.md(x['reason'])}" for i, x in enumerate(d["call_first"], 1)]
    else:
        L += [nobody_text(d)]
    L += [""]
    extra = not_judged(d)
    if extra:
        L += [f"- {a.md(x)}" for x in extra] + [""]

    L += ["## The roster", ""]
    L += [a.md_table(ROSTER_HEAD, [
        [c["client"], c["verdict"], (named_on(c) + (" (partial)" if c["pending"] and c["engines_answered"] else "")) or "-",
         best_text(c) or "-", change_text(c) or "-", ", ".join(c["others_named"]) or "-"]
        for c in d["clients"]]), ""]
    L += [compared_text(d), ""]

    L += ["## Engine by engine", ""]
    L += [a.md_table(["Client"] + [e["label"] for e in engines],
                     [[c["client"]] + [engine_text(c, e["id"]) for e in engines] for c in d["clients"]]), ""]
    L += [GRID_NOTE.replace("#2", "`#2`"), ""]

    L += ["## Questions asked", ""]
    L += [a.md_table(["Client", "Question", "Region", "Named on"],
                     [[c["client"], r["question"], r["region"].upper(), row_named(r)]
                      for c in d["clients"] for r in c["rows"]]), ""]

    L += ["## Method and limits", ""] + [f"- {a.md(x)}" for x in d["method"]] + [""]
    return "\n".join(L)


# ─── roster.html ──────────────────────────────────────────────────────────────

def engine_html(c, slot):
    if len(c["rows"]) == 1:
        return a.cell_html(c["rows"][0]["cells"][slot])
    text = engine_text(c, slot)
    cls = {"named": "named", "absent": "absent"}.get(c["engines"][slot]["state"], "none")
    return a.tag("span", text[0].upper() + text[1:], class_=f"c {cls}")


def verdict_html(c):
    return a.tag("span", c["verdict"], class_=f"tag {CLASS.get(c['verdict'], 'unknown')}")


def render_html(d):
    engines = d["engines"]
    B = [a.page_header("AI visibility check", "Client roster", d["agency"], d["date"], ", ".join(d["regions"]))]
    if d["preview"]:
        B.append(a.tag("p", d["preview_note"], class_="preview"))
    if not d["complete"]:
        B.append(a.tag("p", incomplete_text(d), class_="preview"))
    B.append(a.tag("div", a.tag("p", headline_text(d), class_="big"), a.tag("p", headline_detail(d)),
                   class_="headline"))

    if d["call_first"]:
        first = [a.tag("ol", *[a.tag("li", a.tag("b", x["client"]), ". ", x["reason"]) for x in d["call_first"]])]
    else:
        first = [a.tag("p", nobody_text(d))]
    extra = not_judged(d)
    if extra:
        first.append(a.bullets(extra, cls="method"))
    B.append(a.section("Call first", *first))

    B.append(a.section("The roster", a.table(ROSTER_HEAD, [
        [c["client"], verdict_html(c),
         (named_on(c) + (" (partial)" if c["pending"] and c["engines_answered"] else "")) or "\u2013",
         best_text(c) or "\u2013", change_text(c) or "\u2013", ", ".join(c["others_named"]) or "\u2013"]
        for c in d["clients"]]), a.tag("p", compared_text(d), class_="note")))

    B.append(a.section("Engine by engine", a.table(
        ["Client"] + [e["label"] for e in engines],
        [[c["client"]] + [engine_html(c, e["id"]) for e in engines] for c in d["clients"]], cls="grid"),
        a.tag("p", GRID_NOTE, class_="note")))

    B.append(a.section("Questions asked", a.table(
        ["Client", "Question", "Region", "Named on"],
        [[c["client"], r["question"], r["region"].upper(), row_named(r)] for c in d["clients"] for r in c["rows"]])))

    B.append(a.section("Method and limits", a.bullets(d["method"], cls="method")))
    B.append(a.page_footer(d["agency"], d["date"]))
    return a.page("Client roster check", B)


# ─── roster.csv ───────────────────────────────────────────────────────────────

def render_csv(d):
    head = ["client", "brand", "domain", "verdict", "call_first", "engines_named", "engines_answered",
            "best_position", "best_position_engine", "previous_check", "engines_gained", "engines_lost",
            "others_named", "questions"] + SIX
    rows = []
    for c in d["clients"]:
        ch, best = c["change"] or {}, c["best_position"] or {}
        rows.append([c["client"], c["brand"], c["domain"], c["verdict"], "yes" if c["call_first"] else "no",
                     c["engines_named"], c["engines_answered"], best.get("rank", ""), best.get("engine", ""),
                     ch.get("since", ""), "; ".join(ch.get("gained", [])), "; ".join(ch.get("lost", [])),
                     "; ".join(c["others_named"]), len(c["rows"])]
                    + [a.CSV_STATUS[c["engines"][s]["state"]] for s in SIX])
    return a.csv_text(head, rows)


# ─── main ─────────────────────────────────────────────────────────────────────

def say(msg):
    m.eprint(f"[{SKILL}] {msg}")


def fail(msg):
    say(msg)
    sys.exit(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--roster", required=True, metavar="FILE",
                    help="CSV with the header client,brand,domain,question,region and one row per check "
                         f"(up to {roster.MAX_ROWS}). init_roster.py writes a starter file")
    ap.add_argument("--agency", default="", help="Puts \"Prepared by <name>\" on the roster")
    ap.add_argument("--full", action="store_true",
                    help="Check every row. Without it only the first row is checked (the preview)")
    ap.add_argument("--out", metavar="DIR",
                    help="Folder that keeps this roster's runs and history.json; each run gets a dated folder "
                         "inside (default runs/client-roster-check/<roster file name>)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)

    try:
        got = roster.read(args.roster)
    except OSError as e:
        fail(f"Can't read {args.roster}: {e.strerror or e}.")
    for p in got["problems"][:20]:
        say(f"Fix: {p}")
    if len(got["problems"]) > 20:
        say(f"...and {len(got['problems']) - 20} more.")
    if got["problems"]:
        fail(f"Fix {args.roster} and run this again. Nothing was run and nothing was spent.")
    for n in got["notes"][:20]:
        say(f"Note: {n}")
    if got["examples"]:
        say(f"Skipping {a.plural(got['examples'], 'example row')} left over from the template.")
    rows = got["rows"]
    if not rows:
        fail("The roster has no client rows yet. Add one row per check (client, brand, domain, question, region) "
             "under the header, then run this again.")
    names = roster.clients(rows)
    region = args.region.strip().lower()
    if not region.isalpha() or len(region) != 2:
        fail(f"--region {args.region!r} is not a two-letter country code (us, gb, de, ...).")
    args.region = region

    stem = os.path.splitext(os.path.basename(args.roster))[0]
    root = args.out or os.path.join("runs", SKILL, m.slugify(stem))
    out, date = a.run_folder(root, a.today(), SKILL)
    full_calls = plan(rows)
    preview = not args.full and len(rows) > 1
    if preview:
        checked, calls = rows[:1], full_calls[:1]
        say(f"Preview (the default run): row 1 of {len(rows)} ({rows[0]['client']}) on six AI engines, "
            "one check. --full checks the whole roster.")
    else:
        checked, calls = rows, full_calls

    results = m.run_plan_background(calls, args, SKILL, out, parallel=5)  # a roster is many checks
    what = f"roster ({a.plural(len(rows), 'row')}, {a.plural(len(names), 'client')})"
    if results is None:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=preview)
        return 0

    history_path = os.path.join(root, "history.json")
    history = load_history(history_path)
    cfg = {"date": date, "region": region, "agency": a.clean_name(args.agency, 120), "preview": preview,
           "preview_note": preview_note(rows, len(names)) if preview else ""}
    data = analyse(checked, {"rows": len(rows), "clients": len(names)}, results, cfg, history)
    a.explain_stops(SKILL, results)
    if not data["answers"]["answered"]:
        say("No answer was captured, so no roster was written. "
            + ("Checks are still running: re-run the same command to collect them."
               if data["answers"]["running"] else "Nothing was charged for answers that did not arrive."))
        return 1

    a.write(os.path.join(out, "roster.md"), render_md(data))
    a.write(os.path.join(out, "roster.html"), render_html(data))
    a.write(os.path.join(out, "roster.csv"), render_csv(data))
    m.save_json(os.path.join(out, "roster.json"), data)
    update_history(history_path, history, data)

    say(headline_text(data).rstrip(".") + (f" (preview: row 1 of {len(rows)})." if preview else "."))
    if data["call_first"]:
        say("Call first: " + a.join(x["client"] for x in data["call_first"]) + ".")
    say(f"Roster: {os.path.join(out, 'roster.html')} (also roster.md, roster.json, roster.csv). "
        f"History: {history_path}")
    if preview:
        a.explain_full_run(SKILL, what, full_calls, args, out, preview=True)
    print(os.path.join(out, "roster.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
