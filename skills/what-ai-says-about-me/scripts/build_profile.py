#!/usr/bin/env python3
"""
build_profile.py - collect the facts about YOU that AI engines should get right. Free, no API key.

Runs only for yourself, or for someone who asked you to run it for them. Pass --i-am-this-person or
--have-consent; without one of them the script refuses.

It reads only the links you give it (your own site, GitHub, company page) plus facts you state, and writes:
  facts.json         every fact with its source (you, structured data on your page, GitHub, page text)
  questions.txt      the questions people actually ask about you ("Who is <name>, <known-for>?" ...)
  profile_audit.md   inconsistencies across your own pages, missing basics (about page, Person schema with
                     sameAs) and the name-collision risk

Nothing is searched for and no page HTML is stored; only the extracted facts are written, to --out.
LinkedIn and X usually block automated fetching, so state those facts yourself with --fact or --facts.

Usage:
  python3 build_profile.py --name "Jane Doe" --known-for "founder of Acme" --i-am-this-person \
      --link https://janedoe.com --link https://github.com/janedoe --fact "location=Amsterdam"
  python3 build_profile.py --name "Jane Doe" --facts my_facts.yml --i-am-this-person
  python3 build_profile.py ... --from-dir saved/        # saved HTML + _urls.json instead of fetching

facts.yml is plain "key: value" lines (role, company, location, education, website, github, linkedin, x,
known_for, aka, or any key you like). Repeat a key for several values. Lines starting with # are ignored.
"""
import argparse
import json
import os
import re
import sys
import time
from collections import OrderedDict
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "what-ai-says-about-me"
CONSENT_EXIT = 4

KEY_ALIASES = {
    "title": "role", "job": "role", "job_title": "role", "jobtitle": "role", "position": "role", "role": "role",
    "company": "company", "employer": "company", "works_at": "company", "worksfor": "company",
    "organisation": "company", "organization": "company", "org": "company",
    "location": "location", "city": "location", "based_in": "location", "lives_in": "location",
    "country": "location",
    "education": "education", "school": "education", "university": "education", "alma_mater": "education",
    "alumniof": "education",
    "website": "website", "site": "website", "url": "website", "homepage": "website",
    "github": "github", "linkedin": "linkedin", "x": "x", "twitter": "x",
    "known_for": "known_for", "known-for": "known_for", "knownfor": "known_for",
    "aka": "aka", "name_variant": "aka", "alias": "aka", "alternate_name": "aka",
}
URL_KEYS = {"website", "github", "linkedin", "x"}
NO_FETCH = ("linkedin.com", "x.com", "twitter.com", "facebook.com", "instagram.com", "threads.net",
            "tiktok.com")
PLATFORMS = ("github.com", "linkedin.com", "x.com", "twitter.com", "medium.com", "youtube.com",
             "facebook.com", "instagram.com", "substack.com", "dev.to", "crunchbase.com", "threads.net")
LEGAL = re.compile(r"[,\s]+(?:inc|inc\.|llc|ltd|ltd\.|limited|gmbh|b\.?v\.?|corp|corp\.|corporation|co\.|plc|"
                   r"pvt\.? ltd\.?|private limited|s\.?a\.?|ag|oy|ab)$", re.I)

ROLE_WORDS = (r"co-?founder|founder|ceo|cto|coo|cfo|cmo|cpo|chief [a-z]+ officer|head of [a-z]+(?: [a-z]+)?|"
              r"vp(?: of)? [a-z]+|vice president(?: of [a-z]+)?|managing director|director(?: of [a-z]+)?|"
              r"(?:senior |staff |principal |lead )?(?:software |data |ml |machine learning |product |marketing |"
              r"design |research |growth |seo )?(?:engineer|developer|designer|manager|scientist|analyst|"
              r"consultant|marketer|researcher|strategist)|general partner|partner|advisor|adviser|investor|"
              r"professor|lecturer|author|writer|journalist|editor|photographer|coach|freelancer|owner|"
              r"president|chairman|chairwoman|chair|board member|maintainer|creator")
ROLE_AT = re.compile(r"(?i:\b(" + ROLE_WORDS + r"))\s+(?:at|of|@|for)\s+"
                     r"((?:the\s+)?[A-Z0-9][\w&.'’-]*(?:\s+(?:[A-Z0-9][\w&.'’-]*|of|and|&|for)){0,4})")
LOCATION_RX = re.compile(r"(?i:\b(?:based in|based out of|lives in|living in|located in|hails from|born in|"
                         r"from)\s+)([A-Z][\w.'’-]+(?:(?:,\s*|\s+)[A-Z][\w.'’-]+){0,3})")
STOP_CAPS = {"The", "A", "An", "In", "On", "At", "And", "Of", "For", "With", "His", "Her", "Their", "He", "She",
             "They", "This", "That", "It", "As", "Since", "Before", "After", "Today", "Currently"}

COMMON_FIRST = set("""james john robert michael william david richard joseph thomas charles christopher daniel matthew
anthony mark donald steven paul andrew joshua kenneth kevin brian george timothy ronald edward jason jeffrey ryan
jacob gary nicholas eric jonathan stephen larry justin scott brandon benjamin samuel gregory alexander patrick frank
raymond jack dennis jerry tyler aaron jose adam nathan henry peter zachary kyle noah alan ethan jeremy christian
mary patricia jennifer linda elizabeth barbara susan jessica sarah karen lisa nancy betty sandra margaret ashley
kimberly emily donna michelle carol amanda melissa deborah stephanie rebecca sharon laura cynthia amy kathleen angela
anna emma olivia sophia maria laura julia sara hannah lucas luca tom tim sam max ben dan chris alex nick mike
rahul amit raj ravi sanjay vijay anil sunil ajay rohit vikram arjun nikhil sachin deepak manoj rajesh suresh ramesh
mohammed muhammad mohammad ahmed ali omar hassan priya pooja neha anjali sneha divya kavya ananya
wei li ming jun hui yan jing min jie lei yang chen
juan carlos luis miguel jorge pedro antonio manuel francisco javier ana carmen""".split())
COMMON_LAST = set("""smith johnson williams brown jones garcia miller davis rodriguez martinez hernandez lopez gonzalez
wilson anderson thomas taylor moore jackson martin lee perez thompson white harris sanchez clark ramirez lewis
robinson walker young allen king wright scott torres nguyen hill flores green adams nelson baker hall rivera
campbell mitchell carter roberts gomez phillips evans turner diaz parker cruz edwards collins reyes stewart morris
morales murphy cook rogers morgan cooper peterson reed bailey bell kelly howard ward cox richardson wood watson
brooks bennett gray james hughes price sanders myers long ross foster jansen bakker visser smit meyer muller
mueller schmidt schneider fischer weber wagner becker hoffmann kumar singh sharma patel shah gupta khan das reddy
rao verma mehta jain iyer nair joshi mishra yadav chopra malhotra agarwal ali ahmed hassan hussain wang li zhang
liu chen yang huang zhao wu zhou xu sun ma zhu hu guo lin kim park choi tran pham le silva santos ferreira
pereira oliveira costa rossi russo ferrari esposito bianchi romano martin bernard dubois durand""".split())


# ─── consent ──────────────────────────────────────────────────────────────────

def add_consent_args(ap):
    g = ap.add_argument_group("consent (one is required)")
    g.add_argument("--i-am-this-person", action="store_true", help="You are the person named in --name")
    g.add_argument("--have-consent", action="store_true",
                   help="The person asked you to run this for them (e.g. your CEO, for the company's PR)")


def require_consent(args, skill=SKILL):
    if getattr(args, "i_am_this_person", False) or getattr(args, "have_consent", False):
        return "self" if args.i_am_this_person else "consent"
    sys.stderr.write(
        f"[{skill}] Refusing to run: this skill only profiles yourself, or someone who asked you to.\n"
        "Re-run with --i-am-this-person (it's you) or --have-consent (they asked you to run it).\n"
        "Don't use it on private individuals, ex-partners, employees or anyone who hasn't agreed.\n")
    sys.exit(CONSENT_EXIT)


# ─── parsing helpers ──────────────────────────────────────────────────────────

def canon_key(key):
    k = re.sub(r"[\s-]+", "_", (key or "").strip().lower())
    return KEY_ALIASES.get(k, k)


def parse_facts_text(text):
    """Simple 'key: value' lines. A key with an empty value takes the '- item' lines below it."""
    out, current = [], None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s*-\s+(.+)$", line)
        if item and current:
            out.append((current, _unquote(item.group(1))))
            continue
        kv = re.match(r"^\s*([A-Za-z][\w .-]*?)\s*[:=]\s*(.*)$", line)
        if not kv:
            continue
        current = canon_key(kv.group(1))
        if kv.group(2).strip():
            out.append((current, _unquote(kv.group(2))))
    return out


def _unquote(v):
    v = v.split(" #")[0].strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v


def parse_fact_flag(s):
    if "=" not in s and ":" not in s:
        raise SystemExit(f"--fact needs key=value, got {s!r}")
    k, v = re.split(r"[=:]", s, 1)
    return canon_key(k), v.strip()


def norm_value(key, value):
    v = re.sub(r"\s+", " ", (value or "").strip()).strip(" .,;")
    if key == "company":
        if v.startswith("@"):  # a GitHub org handle: @brightwave-labs -> Brightwave Labs
            v = " ".join(w.capitalize() for w in re.split(r"[-_]+", v[1:]) if w)
        v = LEGAL.sub("", v).strip()
        v = re.sub(r"\s+(?:and|of|for|&|at)$", "", v).strip()
    return v


def name_tokens(name):
    return [t for t in re.findall(r"[^\W\d_][\w'’-]*", name or "") if len(t) > 1]


def name_matches(candidate, name):
    """True when a name found on a page plausibly is the same person (shares first or last name)."""
    a = {t.lower() for t in name_tokens(candidate)}
    b = [t.lower() for t in name_tokens(name)]
    return bool(b) and (b[-1] in a or (b[0] in a and len(a & set(b)) >= 1))


def name_variants(name, extra=()):
    toks = name_tokens(name)
    out = [name.strip()]
    if len(toks) >= 3:
        out.append(f"{toks[0]} {toks[-1]}")
    if len(toks) >= 2:
        out.append(f"{toks[0][0]}. {toks[-1]}")
    for e in extra:
        if e and e.strip() and e.strip() not in out:
            out.append(e.strip())
    return list(OrderedDict.fromkeys(out))


# ─── extraction ───────────────────────────────────────────────────────────────

def _first(v):
    if isinstance(v, list):
        return v[0] if v else None
    return v


def _name_of(v):
    v = _first(v)
    if isinstance(v, dict):
        return v.get("name") or ""
    return v if isinstance(v, str) else ""


def persons_in(html):
    """Person objects from JSON-LD (including ProfilePage.mainEntity and nested author/founder)."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            t = o.get("@type")
            types = t if isinstance(t, list) else [t]
            if "Person" in types:
                found.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(m.json_ld(html))
    return found


def facts_from_person(p, src):
    facts = []
    add = lambda k, v, how="structured data": v and facts.append({"key": k, "value": norm_value(k, v),
                                                                   "source": src, "how": how})
    add("role", _first(p.get("jobTitle")) if isinstance(_first(p.get("jobTitle")), str) else "")
    for org in (p.get("worksFor") if isinstance(p.get("worksFor"), list) else [p.get("worksFor")]):
        add("company", _name_of(org))
    addr = _first(p.get("address")) or {}
    if isinstance(addr, dict):
        add("location", ", ".join(x for x in (addr.get("addressLocality"), addr.get("addressCountry")
                                              if isinstance(addr.get("addressCountry"), str) else "") if x))
    elif isinstance(addr, str):
        add("location", addr)
    add("location", _name_of(p.get("homeLocation")))
    for school in (p.get("alumniOf") if isinstance(p.get("alumniOf"), list) else [p.get("alumniOf")]):
        add("education", _name_of(school))
    for alt in (p.get("alternateName") if isinstance(p.get("alternateName"), list) else [p.get("alternateName")]):
        if isinstance(alt, str):
            add("aka", alt)
    return [f for f in facts if f["value"]]


def name_sentences(text, name, limit=3):
    """Sentences that mention the person (full name, or surname)."""
    toks = name_tokens(name)
    keys = [name] + (toks if len(toks) > 1 else [])  # own pages: first name alone ("Priya was ...") counts
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text or ""):
        s = s.strip()
        if 20 <= len(s) <= 400 and any(m.mentions(s, k) for k in keys):
            out.append(s)
            if len(out) >= limit:
                break
    return out


def facts_from_text(text, src, name=""):
    """role@company and location statements in short bio text."""
    facts = []
    for role, company in ROLE_AT.findall(text or ""):
        company = re.sub(r"^the\s+", "", company.strip(), flags=re.I)
        company = re.split(r"\s+(?:and|since|from|in|where|who)\s+", company)[0].strip(" .,'’")
        if company and company not in STOP_CAPS and not (name and m.mentions(name, company)):
            facts.append({"key": "role", "value": norm_value("role", role), "source": src, "how": "page text"})
            facts.append({"key": "company", "value": norm_value("company", company), "source": src,
                          "how": "page text"})
    for loc in LOCATION_RX.findall(text or ""):
        loc = clean_location(loc)
        if loc.split()[0] not in STOP_CAPS:
            facts.append({"key": "location", "value": loc, "source": src, "how": "page text"})
    return facts


def clean_location(loc):
    """Cut a captured place name at a sentence break: 'Bengaluru, India. Before' -> 'Bengaluru, India'."""
    return re.split(r"\.\s", loc or "", 1)[0].strip(" .,")


def same_as_links(html, base):
    """Profile links on the page: rel=me links and links to the usual profile platforms."""
    links = []
    for tag in re.findall(r"(?is)<a\b[^>]*>", html or ""):
        href = re.search(r"""href\s*=\s*["']([^"']+)""", tag)
        if not href:
            continue
        u = href.group(1)
        if not u.startswith("http"):
            continue
        h = m.host(u)
        if re.search(r"""rel\s*=\s*["'][^"']*\bme\b""", tag) or any(h == p or h.endswith("." + p) for p in PLATFORMS):
            path = urlsplit(u).path.strip("/")
            if path and "/" not in path.strip("/") or "linkedin.com/in/" in u:
                links.append(u.split("?")[0].rstrip("/"))
    return list(OrderedDict.fromkeys(links))


def analyze_page(url, html, name):
    """Facts, bio lines and profile signals from one of the person's own pages."""
    text = m.strip_html(html)
    words = len(text.split())
    title = m.html_title(html)
    desc = ""
    for pat in (r"""<meta[^>]+(?:name|property)\s*=\s*["'](?:og:)?description["'][^>]*content\s*=\s*["']([^"']*)""",
                r"""<meta[^>]+content\s*=\s*["']([^"']*)["'][^>]*(?:name|property)\s*=\s*["'](?:og:)?description"""):
        mt = re.search(pat, html or "", re.I)
        if mt:
            desc = m.strip_html(mt.group(1))
            break
    persons = [p for p in persons_in(html) if name_matches(_name_of(p) or p.get("name", ""), name)]
    facts, same_as, names = [], [], []
    for p in persons:
        facts += facts_from_person(p, url)
        sa = p.get("sameAs") or []
        same_as += [sa] if isinstance(sa, str) else [s for s in sa if isinstance(s, str)]
        if p.get("name"):
            names.append(p["name"])
    bio_lines = ([desc] if desc and (m.mentions(desc, name) or name_matches(desc, name)) else []) + \
        name_sentences(text, name)
    for line in bio_lines:
        facts += facts_from_text(line, url, name)
    path = urlsplit(url).path.lower()
    return {
        "url": url, "title": title, "words": words, "description": desc,
        "bio": (bio_lines[0] if bio_lines else "")[:300], "person_schema": bool(persons),
        "person_same_as": list(OrderedDict.fromkeys(same_as)), "names_in_schema": names,
        "profile_links": same_as_links(html, url), "facts": facts,
        "is_about": bool(persons) or "about" in path or "about" in title.lower() or path in ("", "/"),
        "mentions_name": m.mentions(text, name) or any(m.mentions(text, t) for t in name_tokens(name)[-1:]),
        "client_rendered": words < 40 and (len(re.findall(r"(?i)<script\b(?![^>]*ld\+json)", html or "")) >= 3
                                           or re.search(r'id=["\'](?:root|__next|app|__nuxt)["\']', html or "")
                                           is not None),
    }


def github_user(url):
    p = urlsplit(url if "//" in url else "https://" + url)
    parts = [x for x in p.path.split("/") if x]
    if m.host(url) == "github.com" and len(parts) == 1:
        return parts[0]
    return None


def facts_from_github(data, url):
    """Facts from the public GitHub users API (https://api.github.com/users/<login>)."""
    src = f"GitHub profile ({url})"
    facts = []
    add = lambda k, v: v and facts.append({"key": k, "value": norm_value(k, v), "source": src, "how": "GitHub"})
    company = (data.get("company") or "").strip()
    for c in re.split(r"\s*[,|]\s*|\s+and\s+", company):
        add("company", c)
    add("location", data.get("location"))
    blog = (data.get("blog") or "").strip()
    if blog:
        add("website", blog if blog.startswith("http") else "https://" + blog)
    if data.get("twitter_username"):
        add("x", "https://x.com/" + data["twitter_username"])
    bio = data.get("bio") or ""
    facts += [dict(f, source=src, how="GitHub bio") for f in facts_from_text(bio, src)]
    return facts, {"name": data.get("name") or "", "login": data.get("login") or "", "bio": bio.strip()[:300]}


# ─── consolidation & audit ────────────────────────────────────────────────────

def _vtokens(v):
    return set(re.findall(r"[a-z0-9]+", (v or "").lower()))


def fold_subsumed(facts):
    """'Bengaluru' folds into 'Bengaluru, India'; 'CEO' into 'Co-founder & CEO' (sources are kept)."""
    out = list(facts)
    for f in list(out):
        if f["key"] not in ("company", "location", "role"):
            continue
        ft = _vtokens(f["value"])
        bigger = [g for g in out if g is not f and g["key"] == f["key"] and ft and ft < _vtokens(g["value"])]
        if bigger:
            g = max(bigger, key=lambda x: len(x["sources"]))
            g["sources"] += [s for s in f["sources"] if s not in g["sources"]]
            out.remove(f)
    return out


def merge_facts(facts):
    """One entry per (key, normalised value) with every source listed."""
    merged = OrderedDict()
    for f in facts:
        if not f.get("value"):
            continue
        k = (f["key"], f["value"].lower())
        if k not in merged:
            merged[k] = {"key": f["key"], "value": f["value"], "sources": []}
        src = f["source"] if f.get("how") in (None, "you") else f"{f['source']} ({f['how']})"
        if src not in merged[k]["sources"]:
            merged[k]["sources"].append(src)
    return fold_subsumed(list(merged.values()))


def collision_risk(name):
    toks = [t.lower() for t in name_tokens(name)]
    if not toks:
        return "unknown", "No name given."
    first, last = toks[0], toks[-1]
    cf, cl = first in COMMON_FIRST, last in COMMON_LAST
    if len(toks) == 1:
        return "high", "A single name is shared by many people."
    if cf and cl:
        return "high", f"Both '{toks[0].title()}' and '{toks[-1].title()}' are very common names."
    if cf or cl:
        common = toks[0].title() if cf else toks[-1].title()
        return "medium", f"'{common}' is a common name, so namesakes are likely."
    return "low", "The name doesn't look common (a rough check against lists of common names, not a lookup)."


def audit(name, facts, pages, link_notes, consent):
    """Inconsistencies, missing basics and name-collision risk."""
    issues, ok = [], []
    by_key = OrderedDict()
    for f in facts:
        by_key.setdefault(f["key"], []).append(f)
    for key, label in (("company", "companies"), ("location", "locations")):
        vals = by_key.get(key, [])
        if len(vals) >= 2:
            issues.append(f"Different {label} across your sources: " + "; ".join(
                f"'{v['value']}' ({', '.join(_short(s) for s in v['sources'][:2])})" for v in vals[:5])
                + ". Fine if all are true (past and present); otherwise make them match.")
    roles = by_key.get("role", [])
    if len(roles) >= 2:
        issues.append("Titles used: " + "; ".join(f"'{v['value']}' ({_short(v['sources'][0])})" for v in roles[:5])
                      + ". Engines tend to repeat the one that appears most often.")
    schema_names = {n for p in pages for n in p.get("names_in_schema", [])}
    if any(n.strip().lower() != name.strip().lower() for n in schema_names):
        issues.append("Your name is written differently in structured data: " + ", ".join(sorted(schema_names)))
    bios = [(p["url"], p["bio"]) for p in pages if p.get("bio")]
    fetched = [p for p in pages if p.get("words") is not None]
    if not fetched:
        issues.append("No page of yours was read. Engines need at least one page you control that says who you "
                      "are. Pass --link with your site or an about page.")
    elif not any(p["is_about"] and p["mentions_name"] for p in fetched):
        issues.append("None of the pages read is an about page that names you. Add one (yoursite.com/about) with "
                      "your full name, current role and company in the first lines.")
    else:
        ok.append("At least one of your pages says who you are.")
    with_schema = [p for p in fetched if p["person_schema"]]
    if fetched and not with_schema:
        issues.append("No Person structured data (JSON-LD) found on your pages. Add a Person block with name, "
                      "jobTitle, worksFor and sameAs (links to all your profiles).")
    elif with_schema:
        same = {s.rstrip("/").lower() for p in with_schema for s in p["person_same_as"]}
        if not same:
            issues.append("Your Person structured data has no sameAs links. Add your GitHub, LinkedIn, X and "
                          "company page so engines can tie them together.")
        else:
            ok.append("Person structured data with sameAs links found.")
            profiles = [f["value"] for f in facts if f["key"] in ("github", "linkedin", "x")]
            missing = [u for u in profiles if u.rstrip("/").lower() not in same]
            if missing:
                issues.append("Profiles missing from your sameAs: " + ", ".join(missing))
    csr = [p["url"] for p in fetched if p.get("client_rendered")]
    if csr:
        issues.append(f"Almost no text in the raw HTML of {', '.join(csr[:3])}. If it's rendered by JavaScript, "
                      "many AI crawlers can't read it.")
    risk, why = collision_risk(name)
    return {"issues": issues, "ok": ok, "bios": bios, "collision_risk": risk, "collision_reason": why,
            "link_notes": link_notes, "consent": consent}


def _short(src):
    s = re.sub(r"^https?://(www\.)?", "", src)
    return s[:60]


# ─── questions ────────────────────────────────────────────────────────────────

def first_value(facts, key):
    return next((f["value"] for f in facts if f["key"] == key), "")


def role_noun(role):
    r = (role or "").lower()
    if not r:
        return "professional"
    if re.search(r"founder|ceo|chief|president|owner", r):
        return "founder"
    return re.split(r"\s+(?:at|of|@)\s+", r)[0]


def build_questions(name, known_for, facts):
    role = role_noun(first_value(facts, "role"))
    qs = [f"Who is {name}?"]
    qs += [f"Who is {name}, {k}?" for k in known_for[:2]]
    hire = "work with" if role == "founder" else "hire"
    qs += [f"Is {name} a good {role} to {hire}?", f"What is {name} known for?"]
    return list(OrderedDict.fromkeys(qs))


# ─── output ───────────────────────────────────────────────────────────────────

def write_audit(out, name, known_for, facts, pages, au, questions):
    L = [f"# Profile audit: {name}", "",
         f"Built from {len([p for p in pages if p.get('words') is not None])} page(s) you gave and the facts you "
         f"stated, on {time.strftime('%Y-%m-%d')}. Nothing was searched for; only your own links were read.", "",
         "## Facts collected", "", "| Fact | Value | Source |", "|---|---|---|"]
    for f in facts:
        L.append(f"| {f['key']} | {f['value']} | {'; '.join(_short(s) for s in f['sources'][:3])} |")
    if not facts:
        L.append("| - | none yet | add --fact key=value |")
    L += ["", "## Issues to fix", ""]
    L += [f"- {i}" for i in au["issues"]] or ["- None found."]
    if au["ok"]:
        L += ["", "Looks fine:", ""] + [f"- {o}" for o in au["ok"]]
    if au["bios"]:
        L += ["", "## How your pages describe you", "",
              "Engines blend these. If they disagree, pick one wording and use it everywhere.", ""]
        L += [f"- {_short(u)}: \"{b}\"" for u, b in au["bios"][:6]]
    L += ["", "## Name-collision risk", "", f"**{au['collision_risk'].title()}.** {au['collision_reason']}"]
    if au["collision_risk"] in ("high", "medium"):
        L.append("People with the same name can get blended into one answer. Use your name together with a "
                 "distinguishing detail (company, field, city) in page titles and bios, and link your profiles with "
                 "sameAs. The live check below shows whether it's happening.")
    if au["link_notes"]:
        L += ["", "## Links not read", ""] + [f"- {n}" for n in au["link_notes"]]
    L += ["", "## Questions people ask about you", "", "Saved to `questions.txt`:", ""]
    L += [f"- {q}" for q in questions]
    kf = known_for[0] if known_for else ""
    L += ["", "## Next step", "",
          f"Ask ChatGPT, Claude, Gemini and Perplexity \"Who is {name}{', ' + kf if kf else ''}?\" (full answers, "
          "with web search), plus Google's AI Overview, and compare each answer with these facts: what they get "
          "right, what they miss, what may be wrong, and whether they mix you up with someone else.", "",
          m.offer_line(SKILL, 5, 265).replace("check 5 of these live on ChatGPT and Google's AI answers",
                                              "check what 5 AI engines say about you"), "",
          m.footer(SKILL)]
    path = os.path.join(out, "profile_audit.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


# ─── main ─────────────────────────────────────────────────────────────────────

def load_from_dir(d):
    mapping = {}
    p = os.path.join(d, "_urls.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            mapping = json.load(f)
    pages = {}
    for fn in sorted(os.listdir(d)):
        fp = os.path.join(d, fn)
        if fn.lower().endswith((".html", ".htm")):
            with open(fp, encoding="utf-8", errors="replace") as f:
                pages[mapping.get(fn, fn)] = ("html", f.read())
        elif fn.lower().startswith("github") and fn.lower().endswith(".json"):
            with open(fp, encoding="utf-8") as f:
                data = json.load(f)
            pages[mapping.get(fn) or "https://github.com/" + (data.get("login") or "")] = ("github", data)
    return pages


def collect(args):
    """Fetch (or load) the links. Returns (raw_facts, pages, link_notes, extra_names)."""
    raw, pages, notes, names = [], [], [], []
    sources = OrderedDict()
    if args.from_dir:
        sources.update(load_from_dir(args.from_dir))
    for link in args.link or []:
        url = link if "//" in link else "https://" + link
        h = m.host(url)
        if any(h == d or h.endswith("." + d) for d in NO_FETCH):
            key = "linkedin" if "linkedin" in h else "x" if h in ("x.com", "twitter.com") else "website"
            raw.append({"key": key, "value": url.rstrip("/"), "source": "you (--link)", "how": "you"})
            notes.append(f"{url}: not read ({h} blocks automated requests). State its facts with --fact, "
                         "e.g. --fact \"role=Founder\".")
            continue
        user = github_user(url)
        if user:
            raw.append({"key": "github", "value": url.rstrip("/"), "source": "you (--link)", "how": "you"})
        if url in sources or args.from_dir:
            continue
        if args.no_fetch:
            notes.append(f"{url}: not read (--no-fetch).")
            continue
        if user:
            r = m.fetch(f"https://api.github.com/users/{user}", timeout=args.timeout)
            try:
                sources[url] = ("github", json.loads(r["text"])) if r["status"] == 200 else None
            except ValueError:
                sources[url] = None
            if not sources[url]:
                notes.append(f"{url}: GitHub API returned {r['error'] or r['status']} (rate limits are common; "
                             "try again later).")
                sources.pop(url)
        else:
            r = m.fetch(url, timeout=args.timeout)
            if r["status"] == 200 and r["text"]:
                sources[url] = ("html", r["text"])
            else:
                notes.append(f"{url}: could not be read ({r['error'] or r['status']}).")
        time.sleep(0.3)
    for url, (kind, data) in sources.items():
        if kind == "github":
            facts, info = facts_from_github(data, url)
            raw += facts
            if info["name"]:
                names.append(info["name"])
            pages.append({"url": url, "title": "GitHub profile", "words": None, "bio": info["bio"],
                          "person_schema": False, "person_same_as": [], "names_in_schema": [],
                          "profile_links": [], "is_about": False, "mentions_name": True})
        else:
            p = analyze_page(url, data, args.name)
            raw += p.pop("facts")
            pages.append(p)
            if not any(f["key"] == "website" for f in raw) and urlsplit(url).path.strip("/") in ("", "about"):
                raw.append({"key": "website", "value": "{0.scheme}://{0.netloc}".format(urlsplit(url)),
                            "source": url, "how": "page"})
            for pl in p["profile_links"] + p["person_same_as"]:
                h = m.host(pl)
                key = "github" if h == "github.com" else "linkedin" if "linkedin" in h else \
                    "x" if h in ("x.com", "twitter.com") else None
                if key:
                    raw.append({"key": key, "value": pl.rstrip("/"), "source": url, "how": "link on page"})
    return raw, pages, notes, names


def run(args):
    consent = require_consent(args)
    out = args.out or os.path.join("runs", SKILL, m.slugify(args.name))
    os.makedirs(out, exist_ok=True)
    stated = []
    if args.facts:
        with open(args.facts, encoding="utf-8") as f:
            stated += parse_facts_text(f.read())
    stated += [parse_fact_flag(s) for s in args.fact or []]
    known_for = list(args.known_for or []) + [v for k, v in stated if k == "known_for"]
    raw = [{"key": k, "value": norm_value(k, v), "source": "you", "how": "you"} for k, v in stated
           if k not in ("known_for",) and v]
    page_facts, pages, notes, names = collect(args)
    facts = merge_facts(raw + page_facts)
    aka = [f["value"] for f in facts if f["key"] == "aka"] + names
    facts = [f for f in facts if f["key"] != "aka"]
    au = audit(args.name, facts, pages, notes, consent)
    questions = build_questions(args.name, list(OrderedDict.fromkeys(known_for)), facts)
    data = {
        "name": args.name.strip(), "name_variants": name_variants(args.name, aka),
        "known_for": list(OrderedDict.fromkeys(known_for)), "facts": facts,
        "links": list(OrderedDict.fromkeys([u for u in (args.link or [])] + [p["url"] for p in pages])),
        "pages": pages, "audit": {k: v for k, v in au.items() if k != "bios"},
        "questions": questions, "consent": consent, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "privacy": "Built only from links and facts the user supplied. Kept in this folder; nothing is uploaded.",
    }
    m.save_json(os.path.join(out, "facts.json"), data)
    with open(os.path.join(out, "questions.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(questions) + "\n")
    path = write_audit(out, args.name, data["known_for"], facts, pages, au, questions)
    print(f"[{SKILL}] {len(facts)} fact(s), {len(au['issues'])} issue(s), name-collision risk "
          f"{au['collision_risk']}", file=sys.stderr)
    print(path)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True, help="Your full name as people write it")
    ap.add_argument("--known-for", action="append", help="What you're known for, e.g. 'founder of Acme' (repeatable)")
    ap.add_argument("--link", action="append", help="A page of yours: site, about page, GitHub, company page (repeatable)")
    ap.add_argument("--fact", action="append", help="A fact as key=value, e.g. role=Founder (repeatable)")
    ap.add_argument("--facts", help="File of 'key: value' lines")
    ap.add_argument("--from-dir", help="Saved HTML pages + _urls.json (and github*.json) instead of fetching")
    ap.add_argument("--no-fetch", action="store_true", help="Don't fetch links; use stated facts only")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--out", help=f"Output folder (default runs/{SKILL}/<name>)")
    add_consent_args(ap)
    run(ap.parse_args(argv))


if __name__ == "__main__":
    main()
