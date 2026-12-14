"""Read prices, plans, audiences and categories out of page text and AI answers.

Used by readiness.py (your site) and shopper_run.py (what AI answers say). Standard library only.
"""

import math
import re

CURRENCY = {"$": "USD", "US$": "USD", "A$": "AUD", "C$": "CAD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY"}
_AMT = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:[.,]\d{1,2})?"
PRICE_RX = re.compile(
    r"(?P<sym>US\$|A\$|C\$|[$€£₹¥])\s?(?P<amt>" + _AMT + r")(?![\d%])(?![.,]\d)"
    r"|(?<![\w.])(?P<amt2>" + _AMT + r")\s?(?P<code>USD|EUR|GBP|INR|AUD|CAD)\b"
    r"|(?<![\w.,$])(?P<amt3>" + _AMT + r")\s?(?P<sym3>€|£)")
SEAT_RX = re.compile(r"(?:\bper|/|\ba|\beach)\s*(?:user|seat|member|agent|editor|license|licence|host)s?\b", re.I)
MONTH_RX = re.compile(r"(?:\bper|/|\ba)\s*(?:month|mo)\b|\bmonthly\b|\bmo\.", re.I)
# "per inbox", "per 1,000 emails", "for each additional domain": usage rates and add-ons, not plan prices
USAGE_RX = re.compile(r"^\s*(?:/|per|for each|each|for every)\s*(?:additional\s+|extra\s+)?(?!(?:user|seat|member|agent|"
                      r"editor|license|licence|host|month|mo|year|yr|annum)s?\b)[a-z0-9][\w,]*", re.I)
TOTAL_RX = re.compile(r"(?:\btotal|\bestimated|\bapprox(?:imately)?|\baround|\babout|~|≈|\bfor (?:a team of |your )?"
                      r"\d+(?: |-)?(?:users?|seats?|people|members?|person)\b[^$€£₹¥]{0,25}|\bcost for\b[^$€£₹¥]{0,30})"
                      r"[^$€£₹¥\n]{0,30}$", re.I)
TOTAL_AFTER_RX = re.compile(r"^[^.\n]{0,25}\b(?:in total|total|for (?:a team of |all |your )?\d+\s?(?:users?|seats?|people))",
                            re.I)
YEAR_RX = re.compile(r"(?:\bper|/|\ba)\s*(?:year|yr|annum)\b|\bannually\b|\byearly\b", re.I)
FREE_RX = re.compile(r"\bfree (?:plan|tier|forever|version|account|edition)\b|\bfree[- ]trial\b|"
                     r"\b(?:start|try|get started|sign up|use it) (?:for )?free\b|\bfreemium\b|\b\d+[- ]day (?:free )?trial\b|"
                     r"\bfree for (?:up to|teams|individuals|personal)\b", re.I)
NO_FREE_RX = re.compile(r"\bno free (?:plan|tier|version|trial)\b|\b(?:doesn't|does not|don't) (?:offer|have) a free\b", re.I)
GATE_RX = re.compile(r"\bcontact (?:our )?sales\b|\b(?:book|request|schedule|get) a (?:demo|quote|call)\b|"
                     r"\btalk to (?:sales|an expert|us)\b|\bcustom pricing\b|\bget pricing\b", re.I)
AUDIENCE_RX = re.compile(
    r"\b(?:built|made|designed|perfect|ideal|great|created|tailored) for ([^.!?\n]{3,80})"
    r"|\b(?:helps|empowers|lets) ((?:small|growing|busy|modern|b2b|sales|marketing|support|remote|engineering|product|"
    r"ecommerce|online)[^.!?\n]{2,60}?) (?:to )?(?:\w+)\b"
    r"|\bfor (small(?: and (?:medium|mid)[- ]sized)? businesses|smbs|startups|agencies|freelancers|enterprises|"
    r"(?:sales|marketing|support|product|engineering|hr|finance|remote|small|growing) teams|developers|creators|"
    r"nonprofits|ecommerce (?:brands|stores)|online stores|restaurants|schools|teachers|families|individuals)\b"
    r"|\bfor ((?:small|growing|busy|modern|b2b|local|independent)?\s*(?:[a-z-]+\s)?(?:teams|businesses|companies|"
    r"agencies|startups|reps|marketers|developers|freelancers|founders|creators|shops|stores|brands))\b"
    r"|\b((?:[a-z-]+\s)?(?:teams|businesses|agencies|startups|reps|marketers|developers|founders)) (?:will )?love\b", re.I)

# label, regex. First match by score wins; edit or pass --category when the guess is wrong.
CATEGORIES = [
    ("CRM", r"\bcrm\b|customer relationship management"),
    ("project management tool", r"project management|task management"),
    ("email marketing platform", r"email marketing|newsletter"),
    ("transactional email API", r"transactional email|email api"),
    ("help desk software", r"help ?desk|ticketing|customer support software|customer service software"),
    ("live chat tool", r"live chat|chat widget"),
    ("accounting software", r"accounting|bookkeeping"),
    ("invoicing tool", r"invoic"),
    ("payroll software", r"payroll"),
    ("HR software", r"\bhris\b|\bhr software\b|human resources"),
    ("password manager", r"password manager"),
    ("VPN", r"\bvpn\b"),
    ("website builder", r"website builder|build (?:a|your) website"),
    ("ecommerce platform", r"ecommerce platform|online store|sell online"),
    ("form builder", r"form builder|online forms?\b"),
    ("scheduling tool", r"scheduling|appointment booking|booking page"),
    ("video conferencing tool", r"video conferenc|video meetings?"),
    ("note-taking app", r"note-?taking|notes app"),
    ("design tool", r"design tool|graphic design|prototyp"),
    ("survey tool", r"\bsurveys?\b"),
    ("social media management tool", r"social media (?:management|scheduling)"),
    ("SEO tool", r"\bseo tool|keyword research|rank tracking"),
    ("analytics tool", r"product analytics|web analytics|website analytics"),
    ("marketing automation platform", r"marketing automation"),
    ("sales engagement tool", r"sales engagement|cold email|sales outreach"),
    ("e-signature tool", r"e-?signatures?|sign documents"),
    ("time tracking tool", r"time tracking|timesheets?"),
    ("team chat app", r"team chat|team messaging"),
    ("cloud storage service", r"cloud storage|file sharing"),
    ("AI writing assistant", r"ai writ|copywriting"),
    ("customer feedback tool", r"customer feedback|feature requests"),
    ("knowledge base software", r"knowledge base|documentation tool"),
]

PERSONAS = [
    (r"agenc", "a 10-person marketing agency"),
    (r"sales team", "a 10-person sales team"),
    (r"marketing team|marketers", "a 5-person marketing team"),
    (r"support team|customer service", "a 6-person support team"),
    (r"startup", "an early-stage startup with 8 people"),
    (r"freelanc|solo|individual|creator", "a freelancer"),
    (r"developer|engineer", "a small team of developers"),
    (r"enterprise|large", "a 500-person company"),
    (r"nonprofit", "a small nonprofit"),
    (r"ecommerce|online store|shop", "a small online store"),
    (r"small|smb|business", "a small business with 10 employees"),
    (r"team", "a 10-person team"),
]

NICE = [5, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 5000]


def _amount(s):
    s = s.strip()
    if re.search(r",\d{1,2}$", s) and "." not in s:
        s = s.replace(",", ".")
    return float(s.replace(",", ""))


def prices(text):
    """[{amount, currency, seat, period, raw, pos}] for every price in text."""
    out = []
    for mt in PRICE_RX.finditer(text or ""):
        sym = mt.group("sym") or mt.group("sym3")
        amt = mt.group("amt") or mt.group("amt2") or mt.group("amt3")
        try:
            value = _amount(amt)
        except ValueError:
            continue
        after = text[mt.end(): mt.end() + 70]
        # The unit belongs to this amount only up to the next price: "$1,440 per year or $120/month".
        nxt = re.search(r"(?:US\$|A\$|C\$|[$€£₹¥])\s?\d", after)
        own = after[: nxt.start()] if nxt else after
        before = text[max(0, mt.start() - 60): mt.start()]
        m_month, m_year = MONTH_RX.search(own), YEAR_RX.search(own)
        if m_month and m_year:
            period = "month" if m_month.start() < m_year.start() else "year"
        else:
            period = "month" if m_month else ("year" if m_year else None)
        out.append({
            "amount": value,
            "currency": CURRENCY.get(sym, "USD") if sym else mt.group("code").upper(),
            "seat": bool(SEAT_RX.search(after[:40])),
            "usage": bool(USAGE_RX.match(after)) or (value < 1 and value > 0),
            "period": period,
            # A computed total for a team ("~$1,440 per year for 10 users") is not a list price.
            "total": bool(TOTAL_RX.search(before) or TOTAL_AFTER_RX.match(own)),
            "raw": (mt.group(0) + after.split("\n")[0][:30]).strip(),
            "pos": mt.start(),
            "end": mt.end(),
        })
    # "~$1,440 per year or $120/month": an alternative form of a total is a total too.
    for prev, cur in zip(out, out[1:]):
        gap = text[prev["end"]:cur["pos"]]
        if prev["total"] and "\n" not in gap and len(gap) <= 30 and re.search(r"\bor\b|/|\(", gap):
            cur["total"] = True
    for p in out:
        p.pop("end", None)
    return out


def free_kinds(phrases):
    """{'plan', 'trial'} from free-offer wording: a free trial is not a free plan."""
    kinds = set()
    for ph in phrases:
        kinds.add("trial" if re.search(r"(?i)trial", ph) else "plan")
    return kinds


def script_text(html):
    return " ".join(re.findall(r"(?is)<script\b[^>]*>(.*?)</script>", html or ""))


def schema_prices(blocks):
    """(types seen, [prices]) from JSON-LD blocks: Offer / AggregateOffer price, lowPrice, highPrice."""
    types, found = set(), []

    def walk(node):
        if isinstance(node, dict):
            t = node.get("@type")
            for x in (t if isinstance(t, list) else [t]):
                if isinstance(x, str):
                    types.add(x)
            for k in ("price", "lowPrice", "highPrice"):
                v = node.get(k)
                if isinstance(v, (int, float)) or (isinstance(v, str) and re.fullmatch(r"\d+(?:\.\d+)?", v.strip())):
                    found.append({"amount": float(v), "currency": node.get("priceCurrency") or ""})
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(blocks)
    return sorted(types), found


def _trim_phrase(phrase):
    """Cut a captured phrase at the first Title Case word after the first one (nav labels run on in raw text)."""
    words = phrase.split()
    keep = {"B2B", "B2C", "SaaS", "SMB", "SMBs", "HR", "IT", "AI", "US", "UK", "EU"}
    for i, w in enumerate(words[1:], 1):
        if w[:1].isupper() and w.strip(",.") not in keep:
            return " ".join(words[:i])
    return " ".join(words[:10])


def audience_sentence(text):
    """The first 'who it's for' phrase and a short excerpt around it, or (None, None)."""
    for mt in AUDIENCE_RX.finditer(text or ""):
        idx = next(i for i, g in enumerate(mt.groups(), 1) if g)
        phrase = _trim_phrase(mt.group(idx))
        if not phrase:
            continue
        before = re.split(r"[.!?\n]", text[max(0, mt.start() - 60):mt.start()])[-1].split()[-6:]
        lead = text[mt.start():mt.start(idx)]
        excerpt = " ".join(before + lead.split() + [phrase])
        if idx == 5:  # the "X will love" form
            excerpt = " ".join(before + text[mt.start():mt.end()].split())
        return phrase.strip(), excerpt[:200]
    return None, None


def article(phrase):
    """'a ' / 'an ' / '' (mass nouns like 'help desk software' take no article)."""
    if re.search(r"(?i)\b(?:software|tooling|hardware)$", phrase or ""):
        return ""
    return "an " if (phrase or "x")[0].lower() in "aeio" else "a "


def persona_for(audience):
    a = (audience or "").lower()
    for rx, persona in PERSONAS:
        if re.search(rx, a):
            return persona
    return "a 10-person team"


def detect_category(title, meta, headings, body, schema_types=()):
    """(label or None, score) by weighted keyword hits."""
    best, best_score = None, 0
    for label, rx in CATEGORIES:
        score = (3 * len(re.findall(rx, title or "", re.I)) + 2 * len(re.findall(rx, meta or "", re.I)) +
                 2 * len(re.findall(rx, headings or "", re.I)) + min(len(re.findall(rx, body or "", re.I)), 5))
        if score > best_score:
            best, best_score = label, score
    return (best, best_score) if best_score >= 2 else (None, best_score)


SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "AUD": "A$", "CAD": "C$", "JPY": "¥"}


def budget_for(price_list):
    """(budget, symbol, unit): a round budget a little above the cheapest paid plan, e.g. 14 -> 20,
    49 -> 75. Ignores usage rates (amounts under 2 without a seat/period). (None, '$', unit) if no prices."""
    paid = [p for p in price_list if p["amount"] > 0 and not p.get("usage")]
    plans = [p for p in paid if p["seat"] or p["period"]] or paid
    plans = [p for p in plans if p["amount"] >= 3] or plans  # stray $1 add-ons are rarely the entry plan
    monthly = [p for p in plans if p["period"] != "year"] or plans
    if not monthly:
        return None, "$", "per month"
    cheapest = min(monthly, key=lambda p: p["amount"])
    unit = "per seat per month" if cheapest["seat"] else "per month"
    target = cheapest["amount"] * 1.25
    budget = next((n for n in NICE if n >= target), int(math.ceil(target / 1000.0) * 1000))
    return budget, SYMBOL.get(cheapest["currency"], "$"), unit
