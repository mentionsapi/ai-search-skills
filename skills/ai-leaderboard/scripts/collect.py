#!/usr/bin/env python3
"""
collect.py - ask the board's prompts in ChatGPT and Google's AI Overview, rank the brands, and
rebuild the page (MentionsAPI).

Signals:
  * ChatGPT (live): the brands it named, in order (order = position). The main ranking signal.
  * Google AI Overview: brands from board.json, or named by ChatGPT this run, that appear in the
    titles or domains of the sources it cites (including product cards). Appearances only.

Writes leaderboard.json, appends a dated entry to history.json, then rebuilds site/index.html.
If no answer at all could be captured, nothing is overwritten and it exits 1, so a scheduled run
never publishes an empty board.

Requires a MentionsAPI key (new accounts get 300 free credits, no card):
  https://mentionsapi.com/signup?utm_source=github&utm_medium=skill&utm_campaign=ai-leaderboard
  export MENTIONSAPI_KEY=lvk_live_...

Usage:
  python3 collect.py --board runs/ai-leaderboard/crm-for-small-business/board.json --dry-run
  python3 collect.py --board board.json

Default: 5 prompts x (ChatGPT 35 + Google AI Overview 15) = 250 credits per run.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402
import build_site  # noqa: E402

SKILL = "ai-leaderboard"
MODES = ("chatgpt_live", "ai_overview")
GENERIC_TOKENS = {"app", "apps", "software", "inc", "llc", "ltd", "hq", "io", "com", "crm", "platform",
                  "suite", "online", "cloud"}
DOMAIN_AFFIXES = re.compile(r"^(get|try|use|join|go)(?=[a-z0-9]{4})|(?<=[a-z0-9]{4})(app|hq|io)$")
PRODUCT_CARD = re.compile(r"\s*Go to product viewer dialog for this item\.?", re.I)


# ─── names ────────────────────────────────────────────────────────────────────

def brand_key(name):
    """'HubSpot CRM' -> 'hubspot', 'Monday.com' -> 'monday', 'Amazon SES' -> 'amazonses'."""
    toks = re.findall(r"[a-z0-9]+", (name or "").lower())
    while len(toks) > 1 and toks[-1] in GENERIC_TOKENS:
        toks.pop()
    return "".join(toks)


def domain_key(url_or_host):
    h = m.host(url_or_host)
    if not h:
        return ""
    labels = h.split(".")
    base = labels[-2] if len(labels) >= 2 else labels[0]
    if len(labels) >= 3 and labels[-2] in ("co", "com") and len(labels[-1]) == 2:
        base = labels[-3]
    return DOMAIN_AFFIXES.sub("", re.sub(r"[^a-z0-9]", "", base))


class Names:
    """Merges spelling variants. Board names win as the display name; otherwise the first seen."""

    def __init__(self, board_brands=()):
        self.display, self.domains = {}, {}
        for b in board_brands:
            self.add(b["name"], b.get("domain"), preferred=True)

    def add(self, name, domain=None, preferred=False):
        k = brand_key(name)
        if not k:
            return None
        if k not in self.display or preferred:
            self.display[k] = name.strip()
        if domain:
            self.domains.setdefault(k, m.host(domain))
        return self.display[k]

    def names(self):
        return list(self.display.values())

    def by_domain(self, url):
        """Brand whose domain (given) or name matches the cited URL's host."""
        h = m.host(url)
        for k, d in self.domains.items():
            if d and m.same_site(h, d):
                return self.display[k]
        dk = domain_key(h)
        if len(dk) < 3:
            return None
        if dk in self.display:
            return self.display[dk]
        for k, name in self.display.items():
            short, long_ = sorted((dk, k), key=len)
            if len(short) >= 4 and long_.startswith(short):  # aws.amazon.com ~ "Amazon SES"
                return name
        return None

    def in_text(self, text):
        hits = []
        for name in self.names():
            mt = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text or "", re.I)
            if mt:
                hits.append((mt.start(), name))
        return [n for _, n in sorted(hits)]


# ─── reading responses ────────────────────────────────────────────────────────

def surface(resp, slot_name):
    """(status, slot_or_error). status: ok | no_answer | failed. Failed is missing data, never 'absent'."""
    if not isinstance(resp, dict) or resp.get("_error"):
        return "failed", (resp or {}).get("_error", "request failed")
    for name, slot in m.slots(resp):
        if name == slot_name:
            return ("no_answer" if slot.get("surface_present") is False else "ok"), slot
    errs = m.slot_errors(resp)
    return "failed", errs.get(slot_name) or next(iter(errs.values()), None) or "no answer captured"


def chatgpt_brands(slot, names):
    out = []
    for e in slot.get("brand_entities") or []:
        if isinstance(e, dict) and e.get("name"):
            n = names.add(e["name"], e.get("domain"))
            if n and n not in out:
                out.append(n)
    return out


def aio_brands(slot, names):
    out = []
    for c in slot.get("citations") or []:
        if not isinstance(c, dict):
            continue
        for n in names.in_text(PRODUCT_CARD.sub("", c.get("title") or "")):
            if n not in out:
                out.append(n)
        url = c.get("url") or ""
        if url and not (m.host(url).endswith("google.com") and "/search" in url):
            n = names.by_domain(url)
            if n and n not in out:
                out.append(n)
    for n in names.in_text(slot.get("context") or ""):
        if n not in out:
            out.append(n)
    return out


def cited_domains(slot):
    return list(dict.fromkeys(m.host(c["url"]) for c in m.citations(slot)))


# ─── building the leaderboard ─────────────────────────────────────────────────

def build_leaderboard(results, board, today=None):
    """results: [(call, response)]. Returns the leaderboard dict (see build_site.aggregate)."""
    today = today or datetime.date.today()
    names = Names(board.get("brands") or [])
    prompts = list(board.get("prompts") or [])
    by_p = {p: {} for p in prompts}
    for call, resp in results:
        by_p.setdefault(call["query"], {})[call["mode"]] = resp
        if call["query"] not in prompts:
            prompts.append(call["query"])

    # ChatGPT first, so the names it uses are known when matching Google's sources.
    rows = []
    for p in prompts:
        surfaces = {}
        st, slot = surface(by_p[p].get("chatgpt_live") or {"_error": "not run"}, "chatgpt")
        surfaces["chatgpt"] = ({"status": st, "brands": chatgpt_brands(slot, names), "cited_domains": cited_domains(slot)}
                               if st == "ok" else {"status": st, "error": slot if isinstance(slot, str) else ""})
        rows.append({"prompt": p, "surfaces": surfaces})
    for row in rows:
        st, slot = surface(by_p[row["prompt"]].get("ai_overview") or {"_error": "not run"}, "ai_overview")
        if st == "ok":
            row["surfaces"]["ai_overview"] = {"status": st, "brands": aio_brands(slot, names),
                                              "cited_domains": cited_domains(slot)}
        else:
            row["surfaces"]["ai_overview"] = {"status": st, "error": slot if isinstance(slot, str) else ""}

    lb = build_site.aggregate(rows, board.get("category") or "")
    lb.update({"title": board.get("title") or f"Best {board.get('category')} according to AI",
               "date": today.isoformat(), "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
               "region": board.get("region") or "us", "schedule": board.get("schedule"), "demo": False,
               "tracked_brands": [b["name"] for b in board.get("brands") or []],
               "signals": {"chatgpt": "brands named in the answer, in order (position)",
                           "ai_overview": "tracked or ChatGPT-named brands found in cited titles and domains"}})
    return lb


def history_entry(lb, partial=False):
    return {"date": lb["date"], "answers": lb["answers_captured"], "partial": partial,
            "brands": {b["name"]: {"share": b["answer_share"], "rank": b["rank"], "avg_position": b["avg_position"]}
                       for b in lb["brands"]}}


def append_history(history, entry):
    """One entry per date: a re-run on the same day replaces that day's entry."""
    history = [h for h in (history or []) if isinstance(h, dict) and h.get("date") != entry["date"] and not h.get("demo")]
    history.append(entry)
    history.sort(key=lambda h: h.get("date") or "")
    return history


def summary(lb):
    b = lb["brands"]
    if not b:
        return f"No brands named in {lb['answers_captured']} answer(s) captured."
    lead = b[0]
    text = (f"{lead['name']} leads: named in {lead['answers']} of {lb['answers_captured']} answers "
            f"({round(lead['answer_share'] * 100)}%)")
    if len(b) > 1 and b[1]["answers"] == lead["answers"]:
        text = (f"{lead['name']} and {b[1]['name']} are both named in {lead['answers']} of "
                f"{lb['answers_captured']} answers ({round(lead['answer_share'] * 100)}%); {lead['name']} leads "
                "on average position")
    elif len(b) > 1:
        text += f", ahead of {b[1]['name']} ({round(b[1]['answer_share'] * 100)}%)"
    text += f". {len(b)} brands named in total."
    if lb["answers_failed"]:
        text += f" {lb['answers_failed']} answer(s) not captured."
    return text


def write_csv(lb, path):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "brand", "answers", "answer_share", "prompts", "avg_position", "surfaces"])
        for b in lb["brands"]:
            w.writerow([b["rank"], b["name"], b["answers"], b["answer_share"], b["prompts"],
                        "" if b["avg_position"] is None else b["avg_position"], "; ".join(b["surfaces"])])


def render_report(lb, page, calls_run, calls_planned):
    L = [f"# {lb['title']}", "", f"**{summary(lb)}**", "",
         f"{len(lb['prompts'])} prompts · ChatGPT (live) and Google AI Overview · region `{lb['region']}` · "
         f"{lb['date']} · run {lb.get('runs', 1)}. AI answers vary from run to run; this is one sample.", "",
         "| # | Brand | Share of answers | Avg. position (ChatGPT) | Seen on |", "|---|---|---|---|---|"]
    for b in lb["brands"][:25]:
        L.append(f"| {b['rank']} | {b['name']} | {round(b['answer_share'] * 100)}% ({b['answers']} of "
                 f"{lb['answers_captured']}) | {'-' if b['avg_position'] is None else b['avg_position']} | "
                 f"{', '.join(build_site.SURFACE_LABEL.get(s, s) for s in b['surfaces'])} |")
    L += ["", "## Prompt by prompt", ""]
    for p in lb["prompts"]:
        L.append(f"- **{p['prompt']}**")
        for sname, s in p["surfaces"].items():
            label = build_site.SURFACE_LABEL.get(sname, sname)
            if s["status"] == "ok":
                L.append(f"  - {label}: {', '.join(s.get('brands') or []) or '(no tracked brand found)'}")
            elif s["status"] == "no_answer":
                L.append(f"  - {label}: Google showed no AI Overview")
            else:
                L.append(f"  - {label}: no answer captured ({s.get('error') or 'failed'}; refunded)")
    L += ["", "## Notes", "",
          "- ChatGPT gives the order (average position). Google AI Overview adds appearances: tracked or "
          "ChatGPT-named brands found in the titles and domains of its cited sources. Its full answer text "
          "isn't captured, so brands named only in its text are missed.",
          f"- Answers captured: {lb['answers_captured']}. Not captured: {lb['answers_failed']}. "
          f"No AI Overview shown: {lb['no_ai_overview']}."]
    if calls_run < calls_planned:
        L.append(f"- The run stopped early: {calls_run} of {calls_planned} calls ran.")
    L += [f"- Page: `{page}`. Publish the `site/` folder (GitHub Pages workflow: see SETUP.md)."]
    return "\n".join(L) + "\n" + m.footer(SKILL)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", required=True, help="board.json written by init_board.py")
    ap.add_argument("--out", help="Folder for leaderboard.json, history.json and site/ (default: board.json's folder)")
    ap.add_argument("--max-prompts", type=int, default=5, help="Prompts to ask (default 5)")
    m.add_api_args(ap)
    args = ap.parse_args(argv)
    with open(args.board, encoding="utf-8") as f:
        board = json.load(f)
    out = args.out or os.path.dirname(os.path.abspath(args.board))
    prompts = list(dict.fromkeys(p.strip() for p in board.get("prompts") or [] if p.strip()))[: args.max_prompts]
    if not prompts:
        sys.exit("board.json has no prompts. Re-run init_board.py or add them to the \"prompts\" list.")
    board["prompts"] = prompts
    brand = (board.get("brands") or [{}])[0].get("name")  # tracked for mentioned/rank only
    calls = [m.make_call(p, brand, mode, tag=SKILL) for p in prompts for mode in MODES]
    explicit_region = any(a == "--region" or a.startswith("--region=") for a in (argv or sys.argv[1:]))
    if board.get("region") and not explicit_region:
        args.region = board["region"]
    board["region"] = args.region
    results = m.run_plan(calls, args, SKILL, out)
    if results is None:
        return
    lb = build_leaderboard(results, board)
    if not lb["answers_captured"]:
        print("No answers were captured, so the leaderboard was left as it was.", file=sys.stderr)
        sys.exit(1)
    history = append_history(build_site.load_json(os.path.join(out, "history.json"), []),
                             history_entry(lb, partial=len(results) < len(calls) or bool(lb["answers_failed"])))
    lb["runs"] = len(history)
    m.save_json(os.path.join(out, "leaderboard.json"), lb)
    m.save_json(os.path.join(out, "history.json"), history)
    page = build_site.write_site(lb, history, os.path.join(out, "site"))
    write_csv(lb, os.path.join(out, "leaderboard.csv"))
    report = os.path.join(out, "report.md")
    with open(report, "w", encoding="utf-8") as f:
        f.write(render_report(lb, page, len(results), len(calls)))
    print(summary(lb), file=sys.stderr)
    print(f"Page: {page}", file=sys.stderr)
    print(report)


if __name__ == "__main__":
    main()
