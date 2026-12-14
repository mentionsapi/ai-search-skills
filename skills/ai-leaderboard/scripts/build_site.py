#!/usr/bin/env python3
"""
build_site.py - render the leaderboard page (free, no API key).

Turns leaderboard.json (written by collect.py) and history.json into one static file,
site/index.html: inline CSS, no JavaScript, light and dark themes, readable on a phone.
The JSON files are copied next to it so visitors can download the data.

Usage:
  python3 build_site.py --dir runs/ai-leaderboard/crm-for-small-business
  python3 build_site.py --demo --category "CRM for small business" --dir /tmp/preview

--demo renders a clearly labelled demo dataset (made-up brands and numbers) so you can see the page
before spending any credits. The page says "Demo data" at the top.
"""
import argparse
import datetime
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "ai-leaderboard"
SURFACE_LABEL = {"chatgpt": "ChatGPT", "ai_overview": "Google AI Overview"}
SURFACE_SHORT = {"chatgpt": "ChatGPT", "ai_overview": "Google"}
MAX_ROWS = 25


def esc(x):
    return html.escape("" if x is None else str(x), quote=True)


def pct(x):
    return f"{round((x or 0) * 100)}%"


def nice_date(iso):
    try:
        d = datetime.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return esc(iso)
    return f"{d.day} {d.strftime('%b')} {d.year}"


# ─── pieces ───────────────────────────────────────────────────────────────────

def sparkline(values, label):
    """Inline SVG line of answer share over runs. values are 0-1."""
    if len(values) < 2:
        return ""
    w, h, pad = 84, 24, 3
    top = max(max(values), 0.05)
    step = (w - 2 * pad) / (len(values) - 1)
    pts = [(pad + i * step, h - pad - (v / top) * (h - 2 * pad)) for i, v in enumerate(values)]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    lx, ly = pts[-1]
    desc = f"{label}: share of answers over the last {len(values)} runs: " + ", ".join(pct(v) for v in values)
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="{esc(desc)}"><title>{esc(desc)}</title>'
            f'<polyline points="{poly}" fill="none" stroke="currentColor" stroke-width="1.6" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.2" fill="currentColor"/></svg>')


def history_series(history, name, k=12):
    runs = [h for h in (history or []) if isinstance(h, dict)][-k:]
    return [((h.get("brands") or {}).get(name) or {}).get("share", 0.0) for h in runs]


def leaderboard_table(lb, history):
    brands = (lb.get("brands") or [])[:MAX_ROWS]
    show_trend = len([h for h in history or [] if isinstance(h, dict)]) >= 2
    head = ['<th scope="col" class="num">#</th>', '<th scope="col">Brand</th>',
            '<th scope="col">Share of answers</th>', '<th scope="col" class="num">Avg. position</th>',
            '<th scope="col">Seen on</th>']
    if show_trend:
        head.append('<th scope="col">Trend</th>')
    rows = []
    for b in brands:
        share = b.get("answer_share") or 0
        pos = b.get("avg_position")
        seen = " ".join(f'<span class="tag">{esc(SURFACE_SHORT.get(s, s))}</span>' for s in b.get("surfaces") or [])
        cells = [f'<td class="num rank">{esc(b.get("rank"))}</td>',
                 f'<th scope="row" class="brand">{esc(b.get("name"))}</th>',
                 f'<td><span class="share"><span class="bar" aria-hidden="true"><span style="width:'
                 f'{max(2, round(share * 100))}%"></span></span><span class="val">{pct(share)}</span>'
                 f'<span class="sub">{esc(b.get("answers"))} of {esc(lb.get("answers_captured"))}</span></span></td>',
                 f'<td class="num">{"&ndash;" if pos is None else esc(f"{pos:.1f}")}</td>',
                 f'<td class="seen">{seen}</td>']
        if show_trend:
            cells.append(f'<td class="trend">{sparkline(history_series(history, b.get("name")), b.get("name"))}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    if not rows:
        cols = len(head)
        rows.append(f'<tr><td colspan="{cols}" class="empty">No brands were named in the answers captured.</td></tr>')
    caption = (f"Brands named in AI answers about {esc(lb.get('category'))}, ranked by the share of answers "
               "they appear in.")
    return ('<div class="table-wrap"><table class="board"><caption>' + caption + "</caption><thead><tr>"
            + "".join(head) + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


def surface_block(name, s):
    label = SURFACE_LABEL.get(name, name)
    status = (s or {}).get("status", "failed")
    if status == "no_answer":
        body = '<p class="muted">Google showed no AI Overview for this prompt.</p>'
    elif status != "ok":
        body = '<p class="muted">No answer captured this run.</p>'
    else:
        brands = s.get("brands") or []
        if brands:
            tag = "ol" if name == "chatgpt" else "ul"
            body = f"<{tag}>" + "".join(f"<li>{esc(b)}</li>" for b in brands) + f"</{tag}>"
        else:
            body = '<p class="muted">No tracked brand found.</p>'
        domains = s.get("cited_domains") or []
        if domains:
            body += ('<p class="cites">Cited: ' + ", ".join(esc(d) for d in domains[:6])
                     + (f" +{len(domains) - 6}" if len(domains) > 6 else "") + "</p>")
    return f'<div class="surface"><h3>{esc(label)}</h3>{body}</div>'


def prompt_details(lb):
    out = []
    for p in lb.get("prompts") or []:
        surfaces = p.get("surfaces") or {}
        names = set()
        for s in surfaces.values():
            names.update(s.get("brands") or [])
        out.append('<details><summary><span class="q">' + esc(p.get("prompt")) + '</span><span class="count">'
                   + f"{len(names)} brand{'s' if len(names) != 1 else ''}</span></summary>"
                   + '<div class="surfaces">'
                   + "".join(surface_block(n, surfaces.get(n)) for n in lb.get("surfaces") or surfaces)
                   + "</div></details>")
    return "".join(out)


def methodology(lb):
    prompts = "".join(f"<li>{esc(p.get('prompt'))}</li>" for p in lb.get("prompts") or [])
    meta = []
    if lb.get("answers_failed"):
        meta.append(f"{lb['answers_failed']} answer(s) could not be captured this run and are left out.")
    if lb.get("no_ai_overview"):
        meta.append(f"Google showed no AI Overview for {lb['no_ai_overview']} prompt(s); those don't count as answers.")
    runs = lb.get("runs") or 1
    return f"""
<p>Each run asks the same prompts once on each surface, in the <strong>{esc((lb.get('region') or 'us').upper())}</strong> region.
This run: {nice_date(lb.get('date'))}. Runs so far: {esc(runs)}.</p>
<h3>Prompts</h3>
<ol class="prompts">{prompts}</ol>
<h3>Which surface gives which signal</h3>
<ul>
<li><strong>ChatGPT</strong> (live answers): the brands ChatGPT named, in the order it named them. This is where the
<em>average position</em> comes from (1 = named first).</li>
<li><strong>Google AI Overview</strong>: brands from the tracked list, or named by ChatGPT, that appear in the titles or
domains of the sources the AI Overview cites, including its product cards. Google's full answer text is not captured,
so a brand named only in the body of an AI Overview is missed. Google AI Overview adds appearances, not positions.</li>
</ul>
<h3>How the table is calculated</h3>
<ul>
<li><strong>Share of answers</strong>: answers the brand appears in, divided by all answers captured this run
({esc(lb.get('answers_captured'))}). One prompt on one surface is one answer.</li>
<li><strong>Rank</strong>: by share of answers, then by average position.</li>
<li>Name variants are merged (for example "HubSpot CRM" and "HubSpot").</li>
</ul>
<p>{' '.join(esc(x) for x in meta)}</p>
<p class="caveat">AI answers vary from run to run, by location and by account. This is a sample of what the assistants
said on the day, not a full census and not a quality rating of the products.</p>"""


CSS = """
:root{--bg:#fbfbfa;--fg:#1c1c1a;--muted:#6b6b66;--line:#e4e3df;--soft:#f1f0ec;--accent:#2f6f5e;--bar:#2f6f5e;
--warn-bg:#fff4d6;--warn-fg:#6b4e00;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--fg:#ecebe6;--muted:#a3a29b;--line:#2c2c29;--soft:#1d1d1b;
--accent:#7cc4ad;--bar:#5fae96;--warn-bg:#3a3010;--warn-fg:#f3d98a}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,
"Helvetica Neue",Arial,sans-serif;font-feature-settings:"kern"}
a{color:var(--accent);text-underline-offset:2px}
a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:2px}
.wrap{max-width:860px;margin:0 auto;padding:0 20px}
.skip{position:absolute;left:-999px;top:0}.skip:focus{left:12px;top:12px;background:var(--bg);padding:6px 10px}
header{padding:48px 0 8px}
.eyebrow{margin:0 0 8px;color:var(--muted);font-size:.8rem;letter-spacing:.08em;text-transform:uppercase}
h1{margin:0 0 12px;font-size:clamp(1.7rem,4.2vw,2.5rem);line-height:1.15;letter-spacing:-.015em;font-weight:700}
.lede{margin:0;color:var(--muted);max-width:62ch;font-size:1.05rem}
.demo{margin:20px 0 0;padding:10px 14px;border-radius:6px;background:var(--warn-bg);color:var(--warn-fg);font-size:.95rem}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,150px));gap:12px 24px;margin:28px 0 0;padding:16px 0 0;
border-top:1px solid var(--line)}
.stats dt{color:var(--muted);font-size:.8rem}
.stats dd{margin:2px 0 0;font-size:1.35rem;font-weight:600;font-variant-numeric:tabular-nums}
section{padding:36px 0 4px}
h2{font-size:1.25rem;margin:0 0 14px;letter-spacing:-.005em}
h3{font-size:1rem;margin:22px 0 8px}
.table-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid var(--line);border-radius:8px}
table{border-collapse:collapse;width:100%;min-width:560px;font-variant-numeric:tabular-nums}
caption{text-align:left;padding:12px 14px 4px;color:var(--muted);font-size:.85rem}
th,td{padding:11px 14px;text-align:left;vertical-align:middle;border-top:1px solid var(--line)}
thead th{border-top:0;font-size:.78rem;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
tbody tr:hover{background:var(--soft)}
.num{text-align:right;width:1%;white-space:nowrap}
.rank{color:var(--muted)}
.brand{font-weight:600}
.share{display:flex;align-items:center;gap:10px;white-space:nowrap}
.bar{display:inline-block;width:110px;height:8px;border-radius:4px;background:var(--soft);overflow:hidden;flex:none}
.bar span{display:block;height:100%;background:var(--bar);border-radius:4px}
.val{font-weight:600;min-width:3ch}.sub{color:var(--muted);font-size:.82rem}
.seen{white-space:nowrap}
.tag{display:inline-block;margin:1px 4px 1px 0;padding:1px 7px;border:1px solid var(--line);border-radius:999px;
font-size:.78rem;color:var(--muted);white-space:nowrap}
.trend{color:var(--accent)}.spark{display:block}
.empty{color:var(--muted);text-align:center;padding:28px}
.note,.muted,.cites,.caveat{color:var(--muted)}.note{font-size:.88rem;margin:10px 2px 0}
details{border:1px solid var(--line);border-radius:8px;margin:0 0 10px;background:var(--bg)}
summary{cursor:pointer;padding:12px 14px;display:flex;justify-content:space-between;gap:16px;list-style:none}
summary::-webkit-details-marker{display:none}
summary .q{font-weight:600}summary .q::before{content:"+";display:inline-block;width:1.1em;color:var(--muted)}
details[open] summary .q::before{content:"\\2212"}
summary .count{color:var(--muted);font-size:.88rem;white-space:nowrap}
.surfaces{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:4px 24px;padding:0 14px 12px 32px}
.surface h3{margin:8px 0 6px;font-size:.85rem;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.surface ol,.surface ul{margin:0;padding-left:1.3em}.cites{font-size:.85rem;overflow-wrap:anywhere}
.prompts li{margin:2px 0}
.caveat{border-left:3px solid var(--line);padding-left:12px}
footer{margin:48px 0 0;padding:20px 0 40px;border-top:1px solid var(--line);color:var(--muted);font-size:.9rem}
footer p{margin:4px 0}
@media (max-width:560px){header{padding-top:28px}.bar{width:56px}th,td{padding:10px}.sub{display:none}
table{min-width:520px}}
@media print{.skip{display:none}details{break-inside:avoid}}
"""


def render(lb, history=None):
    """The whole page as one HTML string. lb is the leaderboard dict; history a list of runs."""
    history = history or []
    category = lb.get("category") or "this category"
    title = lb.get("title") or f"Best {category} according to AI"
    weekly = lb.get("schedule") == "weekly"
    n_brands = len(lb.get("brands") or [])
    lede = (f"Which brands ChatGPT and Google's AI Overview name when people ask about {esc(category)}. "
            + ("Updated weekly. " if weekly else "") + f"Last run {nice_date(lb.get('date'))}.")
    demo = ('<p class="demo" role="note"><strong>Demo data.</strong> The brands and numbers on this page are made '
            "up to show the layout. Run <code>collect.py</code> to measure real AI answers.</p>"
            if lb.get("demo") else "")
    attribution = m.site_url(SKILL, "leaderboard")
    repo = f"{m.REPO}/tree/main/skills/{SKILL}"
    top = (lb.get("brands") or [{}])[0].get("name") if n_brands else None
    description = (f"{'Demo: ' if lb.get('demo') else ''}Which brands ChatGPT and Google's AI Overview recommend for "
                   f"{category}." + (f" {top} leads this run." if top else ""))
    has_history = len([h for h in history if isinstance(h, dict)]) >= 2
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(('Demo: ' if lb.get('demo') else '') + title)}</title>
<meta name="description" content="{esc(description)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta name="generator" content="ai-leaderboard (MentionsAPI)">
<style>{CSS}</style>
</head>
<body>
<a class="skip" href="#board">Skip to the leaderboard</a>
<div class="wrap">
<header>
<p class="eyebrow">AI recommendation leaderboard</p>
<h1>{esc(title)}</h1>
<p class="lede">{lede}</p>
{demo}
<dl class="stats">
<div><dt>Prompts</dt><dd>{esc(len(lb.get('prompts') or []))}</dd></div>
<div><dt>Answers captured</dt><dd>{esc(lb.get('answers_captured', 0))}</dd></div>
<div><dt>Brands named</dt><dd>{esc(n_brands)}</dd></div>
<div><dt>Runs</dt><dd>{esc(lb.get('runs') or 1)}</dd></div>
</dl>
</header>
<main>
<section id="board" aria-labelledby="h-board">
<h2 id="h-board">Leaderboard</h2>
{leaderboard_table(lb, history)}
<p class="note">Share of answers: how many of the captured answers name the brand.
Average position: where ChatGPT named it (1 = first).{' Trend: share of answers over recent runs.' if has_history else ''}</p>
</section>
<section id="prompts" aria-labelledby="h-prompts">
<h2 id="h-prompts">Prompt by prompt</h2>
{prompt_details(lb)}
</section>
<section id="method" aria-labelledby="h-method">
<h2 id="h-method">Methodology</h2>
{methodology(lb)}
</section>
<section id="data" aria-labelledby="h-data">
<h2 id="h-data">Data</h2>
<p>Download the numbers behind this page: <a href="leaderboard.json" download>leaderboard.json</a>
(this run) and <a href="history.json" download>history.json</a> (every run).</p>
</section>
</main>
<footer>
<p>Data: <a href="{esc(attribution)}">MentionsAPI</a>. Built with <a href="{esc(repo)}">ai-leaderboard</a>, a free open-source agent skill.</p>
<p>Not affiliated with OpenAI or Google. Product names belong to their owners.</p>
</footer>
</div>
</body>
</html>
"""


# ─── demo data ────────────────────────────────────────────────────────────────

DEMO_BRANDS = ["Northwind", "Contoso", "Fabrikam", "Tailspin", "Litware", "Adatum", "Wingtip", "Proseware"]


def default_prompts(category):
    """5 prompts from templates. "CRM for small business" -> "best CRM for small business", ..."""
    parts = re.split(r"\s+for\s+", category.strip(), maxsplit=1, flags=re.I)
    core, ctx = (parts[0], parts[1]) if len(parts) == 2 and all(parts) else (category.strip(), None)
    f = f" for {ctx}" if ctx else ""
    return [f"best {core}{f}", f"which {core} do you recommend{f}", f"most popular {core}{f}",
            f"best affordable {core}{f}", f"easiest {core} to set up{f}"]


def demo_data(category="CRM for small business", runs=6, today=None, prompts=None):
    """A clearly fake leaderboard plus history so the page can be previewed for free."""
    today = today or datetime.date.today()
    prompts = list(prompts or default_prompts(category))[:5]
    # Fixed, made-up appearance pattern: brand i appears in prompts where (i + p) % k != 0.
    plist = []
    for p, text in enumerate(prompts):
        gpt = [b for i, b in enumerate(DEMO_BRANDS[:6]) if (i + p) % 4 != 3][:5]
        if p % 2:
            gpt = gpt[1:] + gpt[:1]
        aio_status = "no_answer" if p == 4 else "ok"
        aio = [b for i, b in enumerate(DEMO_BRANDS) if (i * 3 + p) % 5 < 2][:4] if aio_status == "ok" else []
        plist.append({"prompt": text, "surfaces": {
            "chatgpt": {"status": "ok", "brands": gpt, "cited_domains": ["example.com", "example.org"]},
            "ai_overview": {"status": aio_status, "brands": aio,
                            "cited_domains": ["example.net"] if aio_status == "ok" else []}}})
    lb = aggregate(plist, category)
    lb.update({"demo": True, "date": today.isoformat(), "region": "us", "schedule": "weekly", "runs": runs,
               "title": f"Best {category} according to AI"})
    history = []
    for r in range(runs):
        d = today - datetime.timedelta(days=7 * (runs - 1 - r))
        brands = {}
        for b in lb["brands"]:
            i = DEMO_BRANDS.index(b["name"])
            wobble = ((i * 5 + r * 3) % 7 - 3) * 0.04  # made-up week-to-week movement
            trend = (i % 3 - 1) * 0.05 * (runs - 1 - r)  # some brands rising, some falling
            share = b["answer_share"] if r == runs - 1 else b["answer_share"] + wobble + trend
            share = round(min(1.0, max(0.0, share)), 3)
            brands[b["name"]] = {"share": share, "rank": b["rank"], "avg_position": b["avg_position"]}
        history.append({"date": d.isoformat(), "answers": lb["answers_captured"], "brands": brands, "demo": True})
    return lb, history


def aggregate(prompts, category):
    """Rank brands from per-prompt surface results. Shared by collect.py and the demo.

    prompts: [{"prompt", "surfaces": {surface: {"status", "brands": [ordered names], ...}}}]
    """
    answers = failed = no_aio = 0
    stats = {}
    for p in prompts:
        for sname, s in (p.get("surfaces") or {}).items():
            st = s.get("status")
            if st == "no_answer":
                no_aio += 1
                continue
            if st != "ok":
                failed += 1
                continue
            answers += 1
            for pos, name in enumerate(s.get("brands") or [], 1):
                b = stats.setdefault(name, {"name": name, "answers": 0, "prompts": set(), "positions": [],
                                            "surfaces": set()})
                b["answers"] += 1
                b["prompts"].add(p.get("prompt"))
                b["surfaces"].add(sname)
                if sname == "chatgpt":
                    b["positions"].append(pos)
    order = ["chatgpt", "ai_overview"]
    brands = []
    for b in stats.values():
        brands.append({
            "name": b["name"], "answers": b["answers"],
            "answer_share": round(b["answers"] / answers, 3) if answers else 0.0,
            "prompts": len(b["prompts"]),
            "avg_position": round(sum(b["positions"]) / len(b["positions"]), 2) if b["positions"] else None,
            "surfaces": sorted(b["surfaces"], key=lambda s: order.index(s) if s in order else 9),
        })
    brands.sort(key=lambda b: (-b["answers"], b["avg_position"] if b["avg_position"] is not None else 99,
                               b["name"].lower()))
    for i, b in enumerate(brands, 1):
        b["rank"] = i
    return {"schema": 1, "category": category, "surfaces": order, "prompts": prompts, "brands": brands,
            "answers_captured": answers, "answers_failed": failed, "no_ai_overview": no_aio}


# ─── files ────────────────────────────────────────────────────────────────────

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_site(lb, history, site_dir):
    """Write index.html plus downloadable copies of the data. Returns the index path."""
    os.makedirs(site_dir, exist_ok=True)
    path = os.path.join(site_dir, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(lb, history))
    m.save_json(os.path.join(site_dir, "leaderboard.json"), lb)
    m.save_json(os.path.join(site_dir, "history.json"), history or [])
    nojekyll = os.path.join(site_dir, ".nojekyll")
    if not os.path.exists(nojekyll):
        open(nojekyll, "w").close()
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=".", help="Board folder with leaderboard.json and history.json (default .)")
    ap.add_argument("--site", help="Where to write the page (default <dir>/site)")
    ap.add_argument("--demo", action="store_true", help="Render a labelled demo dataset instead of real data")
    ap.add_argument("--category", help="Category for the demo (default: board.json's, else 'CRM for small business')")
    args = ap.parse_args(argv)
    site = args.site or os.path.join(args.dir, "site")
    if args.demo:
        board = load_json(os.path.join(args.dir, "board.json"), {}) or {}
        category = args.category or board.get("category") or "CRM for small business"
        lb, history = demo_data(category, prompts=None if args.category else board.get("prompts"))
        if board.get("title") and not args.category:
            lb["title"] = board["title"]
    else:
        lb = load_json(os.path.join(args.dir, "leaderboard.json"))
        if not lb:
            sys.exit(f"No leaderboard.json in {args.dir}. Run collect.py first, or add --demo to preview the page.")
        history = load_json(os.path.join(args.dir, "history.json"), []) or []
    path = write_site(lb, history, site)
    print(path)


if __name__ == "__main__":
    main()
