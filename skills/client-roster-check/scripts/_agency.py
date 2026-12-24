# GENERATED from shared/agency_kit.py by tools/sync_client.py. Do not edit.
"""Shared by the agency skills: ai-visibility-report, client-roster-check and pitch-check.

Source of truth: shared/agency_kit.py. `python3 tools/sync_client.py` copies it into those skills as
scripts/_agency.py so each skill folder stays self-contained. Don't edit the copies.

Python 3.9+ standard library only.

What lives here is everything the three skills must agree on:
- how one engine's part of a check is read, and which answers count towards a total;
- the wording for missing data ("no answer captured" is never "not named");
- the cost of a full run and what it needs, shown before anything is spent;
- the white-label HTML page: one file, inline CSS, no JavaScript, no external requests, and every
  value escaped unless it was built here.
"""

import csv
import datetime
import html
import io
import os
import re
import statistics
import time

import _mentionsapi as m

# One all_live check asks these six engines. Order is the column order in every report.
ENGINES = [
    ("chatgpt", "ChatGPT"),
    ("gemini", "Gemini"),
    ("perplexity", "Perplexity"),
    ("ai_overview", "Google AI Overview"),
    ("ai_mode", "Google AI Mode"),
    ("bing_copilot", "Microsoft Copilot"),
]
GROK = ("grok", "Grok")
# The one engine that also reports which brands an answer names. Live Gemini, Perplexity, Google
# and Copilot answers come without that list.
ENTITY_ENGINES = ("chatgpt",)
MODE = "all_live"
CHECK = m.COST[MODE]
GROK_CHECK = m.COST["grok_live"]
MAX_QUESTION = 480
MAX_BRAND = 100

# Cell states. "named" and "absent" are answers; the rest are missing data and never enter a total.
ANSWERED = ("named", "absent")
WORDS = {
    "named": "named",
    "absent": "not named",
    "no_answer": "no AI answer shown",
    "failed": "no answer captured",
    "running": "still running",
    "not_run": "not run",
}
CSV_STATUS = {
    "named": "named",
    "absent": "not_named",
    "no_answer": "no_ai_answer_shown",
    "failed": "no_answer_captured",
    "running": "still_running",
    "not_run": "not_run",
}


# ─── reading a check ──────────────────────────────────────────────────────────

def empty_cell(state):
    return {"state": state, "rank": None, "context": "", "citations": [], "entities": [], "fan_out": []}


def cell(resp, slot):
    """What one engine said in one check.

    state is "named" or "absent" when the engine answered, "no_answer" when it showed no AI answer
    for the question, "failed" when its answer could not be captured, "running" when the check has
    not finished, "not_run" when the check was never started (out of credits, run stopped).
    """
    if not isinstance(resp, dict) or "_error" in resp:
        kind = resp.get("_state") if isinstance(resp, dict) else None
        return empty_cell({"running": "running", "not_run": "not_run", "out_of_credits": "not_run"}
                          .get(kind, "failed"))
    prov = (resp.get("providers") or {}).get(slot)
    if not isinstance(prov, dict):
        return empty_cell("failed")
    if prov.get("surface_present") is False:
        return empty_cell("no_answer")
    out = empty_cell("named" if prov.get("mentioned") else "absent")
    rank = prov.get("rank")
    if out["state"] == "named" and isinstance(rank, (int, float)) and not isinstance(rank, bool) and rank >= 1:
        out["rank"] = int(rank)
    out["context"] = re.sub(r"\s+", " ", str(prov.get("context") or "")).strip()
    for c in m.citations(prov):
        url = str(c.get("url") or "")
        if safe_url(url):
            out["citations"].append({"url": url, "title": re.sub(r"\s+", " ", str(c.get("title") or "")).strip(),
                                     "domain": m.host(url)})
    if slot in ENTITY_ENGINES:
        for e in prov.get("brand_entities") or []:
            if isinstance(e, dict) and str(e.get("name") or "").strip():
                out["entities"].append({"name": str(e["name"]).strip(), "domain": m.host(str(e.get("domain") or ""))})
    out["fan_out"] = [str(q) for q in (prov.get("fan_out") or []) if isinstance(q, str) and q.strip()]
    return out


def cells(resp, engines=None):
    """{slot: cell} for one check."""
    return {slot: cell(resp, slot) for slot, _ in (engines or ENGINES)}


def tally(cell_list):
    t = {k: 0 for k in WORDS}
    for c in cell_list:
        t[c["state"]] += 1
    t["answered"] = t["named"] + t["absent"]
    return t


def of(t):
    """"4 of 6": counts, because the numbers are small."""
    return f"{t['named']} of {t['answered']}"


def share(t, floor=20):
    """A percentage, only once there are enough answers for one to mean something."""
    if t["answered"] < floor:
        return ""
    return f"{round(100 * t['named'] / t['answered'])}%"


def typical_position(cell_list):
    """Median position over the answers that named the brand. None when there is none."""
    ranks = [c["rank"] for c in cell_list if c["state"] == "named" and c.get("rank")]
    return statistics.median(ranks) if ranks else None


def best_position(by_engine):
    """(rank, slot) of the best position in {slot: cell} or [(slot, cell)], or (None, None)."""
    pairs = by_engine.items() if isinstance(by_engine, dict) else by_engine
    ranked = [(c["rank"], slot) for slot, c in pairs if c["state"] == "named" and c.get("rank")]
    return min(ranked) if ranked else (None, None)


def fmt_pos(x):
    if x is None:
        return ""
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}"


def missing_note(t):
    """One sentence on the answers that are not in the totals, or ""."""
    parts = []
    if t["failed"]:
        parts.append(f"{t['failed']} could not be captured")
    if t["no_answer"]:
        parts.append(f"{t['no_answer']} showed no AI answer for the question")
    if t["running"]:
        parts.append(f"{t['running']} had not finished")
    if t["not_run"]:
        parts.append(f"{t['not_run']} were not run")
    if not parts:
        return ""
    return "Not in the totals: " + join(parts) + "."


def cell_text(c):
    if c["state"] == "named":
        return f"#{c['rank']}" if c.get("rank") else "named"
    return WORDS[c["state"]]


# ─── brand names ──────────────────────────────────────────────────────────────

_GENERIC = {"inc", "llc", "ltd", "co", "corp", "company", "the", "app", "software", "hq", "io", "ai",
            "crm", "group", "gmbh", "plc"}


def brand_key(name):
    """A key that treats "Acme", "acme crm" and "Acme, Inc." as the same brand."""
    words = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split()
    while len(words) > 1 and words[-1] in _GENERIC:
        words.pop()
    return "".join(words)


def same_brand(entity, brand, domain=""):
    """entity is {"name", "domain"} from an answer; brand/domain are what the user typed."""
    if brand_key(entity.get("name")) and brand_key(entity.get("name")) == brand_key(brand):
        return True
    return bool(domain and entity.get("domain") and m.same_site(entity["domain"], domain))


def others_named(cell_list, brand, domain=""):
    """Brands other than `brand` that the answers named: [(display name, answers naming it)], most
    named first. Only ChatGPT cells carry this, so pass those."""
    seen, spell = {}, {}
    for c in cell_list:
        keys = set()
        for e in c.get("entities") or []:
            k = brand_key(e["name"])
            if not k or same_brand(e, brand, domain) or k in keys:
                continue
            keys.add(k)
            spell.setdefault(k, {}).setdefault(e["name"], 0)
            spell[k][e["name"]] += 1
        for k in keys:
            seen[k] = seen.get(k, 0) + 1
    rows = [(max(spell[k].items(), key=lambda kv: (kv[1], kv[0]))[0], n) for k, n in seen.items()]
    return sorted(rows, key=lambda r: (-r[1], r[0].lower()))


# ─── sources ──────────────────────────────────────────────────────────────────

def page_key(url):
    """Same page, whatever the tracking parameters or trailing slash."""
    u = re.sub(r"[#?].*$", "", url.strip())
    u = re.sub(r"^https?://(www\.)?", "", u, flags=re.I)
    return u.rstrip("/").lower()


def source_counts(cell_list, own_domain=""):
    """Count sources over answers. Each domain and each page counts once per answer.

    Returns dict(with_sources, own, domains[(domain, n)], pages[{url, title, domain, n}]) where
    pages and domains leave the client's own site out and `own` is the number of answers citing it.
    """
    domains, pages, own, with_sources = {}, {}, 0, 0
    for c in cell_list:
        if c["state"] not in ANSWERED or not c["citations"]:
            continue
        with_sources += 1
        seen_d, seen_p, cited_own = set(), set(), False
        for s in c["citations"]:
            if own_domain and m.same_site(s["domain"], own_domain):
                cited_own = True
                continue
            if s["domain"] and s["domain"] not in seen_d:
                seen_d.add(s["domain"])
                domains[s["domain"]] = domains.get(s["domain"], 0) + 1
            k = page_key(s["url"])
            if k and k not in seen_p:
                seen_p.add(k)
                p = pages.setdefault(k, {"url": s["url"], "title": s["title"], "domain": s["domain"], "n": 0})
                p["n"] += 1
                if not p["title"] and s["title"]:
                    p["title"] = s["title"]
        own += 1 if cited_own else 0
    return {
        "with_sources": with_sources,
        "own": own,
        "domains": sorted(domains.items(), key=lambda kv: (-kv[1], kv[0])),
        "pages": sorted(pages.values(), key=lambda p: (-p["n"], p["url"])),
    }


def safe_url(url):
    return url if re.match(r"^https?://[^\s\"'<>]+$", url or "", re.I) else ""


# ─── input ────────────────────────────────────────────────────────────────────

def read_questions(path):
    """One question per line. Blank lines and lines starting with # are skipped; list markers
    ("- ", "3. ") are dropped."""
    out = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            q = line.strip()
            if not q or q.startswith("#"):
                continue
            out.append(re.sub(r"^(?:[-*\u2022]\s+|\d{1,3}[.)]\s+)", "", q))
    return out


def clean_questions(items):
    """Trim, collapse spaces and drop repeats, keeping order."""
    out, seen = [], set()
    for q in items:
        q = re.sub(r"\s+", " ", q or "").strip()
        if q and m.norm(q) not in seen:
            seen.add(m.norm(q))
            out.append(q)
    return out


def question_problems(q):
    """Reasons the API would refuse this question. Empty when it is fine."""
    if len(q) > MAX_QUESTION:
        return [f"is {len(q)} characters; the limit is {MAX_QUESTION}"]
    return []


def question_notes(q, brand):
    """Things worth a second look. They don't stop a run."""
    notes = []
    if brand and m.mentions(q, brand):
        notes.append("names the brand, so engines will repeat it; use what a buyer asks before they know the brand")
    if len(q.split()) < 4:
        notes.append("is very short; buyers ask AI assistants full questions")
    return notes


def clean_name(text, limit=MAX_BRAND):
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


def region_code(value):
    """The country to ask from, as a two-letter code in lower case. "" when the value cannot be one."""
    code = (value or "").strip().lower()
    return code if re.match(r"^[a-z]{2}$", code) else ""


# ─── run folders ──────────────────────────────────────────────────────────────

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def today():
    return time.strftime("%Y-%m-%d")


def _has_checks_to_collect(folder):
    state = m._read_json(os.path.join(folder, ".mentionsapi-cache", m.STATE_FILE), {})
    return isinstance(state, dict) and any(isinstance(v, dict) and v.get("check_id") for v in state.values())


def run_folder(root, date, skill=""):
    """(folder, date) for this run: root/<date>. A run started yesterday that still has checks to
    collect is carried on in its own folder, so a run that crosses midnight is not bought twice."""
    try:
        before = (datetime.date.fromisoformat(date) - datetime.timedelta(days=1)).isoformat()
    except ValueError:
        before = ""
    here = os.path.join(root, date)
    if before and not os.path.isdir(here) and _has_checks_to_collect(os.path.join(root, before)):
        m.eprint(f"[{skill}] Carrying on with the run started on {before}: it has checks to collect.")
        return os.path.join(root, before), before
    return here, date


def earlier_runs(root, date, filename):
    """[(date, path)] of dated runs under root from before `date` that hold `filename`, newest first."""
    out = []
    if os.path.isdir(root):
        for name in os.listdir(root):
            path = os.path.join(root, name, filename)
            if _DATE.match(name) and name < date and os.path.isfile(path):
                out.append((name, path))
    return sorted(out, reverse=True)


# ─── cost of a full run ───────────────────────────────────────────────────────

BILLING_URL = "https://mentionsapi.com/app/billing"
MONTHLY = {"price": 5, "credits": 1000, "topup": 4}
ANNUAL = {"price": 54, "credits": 12000, "topup": 3}


def _packs(credits, included):
    return max(0, -(-(credits - included) // 1000))


def _with_packs(plan, name, credits):
    n = _packs(credits, plan["credits"])
    each = " each" if n != 1 else ""
    return (f"{name} plus {n} top-up pack{'s' if n != 1 else ''} of 1,000 credits at ${plan['topup']}{each} "
            f"(${plan['price'] + plan['topup'] * n} in all)")


def plan_advice(credits):
    """What a run of this many credits needs, with the arithmetic done."""
    n = f"{credits:,}"
    monthly = "the $5 Monthly plan (1,000 credits a month)"
    annual = "the $54 Annual plan (12,000 credits up front)"
    if credits <= m.FREE_CREDITS:
        return f"{n} credits: fits in the {m.FREE_CREDITS} free credits a new account gets."
    if credits <= MONTHLY["credits"]:
        return f"{n} credits: covered by {monthly}."
    if credits <= ANNUAL["credits"]:
        return f"{n} credits: {_with_packs(MONTHLY, monthly, credits)}, or {annual}."
    return (f"{n} credits: {_with_packs(MONTHLY, monthly, credits)}, or "
            f"{_with_packs(ANNUAL, annual, credits)}.")


PLAN_NOTE = (f"Free accounts get {m.FREE_CREDITS} credits once and cannot buy top-ups. "
             f"Plans and top-ups: {BILLING_URL}")


def saved_credits(calls, region, out_dir):
    """Credits' worth of these calls that already have a saved result in out_dir."""
    cache_dir = os.path.join(out_dir, ".mentionsapi-cache")
    done, total = set(), 0
    for c in calls:
        path = m._cache_path(cache_dir, m.check_payload(c, region))
        if path not in done and os.path.exists(path):
            done.add(path)
            total += m.call_cost(c)
    return total


def explain_full_run(skill, what, calls, args, out_dir, preview=True):
    """Say what the full run costs and needs. Printed on every preview and every --full dry run."""
    total = m.plan_cost(calls)
    saved = 0 if getattr(args, "no_cache", False) else saved_credits(calls, args.region, out_dir)
    if saved >= total:
        saved = 0
    if preview:
        m.eprint(f"[{skill}] The full {what}: {plural(len(calls), 'check')}, {total:,} credits.")
        if saved:
            m.eprint(f"[{skill}] Run it today and what is already saved in this folder is reused "
                     f"({saved:,} credits), so {total - saved:,} are still to be charged.")
    m.eprint(f"[{skill}] {plan_advice(total - saved)}")
    m.eprint(f"[{skill}] {PLAN_NOTE}")
    if preview:
        m.eprint(f"[{skill}] To run it: add --full --max-credits {total}")
    elif total > args.max_credits:
        m.eprint(f"[{skill}] To run it: drop --dry-run and add --max-credits {total}")


def explain_stops(skill, results):
    """After a run: say plainly what is missing and how to get it."""
    if results.out_of_credits:
        m.eprint(f"[{skill}] The account ran out of credits part-way. Everything captured is in the files; "
                 f"the rest is marked \"not run\". {PLAN_NOTE}")


# ─── text ─────────────────────────────────────────────────────────────────────

def join(items, last="and"):
    items = [str(i) for i in items if str(i)]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {last} " + items[-1]


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def clip(text, n=160):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + "\u2026"


def method_lines(date, region, engines, brand, extra=()):
    """The Method and limits note every client-facing file ends with. No tool or supplier names."""
    lines = [
        f"Asked on {date}, region {region.upper()}. Each question was put once to "
        f"{join(label for _, label in engines)}.",
        "One sample per engine. AI answers change between days, places and people, so one run is a "
        "snapshot. The direction across several runs says more than any single one.",
        f"\"Named\" means the answer mentioned {brand} by name. Position is the brand's place in the "
        "order the answer presents brands (1 is first). It shows order, not a recommendation.",
        "\"No answer captured\" means the engine could not be read at that moment. Those are left out "
        "of every total and never counted as \"not named\". \"No AI answer shown\" means the engine "
        "gave no AI answer for that question; it is reported separately.",
    ]
    lines += list(extra)
    lines.append("Not measured: the full wording of each answer, tone or sentiment, other countries or "
                 "languages, signed-in or personalised results, and clicks or traffic.")
    return lines


# ─── markdown and csv ─────────────────────────────────────────────────────────

def md(x):
    """A value made safe for a Markdown table cell or line."""
    text = re.sub(r"\s+", " ", "" if x is None else str(x)).strip()
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def md_table(head, rows):
    out = ["| " + " | ".join(md(h) for h in head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    out += ["| " + " | ".join(md(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def md_link(title, url):
    url = safe_url(url)
    label = md(title or url).replace("[", "(").replace("]", ")")
    return f"[{label}]({url.replace(')', '%29').replace('(', '%28')})" if url else label


def csv_text(head, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    for row in rows:
        w.writerow(["" if v is None else v for v in row])
    return buf.getvalue()


def write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ─── html ─────────────────────────────────────────────────────────────────────

class Raw(str):
    """HTML built here. Anything that is not Raw is escaped before it reaches the page."""


def h(x):
    return x if isinstance(x, Raw) else Raw(html.escape("" if x is None else str(x), quote=True))


def tag(name, *content, **attrs):
    attr = "".join(f' {k.rstrip("_").replace("_", "-")}="{h(v)}"' for k, v in attrs.items() if v not in (None, ""))
    return Raw(f"<{name}{attr}>{''.join(h(c) for c in content)}</{name}>")


def link(title, url):
    url = safe_url(url)
    return tag("a", title or url, href=url, rel="noopener noreferrer") if url else h(title)


def cell_html(c):
    cls = {"named": "named", "absent": "absent"}.get(c["state"], "none")
    label = cell_text(c)
    return tag("span", label[0].upper() + label[1:] if c["state"] != "named" or not c.get("rank") else label,
               class_=f"c {cls}")


def table(head, rows, cls=""):
    thead = tag("thead", tag("tr", *[tag("th", x, scope="col") for x in head]))
    body = [tag("tr", *[tag("th" if i == 0 else "td", x, **({"scope": "row"} if i == 0 else {}))
                        for i, x in enumerate(row)]) for row in rows]
    return tag("div", tag("table", thead, tag("tbody", *body), class_=cls), class_="scroll")


def bullets(items, cls=""):
    return tag("ul", *[tag("li", i) for i in items], class_=cls) if items else Raw("")


def section(title, *content, note=""):
    parts = [tag("h2", title)]
    if note:
        parts.append(tag("p", note, class_="note"))
    return tag("section", *(parts + list(content)))


CSS = """
:root{--ink:#17212b;--soft:#4f5b66;--line:#dde2e7;--wash:#f4f6f8;--yes:#0b6339;--yes-bg:#e2f3e8;
--no:#9a2c22;--no-bg:#fbeae7;--na:#5d6770;--na-bg:#eceff2;--mark:#1d3b63}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#fff;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Helvetica,Arial,sans-serif}
.sheet{max-width:1000px;margin:0 auto;padding:44px 28px 60px}
header{border-bottom:2px solid var(--ink);padding-bottom:18px;margin-bottom:26px}
.eyebrow{font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--soft);margin:0 0 10px}
h1{font:600 34px/1.15 Georgia,"Times New Roman",serif;margin:0 0 6px;letter-spacing:-.01em}
.meta{color:var(--soft);margin:0;font-size:14px}
.preview{background:#fff7e0;border:1px solid #e6cf8a;border-radius:6px;padding:10px 14px;margin:0 0 22px;
font-size:14px}
.headline{background:var(--wash);border-left:4px solid var(--mark);padding:20px 22px;margin:0 0 30px}
.headline .big{font:600 30px/1.2 Georgia,"Times New Roman",serif;margin:0 0 6px}
.headline p{margin:0;color:var(--soft)}
.headline .big{color:var(--ink)}
.headline .big b{color:var(--mark)}
section{margin:0 0 34px}
h2{font:600 21px/1.25 Georgia,"Times New Roman",serif;margin:0 0 10px;padding-top:4px}
h3{font-size:15px;margin:18px 0 6px}
p{margin:0 0 10px}
.note{color:var(--soft);font-size:13.5px;margin:0 0 12px}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13.5px;margin:0 0 8px}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
thead th{font-size:12px;letter-spacing:.04em;text-transform:uppercase;color:var(--soft);
border-bottom:1.5px solid var(--ink);white-space:nowrap}
tbody th{font-weight:600}
table.grid thead th{white-space:normal;line-height:1.3;vertical-align:bottom}
table.grid td,table.grid thead th:not(:first-child){text-align:center;padding-left:6px;padding-right:6px}
table.grid tbody th{font-weight:500;min-width:170px}
.c{display:inline-block;border-radius:4px;padding:2px 8px;font-size:12.5px;font-weight:600;line-height:1.3}
.c.named{background:var(--yes-bg);color:var(--yes)}
.c.absent{background:var(--no-bg);color:var(--no)}
.c.none{background:var(--na-bg);color:var(--na);font-weight:500}
.tag{display:inline-block;border-radius:4px;padding:2px 9px;font-size:12.5px;font-weight:700}
.tag.strong{background:var(--yes-bg);color:var(--yes)}
.tag.holding{background:#e6eef8;color:#1d3b63}
.tag.slipping{background:#fdf0d5;color:#7a5200}
.tag.invisible{background:var(--no-bg);color:var(--no)}
.tag.unknown{background:var(--na-bg);color:var(--na)}
ul{margin:0 0 10px;padding-left:20px}
li{margin:0 0 5px}
ul.method{color:var(--soft);font-size:13px}
a{color:var(--mark);text-decoration:underline;text-underline-offset:2px;word-break:break-word}
.q{color:var(--soft)}
.up{color:var(--yes);font-weight:600}.down{color:var(--no);font-weight:600}
footer{border-top:1px solid var(--line);padding-top:14px;color:var(--soft);font-size:12.5px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:0 34px}
@media (max-width:720px){.sheet{padding:28px 16px 40px}h1{font-size:27px}.headline .big{font-size:24px}
.cols{grid-template-columns:1fr}}
@media print{
@page{margin:14mm}
body{font-size:10pt}
.sheet{max-width:none;padding:0}
.scroll{overflow:visible}
h1{font-size:22pt}
h2{font-size:14pt}
.headline .big{font-size:17pt}
table{font-size:9pt}
.c,.tag{font-size:8.5pt;padding:1px 6px}
section{margin-bottom:20pt}
thead{display:table-header-group}
tr,li,.headline,.preview{break-inside:avoid;page-break-inside:avoid}
h2,h3{break-after:avoid;page-break-after:avoid}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
a{color:inherit;text-decoration:none}
}
"""

ONE_PAGE_CSS = """
.sheet{max-width:860px;padding:30px 26px 34px}
header{padding-bottom:12px;margin-bottom:16px}
h1{font-size:28px}
.headline{padding:14px 18px;margin-bottom:18px}
.headline .big{font-size:23px}
section{margin-bottom:18px}
h2{font-size:17px;margin-bottom:6px}
table{font-size:12.5px}
th,td{padding:5px 8px}
li{margin-bottom:3px}
@media print{
@page{margin:10mm}
.sheet{max-width:none;padding:0}
body{font-size:8.6pt;line-height:1.4}
header{padding-bottom:7px;margin-bottom:9px}
.eyebrow{font-size:7.5pt;margin-bottom:4px}
h1{font-size:17pt;margin-bottom:2px}
.meta{font-size:8.5pt}
.preview{padding:5px 10px;margin-bottom:9px;font-size:8pt}
.headline{padding:8px 12px;margin-bottom:10px}
.headline .big{font-size:13.5pt;margin-bottom:3px}
section{margin-bottom:9pt}
h2{font-size:11pt;margin-bottom:3px;padding-top:0}
h3{font-size:8.6pt;margin:6px 0 3px}
p{margin-bottom:4px}
.note{font-size:7.8pt;margin-bottom:4px}
table{font-size:8pt;margin-bottom:2px}
th,td{padding:3px 6px}
thead th{font-size:6.8pt}
ul,ol{margin-bottom:4px}
li{margin-bottom:1.5px}
ul.method{font-size:7.2pt}
footer{padding-top:6px;font-size:7.5pt}
}
"""


def page(title, body, one_page=False):
    """A complete, self-contained HTML document."""
    css = CSS + (ONE_PAGE_CSS if one_page else "")
    return ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<meta name=\"robots\" content=\"noindex\">\n"
            f"<title>{h(title)}</title>\n<style>{css}</style>\n</head>\n<body>\n"
            f"<div class=\"sheet\">\n{''.join(h(b) for b in body)}\n</div>\n</body>\n</html>\n")


def page_header(kicker, title, agency, date, region, extra=""):
    meta = ([f"Prepared by {agency}"] if agency else []) + [date, f"Region {region.upper()}"]
    meta += [extra] if extra else []
    return tag("header", tag("p", kicker, class_="eyebrow"), tag("h1", title),
               tag("p", " \u00b7 ".join(meta), class_="meta"))


def page_footer(agency, date):
    return tag("footer", (f"Prepared by {agency}. " if agency else "") + f"Data collected {date}.")
