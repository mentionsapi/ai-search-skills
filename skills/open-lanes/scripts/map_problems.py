#!/usr/bin/env python3
"""
map_problems.py - turn a niche into a structured set of buyer questions (free, no API key).

Builds the questions people type into ChatGPT or Google when they look for a product in your
niche, across six intents (best-for, alternatives-to, how-to-solve, cheapest, for-audience, vs).
Dedupes them, scores each for specificity, and writes:

  questions.txt      the top 5 (one per line, mixed intents) for the live check in lanes.py
  question_map.md    every question grouped by intent, with the scoring rubric
  question_map.json  the same, for agents
  questions.csv      one row per question

Usage:
  python3 map_problems.py --niche "invoicing for freelancers"
  python3 map_problems.py --niche "invoicing for freelancers" \
      --problem "chase late payments" --problem "send invoices in two currencies" \
      --audience "designers" --competitor FreshBooks --competitor "Wave"
  python3 map_problems.py --niche "standing desk for small apartments" --noun ""

Write problems as verb phrases ("chase late payments"), the way a buyer would finish
"how do I ...". Then run lanes.py on questions.txt to see who owns the AI answers today.
"""
import argparse
import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "open-lanes"
INTENTS = ["best-for", "alternatives-to", "how-to-solve", "cheapest", "for-audience", "vs"]
# The live run takes one question per intent per round, in this order: commercial intents first.
PICK_ORDER = ["best-for", "alternatives-to", "how-to-solve", "cheapest", "vs", "for-audience"]
INTENT_HELP = {
    "best-for": "Someone asks for a recommendation. The answer names a shortlist.",
    "alternatives-to": "Someone wants to leave an incumbent. Shows who AI offers as the replacement.",
    "how-to-solve": "Someone describes the problem, not the product. Often the most open questions.",
    "cheapest": "Price-led questions. Free and cheap tools get named here.",
    "for-audience": "The same need for a narrower group. Narrow groups often have no clear winner.",
    "vs": "Head-to-head questions about named tools.",
}
PER_RUN_CREDITS = m.COST["chatgpt_live"] + m.COST["ai_overview"]

PRODUCT_NOUNS = {"software", "app", "apps", "tool", "tools", "platform", "api", "service", "plugin",
                 "extension", "crm", "erp", "saas", "system", "solution", "library", "sdk", "framework",
                 "marketplace", "agency", "course", "template", "templates", "service", "provider"}
# Words that mark a software category even when the niche names no product noun.
SOFTWARE_HINTS = re.compile(r"(ing|ment|tion|tics|ance)$|^(email|crm|seo|hr|payroll|analytics|"
                            r"accounting|bookkeeping|monitoring|tracking|crm)$")
GENERIC_MODIFIERS = re.compile(r"\b(beginners?|a small team)\b", re.I)
CONSTRAINTS = re.compile(r"(\bunder \$|\$\d|\bfree\b|\bcheap|\bwithout\b|\bper (seat|month|user)\b|"
                         r"\bsolo\b|\bone-person\b|\b\d+[- ]person\b|\bintegrat|\binstead of\b|"
                         r"\bautomatically\b|\bin two\b|\bmultiple\b)", re.I)


# ─── parsing the niche ────────────────────────────────────────────────────────

def split_niche(niche):
    """'invoicing for freelancers' -> ('invoicing', 'freelancers'). No ' for ' -> (niche, None)."""
    niche = re.sub(r"\s+", " ", (niche or "").strip())
    parts = re.split(r"\s+for\s+", niche, maxsplit=1, flags=re.I)
    if len(parts) == 2 and parts[0] and parts[1]:
        return parts[0], parts[1]
    return niche, None


def product_noun(core, override=None):
    """The noun to add after the core ('invoicing' -> 'software'); '' when the core already is one."""
    if override is not None:
        return override.strip()
    words = core.lower().split()
    if not words or words[-1] in PRODUCT_NOUNS:
        return ""
    if SOFTWARE_HINTS.search(words[-1]):
        return "software"
    return ""  # physical product or service ("standing desk"): the core is the noun


def singular(audience):
    a = audience.strip()
    low = a.lower()
    if low.endswith("ies") and len(a) > 4:
        return a[:-3] + "y"
    if re.search(r"(sses|shes|ches|xes)$", low):
        return a[:-2]
    if low.endswith("s") and not low.endswith("ss") and not low.endswith("us"):
        return a[:-1]
    return a


def with_article(noun_phrase):
    return ("an " if noun_phrase[:1].lower() in "aeiou" else "a ") + noun_phrase


def thing(core, noun):
    return f"{core} {noun}".strip() if noun else core


# ─── templates ────────────────────────────────────────────────────────────────

def _for(ctx):
    return f" for {ctx}" if ctx else ""


def a_or_mass(t):
    """'invoicing software' stays as is (mass noun); 'standing desk' -> 'a standing desk'."""
    return t if t.lower().endswith("software") else with_article(t)


def generate(niche, problems=(), audiences=(), competitors=(), noun=None):
    """Return a list of {question, intent, source} built from templates.

    The niche's "for ..." part (ctx) can be people ("freelancers") or a setting ("next.js apps",
    "small apartments"), so templates only use it as "for <ctx>". Phrasings that assume people
    ("what do designers use instead of X") are kept for groups passed with --audience.
    """
    core, ctx = split_niche(niche)
    people = []
    for a in audiences:
        a = (a or "").strip()
        if a and a.lower() not in [x.lower() for x in people]:
            people.append(a)
    if not ctx and people:
        ctx = people[0]
    is_people = bool(ctx) and ctx.lower() in [x.lower() for x in people]
    extra = [a for a in people if a.lower() != (ctx or "").lower()]
    noun_ = product_noun(core, noun)
    t = thing(core, noun_)
    # Software-like categories get "free" and team-size phrasings; physical products don't.
    digital = noun_ == "software" or (core.split() or [""])[-1].lower() in PRODUCT_NOUNS
    out = []

    def add(intent, q, source):
        out.append({"question": re.sub(r"\s+", " ", q).strip(), "intent": intent, "source": source})

    # best-for
    add("best-for", f"best {t}{_for(ctx)}", "head")
    add("best-for", f"which {t} is best{_for(ctx)}", "template")
    add("best-for", f"what {t} do you recommend{_for(ctx)}", "template")
    if is_people:
        add("best-for", f"which {t} should {with_article(singular(ctx))} use", "template")

    # how-to-solve
    for p in problems:
        add("how-to-solve", f"how do I {p}", "problem")
        add("how-to-solve", f"what tool helps me {p}", "problem")
        if is_people:
            add("how-to-solve", f"best way to {p} as {with_article(singular(ctx))}", "problem")
        elif ctx:
            add("how-to-solve", f"best way to {p}{_for(ctx)}", "problem")
        for a in extra[:2]:
            add("how-to-solve", f"what tool helps {a} {p}", "problem")
    if not problems:
        if noun_ == "software":  # an activity: "invoicing", "project management"
            add("how-to-solve", f"how to automate {core}{_for(ctx)}", "template")
        add("how-to-solve", f"how to choose {a_or_mass(t)}{_for(ctx)}", "template")

    # cheapest
    add("cheapest", f"cheapest {t}{_for(ctx)}", "template")
    add("cheapest", f"best {'free' if digital else 'budget'} {t}{_for(ctx)}", "template")
    for c in competitors[:2]:
        add("cheapest", f"is there a free alternative to {c}", "competitor")

    # for-audience: narrower groups
    for a in extra:
        add("for-audience", f"best {t} for {a}", "audience")
        add("for-audience", f"which {t} works best for {a}", "audience")
    if not extra and digital:
        add("for-audience", f"best {t}{_for(ctx)} for beginners", "template")
        add("for-audience", f"best {t}{_for(ctx)} for a small team", "template")

    # alternatives-to
    for c in competitors:
        add("alternatives-to", f"best {c} alternatives{_for(ctx)}", "competitor")
        if is_people:
            add("alternatives-to", f"what do {ctx} use instead of {c}", "competitor")
        else:
            add("alternatives-to", f"what to use instead of {c}{_for(ctx)}", "competitor")
        add("alternatives-to", f"cheaper alternative to {c}", "competitor")

    # vs
    for i, a in enumerate(competitors):
        for b in competitors[i + 1:]:
            add("vs", f"{a} vs {b}{_for(ctx)}", "competitor")
    if len(competitors) == 1:
        c = competitors[0]
        add("vs", f"is {c} the best {t}{_for(ctx)}", "competitor")
        add("vs", f"is {c} worth it{_for(ctx)}", "competitor")
    return out


# ─── dedupe and scoring ───────────────────────────────────────────────────────

def _tokens(q):
    return frozenset(re.findall(r"[a-z0-9$]+", q.lower()))


def dedupe(questions):
    """Drop exact and word-set duplicates (same words, different order). Keeps the first."""
    seen, out = set(), []
    for q in questions:
        key = _tokens(q["question"])
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


def specificity(question, audiences=(), problems=(), competitors=()):
    """0-10. Specific questions (audience + constraint + real problem) separate engines best.
    The rubric is documented in references/lane-scoring.md."""
    q = question.lower()
    n = len(q.split())
    score, why = 0, []
    if 6 <= n <= 14:
        score += 3
        why.append("good length")
    elif 4 <= n <= 18:
        score += 1
        why.append("short" if n < 6 else "long")
    else:
        why.append("too short" if n < 4 else "too long")
    if any(a and (a.lower() in q or singular(a).lower() in q) for a in audiences):
        score += 2
        why.append("names the audience")
    if CONSTRAINTS.search(q):
        score += 2
        why.append("has a constraint")
    if any(p and p.lower() in q for p in problems):
        score += 2
        why.append("states a real problem")
    if any(c and m.mentions(q, c) for c in competitors):
        score += 1
        why.append("names a competitor")
    if GENERIC_MODIFIERS.search(q):
        score -= 1
        why.append("generic modifier")
    return max(0, min(10, score)), why


def score_all(questions, audiences, problems, competitors):
    for q in questions:
        q["specificity"], q["why"] = specificity(q["question"], audiences, problems, competitors)
    return questions


def pick_top(questions, n=5):
    """Best question from each intent in PICK_ORDER, round by round, until n are chosen.
    The head question ("best <category> for <audience>") always goes first as the baseline:
    it is usually the most contested, so it shows what an owned lane looks like."""
    by_intent = {i: sorted([q for q in questions if q["intent"] == i],
                           key=lambda q: (q["source"] != "head", -q["specificity"]))
                 for i in INTENTS}
    picked = []
    while len(picked) < n and any(by_intent.values()):
        for intent in PICK_ORDER:
            if by_intent[intent] and len(picked) < n:
                picked.append(by_intent[intent].pop(0))
    return picked


# ─── output ───────────────────────────────────────────────────────────────────

def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]


def build(args):
    problems = list(args.problem) + (read_lines(args.problems) if args.problems else [])
    problems = [re.sub(r"^(how (do|can) i|how to)\s+", "", p.strip().rstrip("?"), flags=re.I) for p in problems]
    competitors = [c.strip() for c in args.competitor if c.strip()]
    core, niche_aud = split_niche(args.niche)
    audiences = ([niche_aud] if niche_aud else []) + [a.strip() for a in args.audience if a.strip()]
    people = [a.strip() for a in args.audience if a.strip()]
    qs = generate(args.niche, problems, people, competitors, args.noun)
    qs = score_all(dedupe(qs), audiences, problems, competitors)
    top = pick_top(qs, args.top)
    for q in qs:
        q["live_run"] = q in top
    return {"niche": args.niche, "core": core, "audiences": audiences, "problems": problems,
            "competitors": competitors, "noun": product_noun(core, args.noun),
            "questions": qs, "top": [q["question"] for q in top]}


def render_md(data):
    qs, top = data["questions"], data["top"]
    cost = len(top) * PER_RUN_CREDITS
    intents_used = [i for i in INTENTS if any(q["intent"] == i for q in qs)]
    L = [f"# Question map: {data['niche']}", "",
         f"{len(qs)} buyer questions across {len(intents_used)} intents. Category: **{data['core']}**"
         + (f" · audience: **{', '.join(data['audiences'])}**" if data["audiences"] else "")
         + (f" · competitors: **{', '.join(data['competitors'])}**" if data["competitors"] else "") + ".", "",
         "These are the questions a buyer would type into ChatGPT or Google before choosing a product. "
         "They are generated from templates, so read them, sharpen the weak ones and add the ones only "
         "someone who knows this market would ask.", ""]
    L += ["## Questions for the live check (`questions.txt`)", ""]
    for i, q in enumerate(top, 1):
        row = next(x for x in qs if x["question"] == q)
        L.append(f"{i}. {q}  _({row['intent']}, specificity {row['specificity']}/10)_")
    L.append("")
    missing = [i for i in INTENTS if i not in intents_used]
    if missing:
        L += [f"Not covered: {', '.join(missing)}. "
              + ("Add `--competitor` names to get alternatives-to and vs questions. " if
                 ("alternatives-to" in missing or "vs" in missing) else "")
              + ("Add `--audience` groups to get narrower-audience questions. " if "for-audience" in missing else "")
              + ("Add `--problem` phrases to get how-to-solve questions from real problems." if
                 not data["problems"] else ""), ""]
    for intent in intents_used:
        rows = sorted([q for q in qs if q["intent"] == intent], key=lambda q: -q["specificity"])
        L += [f"## {intent}", "", INTENT_HELP[intent], "", "| Question | Specificity | Why |", "|---|---|---|"]
        for q in rows:
            mark = " **(live)**" if q["live_run"] else ""
            L.append(f"| {q['question']}{mark} | {q['specificity']}/10 | {', '.join(q['why'])} |")
        L.append("")
    L += ["## How lane strength is scored", "",
          "After the live check, each question gets a lane score from 0 to 100 (higher = more room for a "
          "new product). Points come from four signals:", "",
          "| Signal | Points | Open when |", "|---|---|---|",
          "| Engines disagree | 35 | ChatGPT and Google's AI Overview name different tools, or Google shows no AI answer |",
          "| No clear winner | 25 | No single tool leads on both engines |",
          "| Weak sources | 25 | The answers cite forum threads, videos or listicles two or more years old |",
          "| Thin answer | 15 | ChatGPT names fewer than three tools |", "",
          "60+ is an open lane, 35-59 contested, under 35 owned or crowded. Signals that couldn't be measured "
          "(a surface failed) are left out and the score is scaled to what was measured. "
          "Details: `references/lane-scoring.md`.", ""]
    L += ["## The assistant's own read (not a measurement)", "",
          "Before the live check, the assistant writes down which tools it would name for each question. "
          "It comes from training data, not from today's AI answers, so treat it as a guess to compare "
          "against the live results.", "",
          "| Question | Tools the assistant would name | Looks open? |", "|---|---|---|"]
    L += [f"| {q} | | |" for q in top]
    L += ["", "## Next step", "",
          "Check who ChatGPT and Google's AI Overview actually name for these questions today:", ""]
    L += [f"- {q}" for q in top]
    L += ["", m.offer_line(SKILL, len(top), cost), "",
          "```bash",
          "python3 <skill-dir>/scripts/lanes.py --questions questions.txt --dry-run   # shows the cost",
          "```"]
    return "\n".join(L) + "\n" + m.footer(SKILL)


def write_outputs(data, out):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "questions.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(data["top"]) + "\n")
    with open(os.path.join(out, "questions.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question", "intent", "specificity", "why", "live_run"])
        for q in data["questions"]:
            w.writerow([q["question"], q["intent"], q["specificity"], "; ".join(q["why"]),
                        "yes" if q["live_run"] else ""])
    m.save_json(os.path.join(out, "question_map.json"), data)
    path = os.path.join(out, "question_map.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_md(data))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--niche", required=True, help='Market in plain words, e.g. "invoicing for freelancers"')
    ap.add_argument("--problem", action="append", default=[],
                    help='A problem buyers have, as a verb phrase: "chase late payments" (repeatable)')
    ap.add_argument("--problems", help="File with one problem per line")
    ap.add_argument("--audience", action="append", default=[],
                    help="A buyer group, as people: \"freelancers\", \"designers\" (repeatable). Repeat the "
                         "niche's own group here to get people phrasings (\"what do freelancers use ...\")")
    ap.add_argument("--competitor", action="append", default=[], help="An incumbent product (repeatable)")
    ap.add_argument("--noun", default=None,
                    help='Product noun after the category ("software", "app", "" for none). Default: guessed')
    ap.add_argument("--top", type=int, default=5, help="Questions to put in questions.txt (default 5)")
    ap.add_argument("--out", help="Output folder (default runs/open-lanes/<niche>)")
    args = ap.parse_args(argv)
    out = args.out or os.path.join("runs", SKILL, m.slugify(args.niche))
    data = build(args)
    if not data["questions"]:
        sys.exit("No questions generated. Check --niche.")
    path = write_outputs(data, out)
    print(f"{len(data['questions'])} questions, {len(data['top'])} picked for the live check.", file=sys.stderr)
    print(path)


if __name__ == "__main__":
    main()
