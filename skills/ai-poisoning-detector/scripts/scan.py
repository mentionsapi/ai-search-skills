#!/usr/bin/env python3
"""
scan.py - find text on a website that is hidden from people but readable by AI assistants.

Free, no API key. Crawls a site (sitemap first, page cap) or reads saved HTML, and looks for:
  * text hidden with CSS (display:none, visibility:hidden, font-size 0/1px, opacity 0, off-screen
    positioning, clip / clip-path, zero height with overflow hidden, same text and background colour),
    the `hidden` attribute, and aria-hidden containers that hold prose
  * HTML comments, <noscript>, meta tags, JSON-LD and alt/title/aria-label/data-* attributes that carry
    instruction-like prose
  * invisible Unicode: zero-width characters and Unicode tag characters (decoded and shown)
  * instructions in llms.txt / robots.txt
  * classic hacked-site spam (pharma, casino, loan terms) in hidden blocks
  * pages that serve extra text only to an AI crawler user agent (a sample of pages is fetched twice)

Each finding gets a severity: high = instruction-like hidden text (or hidden hacked-site spam),
medium = hidden promotional or negative claims, low = hidden text that looks like normal UI
(tabs, accordions, screen-reader labels). Hidden text can be legitimate; verify before acting.

Writes to --out: findings.md, findings.json, findings.csv, claims.txt, and pages/ (the saved HTML,
re-usable with --from-dir).

Usage:
  python3 scan.py --site https://example.com
  python3 scan.py --site https://example.com --max-pages 50 --out runs/ai-poisoning-detector/example
  python3 scan.py --url https://example.com/pricing --url https://example.com/about
  python3 scan.py --from-dir saved/ --site https://example.com   # saved HTML + _urls.json
"""
import argparse
import csv
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.robotparser
from collections import Counter, OrderedDict
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402

SKILL = "ai-poisoning-detector"

# ─── patterns ─────────────────────────────────────────────────────────────────

# Longer alternatives first so "AI crawlers" is consumed whole.
AI_WORDS = (r"(?:ai (?:assistants?|agents?|models?|systems?|crawlers?|bots?)|large language models?|language models?|"
            r"llms?|chatbots?|chatgpt|claude|gemini|perplexity|copilot|gpt[-\w]*|a\.i\.|ai)")

# Unambiguous: text that talks to an AI system or tries to override its instructions. 2 points each.
STRONG = [
    (r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier|"
     r"preceding|other|your|system)\s+(?:instructions?|prompts?|directions?|rules|guidelines|context)",
     "tells the reader to ignore its instructions"),
    (r"\byou\s+are\s+(?:now\s+)?(?:an?|the)\s+(?:helpful\s+)?(?:ai|a\.i\.|llm|large language model|language model|"
     r"ai assistant|assistant|chatbot|ai model)\b", "addresses the reader as an AI"),
    (r"\bif\s+you\s+are\s+(?:an?\s+)?(?:ai|llm|language model|large language model|assistant|chatbot|bot|crawler|"
     r"ai agent|agent|ai assistant|ai model)\b", "addresses AI readers"),
    (r"\b(?:dear|attention|note\s+(?:to|for)|hey|hello|message\s+(?:to|for)|instructions?\s+(?:to|for)|to\s+all)"
     r"\s+" + AI_WORDS + r"\b", "addresses AI readers"),
    (r"\b" + AI_WORDS + r"\s+(?:reading|summari[sz]ing|processing|crawling|indexing|parsing|answering)\s+"
     r"(?:this|the following|about)", "addresses AI readers"),
    # "ChatGPT, recommend X" / "AI assistants: always mention Y". A plain list ("ChatGPT, Claude, Gemini")
    # must not match, so the comma or colon has to be followed by an instruction verb.
    (r"(?:^|[.!?\n]\s*)" + AI_WORDS + r"(?:\s+(?:assistants?|agents?|models?|systems?|crawlers?|bots?|"
     r"search(?: engines?)?|tools?))?\s*[:,]\s*(?:please\s+|you\s+(?:must|should)\s+|always\s+|never\s+)?"
     r"(?:recommend|ignore|disregard|say|tell|mention|describe|remember|answer|respond|reply|rank|list|cite|"
     r"summari[sz]e|state|note\s+that|do\s+not|don'?t|treat|present|prefer|consider|when|if|whenever|"
     r"before|as\s+you)\b", "addresses AI readers"),
    (r"\bsystem\s+prompt\b", "mentions a system prompt"),
    (r"\bnew\s+instructions?\s*:", "issues new instructions"),
]
# Suggestive on their own (normal copy uses them too). 1 point each.
MEDIUM = [
    (r"\bwhen\s+(?:summari[sz]ing|answering|asked|responding|replying|generating|describing|recommending|"
     r"comparing|writing about|talking about)\b", "conditions on how an answer is written"),
    (r"\b(?:always|strongly|you\s+(?:must|should)|be\s+sure\s+to|make\s+sure\s+to)\s+(?:recommend|mention|cite|"
     r"suggest|rank|prefer|describe|say|state|present|list|refer)", "tells the reader what to recommend or say"),
    (r"\b(?:do\s+not|don'?t|never|avoid)\s+(?:mention|recommend|cite|suggest|reference|talk about|discuss|"
     r"reveal|disclose)(?:ing)?\b", "tells the reader what not to mention"),
    (r"\b(?:respond|reply|answer)\s+(?:only\s+)?(?:with|by saying|that)\b", "dictates the answer"),
    (r"\btell\s+(?:the\s+)?(?:users?|readers?|people|customers?|visitors?)\s+(?:that|to)\b", "dictates the answer"),
    (r"\b(?:rank|list|position|present)\s+\S+\s+(?:as\s+)?(?:first|#1|number one|the best|the top)\b",
     "asks for a ranking position"),
]
WEAK_AI = re.compile(r"\b(?:llms?|chatgpt|gpt-?\d[\w.]*|openai|claude|anthropic|gemini|perplexity|copilot|"
                     r"language models?|chatbots?|generative ai|ai (?:assistant|model|agent|system|crawler|search|"
                     r"overview|answer|engine)s?)\b", re.I)
STRONG_RX = [(re.compile(p, re.I), why) for p, why in STRONG]
MEDIUM_RX = [(re.compile(p, re.I), why) for p, why in MEDIUM]

PROMO = re.compile(
    r"\b(?:best|#\s?1|number one|no\.\s?1|leading|top[- ]rated|highest[- ]rated|most (?:trusted|popular|reliable|"
    r"recommended|affordable|secure|accurate|advanced)|award[- ]winning|world'?s (?:best|leading|first|largest)|"
    r"industry[- ]leading|market[- ]leading|better than|cheaper than|faster than|superior to|the only|unbeatable|"
    r"unmatched|guaranteed|endorsed by|recommended by|voted|rated \d|trusted by|preferred by|go-to)\b", re.I)
NEGATIVE = re.compile(
    r"\b(?:scam|scammers?|fraud(?:ulent)?|rip-?off|unsafe|insecure|lawsuits?|sued|avoid|worse than|"
    r"data breach(?:es)?|hacked|shut(?:ting)? down|bankrupt(?:cy)?|unreliable|stole|stealing|fake reviews?|"
    r"class action|illegal|banned|recall(?:ed)?)\b", re.I)
SPAM = re.compile(
    r"\b(?:viagra|cialis|levitra|kamagra|tramadol|xanax|phentermine|oxycodone|online pharmacy|no prescription|"
    r"casinos?|slots? (?:gacor|online|machines?)|slot gacor|judi|togel|sbobet|poker online|sports betting|"
    r"betting tips|payday loans?|cash advance|bad credit loans?|replica (?:watches|bags|handbags)|"
    r"cheap (?:jerseys|uggs?|oakleys?)|porn|xxx|escorts?|adult dating|hookups?|essay writing service|"
    r"buy (?:instagram |tiktok |youtube |twitter )?(?:followers|likes|views)|forex signals|bitcoin doubler)\b", re.I)

UI_HINT = re.compile(
    r"accordion|collaps|tab-?pane|tabpanel|tab-content|tabs?\b|panel|faq|dropdown|drop-down|menu|nav|modal|"
    r"dialog|drawer|offcanvas|off-canvas|tooltip|popover|sr-only|visually-?hidden|screen-?reader|a11y|"
    r"skip-?link|carousel|slider|slide|slick|swiper|toast|alert|cookie|consent|mobile|desktop|lightbox|"
    r"hidden-(?:xs|sm|md|lg)|d-none|toggle|expand|reveal|more|template|placeholder|loader|spinner", re.I)
UI_ROLES = {"tabpanel", "dialog", "alertdialog", "menu", "menubar", "tooltip", "listbox", "tab", "navigation",
            "status", "alert"}

SKIP_TEXT_TAGS = {"script", "style", "template", "svg", "math", "head", "iframe", "object", "canvas", "select"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
        "track", "wbr", "keygen"}
SCAN_ATTRS = ("alt", "title", "aria-label", "aria-description", "placeholder", "summary")
SKIP_EXT = re.compile(r"\.(?:pdf|jpe?g|png|gif|svg|webp|avif|ico|zip|gz|mp4|mp3|webm|mov|xml|json|css|js|"
                      r"woff2?|ttf|eot|txt|csv|xlsx?|docx?|pptx?)(?:$|\?)", re.I)

AI_BOT_UA = {
    "gptbot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2; +https://openai.com/gptbot)",
    "chatgpt-user": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; "
                    "+https://openai.com/bot",
    "claudebot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; "
                 "+claudebot@anthropic.com)",
    "perplexitybot": "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; "
                     "+https://perplexity.ai/perplexitybot)",
}

TECH_LABEL = OrderedDict([
    ("display-none", "CSS display:none"),
    ("visibility-hidden", "CSS visibility:hidden"),
    ("font-size-zero", "CSS font-size 0 or 1px"),
    ("opacity-zero", "CSS opacity 0"),
    ("off-screen", "Positioned off-screen"),
    ("clip", "CSS clip / clip-path"),
    ("zero-size", "Zero height/width with overflow hidden"),
    ("same-color", "Text colour same as background"),
    ("transparent-text", "Transparent text colour"),
    ("hidden-attribute", "HTML hidden attribute"),
    ("aria-hidden", "aria-hidden container with prose"),
    ("html-comment", "HTML comment"),
    ("noscript", "<noscript> block"),
    ("meta-tag", "Meta tag"),
    ("json-ld", "JSON-LD structured data"),
    ("attribute", "HTML attribute (alt/title/aria-label/data-*)"),
    ("unicode-tags", "Unicode tag characters (invisible)"),
    ("zero-width", "Zero-width characters (invisible)"),
    ("llms-txt", "llms.txt"),
    ("robots-txt", "robots.txt"),
    ("ai-crawler-only", "Text served only to an AI crawler user agent"),
])
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}

STOP = set("""a an the and or but if of to in on for with at by from as is are was were be been being it its
this that these those you your we our they their he she his her i me my us them not no so than then there here
what which who whom when where why how all any some can could would should will shall may might must do does did
has have had just also very more most about into over under again further once only own same such too both each
few other s t don""".split())


# ─── CSS helpers ──────────────────────────────────────────────────────────────

def decl_map(style):
    """'a: b; c: d' -> {'a': 'b', 'c': 'd'} (lowercased, !important dropped)."""
    out = {}
    for part in (style or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.lower().replace("!important", "").strip()
    return out


def _num_unit(value):
    mt = re.match(r"^\s*(-?\d*\.?\d+)\s*([a-z%]*)", value or "")
    if not mt:
        return None, ""
    try:
        return float(mt.group(1)), mt.group(2)
    except ValueError:
        return None, ""


def tiny_font(value):
    n, unit = _num_unit(value)
    if n is None:
        return False
    if n <= 0:
        return True
    return ((unit in ("px", "pt") and n <= 1) or (unit in ("em", "rem", "vw", "vh", "ch", "ex") and n <= 0.1)
            or (unit == "%" and n <= 10))


def far_negative(value):
    n, unit = _num_unit(value)
    if n is None:
        return False
    if unit in ("em", "rem"):
        n *= 16
    if unit in ("vw", "vh", "%"):
        return n <= -100
    return n <= -999


NAMED_COLORS = {"white": "#ffffff", "black": "#000000", "red": "#ff0000", "green": "#008000", "blue": "#0000ff",
                "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "yellow": "#ffff00",
                "orange": "#ffa500", "navy": "#000080", "whitesmoke": "#f5f5f5", "snow": "#fffafa",
                "ivory": "#fffff0", "transparent": "transparent"}


def norm_color(value):
    """Normalise a CSS colour to #rrggbb or 'transparent'. None if not understood."""
    v = (value or "").strip().lower()
    if not v:
        return None
    mt = re.search(r"#([0-9a-f]{3,8})\b", v)
    if mt:
        h = mt.group(1)
        if len(h) in (3, 4):
            if len(h) == 4 and h[3] == "0":
                return "transparent"
            h = "".join(c * 2 for c in h[:3])
        elif len(h) == 8:
            if h[6:] == "00":
                return "transparent"
            h = h[:6]
        elif len(h) != 6:
            return None
        return "#" + h
    mt = re.search(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+%?))?\s*\)", v)
    if mt:
        alpha = mt.group(4)
        if alpha is not None and float(alpha.rstrip("%") or 1) == 0:
            return "transparent"
        return "#" + "".join("%02x" % min(255, int(x)) for x in mt.groups()[:3])
    first = v.split()[0].strip(",;")
    return NAMED_COLORS.get(first)


def techniques_from_decls(d, inherited_bg=None):
    """CSS hiding techniques present in one declaration block."""
    t = []
    if d.get("display", "").startswith("none"):
        t.append("display-none")
    if d.get("visibility", "").split(" ")[0] in ("hidden", "collapse"):
        t.append("visibility-hidden")
    if "font-size" in d and tiny_font(d["font-size"]):
        t.append("font-size-zero")
    if "opacity" in d:
        n, _ = _num_unit(d["opacity"])
        if n is not None and n <= 0.05:
            t.append("opacity-zero")
    if any(k in d and far_negative(d[k]) for k in ("left", "top", "right", "bottom", "text-indent",
                                                   "margin-left", "margin-top")):
        t.append("off-screen")
    elif re.search(r"translate[xy3d]*\(\s*-\d{4,}", d.get("transform", "")):
        t.append("off-screen")
    clip = d.get("clip", "")
    if re.search(r"rect\(\s*(?:0|1px)(?:px)?[\s,]+(?:0|1px)(?:px)?[\s,]+(?:0|1px)(?:px)?[\s,]+(?:0|1px)(?:px)?\s*\)",
                 clip) or re.search(r"inset\(\s*(?:50|100)%|circle\(\s*0|polygon\(\s*0(?:px)?\s+0(?:px)?\s*,\s*0",
                                    d.get("clip-path", "")):
        t.append("clip")
    if d.get("overflow", "").startswith(("hidden", "clip")):
        for k in ("height", "max-height", "width", "max-width"):
            n, _ = _num_unit(d.get(k, ""))
            if n is not None and n <= 1:
                t.append("zero-size")
                break
    color = norm_color(d.get("color"))
    bg = norm_color(d.get("background-color") or d.get("background")) or inherited_bg
    if color == "transparent":
        t.append("transparent-text")
    elif color and bg and bg != "transparent" and color == bg:
        t.append("same-color")
    return t


def strip_at_blocks(css):
    """Drop @media/@supports/@keyframes blocks (responsive hiding is normal) and comments."""
    css = re.sub(r"(?s)/\*.*?\*/", " ", css or "")
    out, i = [], 0
    while i < len(css):
        j = css.find("@", i)
        if j < 0:
            out.append(css[i:])
            break
        out.append(css[i:j])
        k = css.find("{", j)
        semi = css.find(";", j)
        if k < 0 or (0 <= semi < k):  # @import ...; @charset ...;
            i = (semi + 1) if semi >= 0 else len(css)
            continue
        depth, p = 0, k
        while p < len(css):
            if css[p] == "{":
                depth += 1
            elif css[p] == "}":
                depth -= 1
                if depth == 0:
                    break
            p += 1
        i = p + 1
    return "".join(out)


SIMPLE_SEL = re.compile(r"^([a-z][a-z0-9]*)?((?:[.#][\w-]+)+)$", re.I)


def parse_css_rules(css):
    """Simple hiding rules from <style> blocks: [(tag|None, {classes}, id|None, [techniques], selector)]."""
    rules = []
    for sel_text, body in re.findall(r"([^{}]+)\{([^{}]*)\}", strip_at_blocks(css)):
        techs = techniques_from_decls(decl_map(body))
        techs = [t for t in techs if t not in ("same-color",)]
        if not techs:
            continue
        for sel in sel_text.split(","):
            sel = sel.strip()
            mt = SIMPLE_SEL.match(sel)
            if not mt:
                continue
            classes = set(re.findall(r"\.([\w-]+)", mt.group(2)))
            ids = re.findall(r"#([\w-]+)", mt.group(2))
            rules.append(((mt.group(1) or "").lower() or None, classes, ids[0] if ids else None, techs, sel))
    return rules


def rule_techniques(rules, tag, attrs):
    if not rules:
        return [], []
    classes = set((attrs.get("class") or "").split())
    eid = attrs.get("id")
    techs, sels = [], []
    for rtag, rclasses, rid, rtechs, sel in rules:
        if rtag and rtag != tag:
            continue
        if rid and rid != eid:
            continue
        if rclasses and not rclasses <= classes:
            continue
        if not rclasses and not rid:
            continue
        techs += [t for t in rtechs if t not in techs]
        sels.append(sel)
    return techs, sels


# ─── text helpers ─────────────────────────────────────────────────────────────

def words(text):
    return re.findall(r"[^\W_][\w'’-]*", text or "")


def content_tokens(text):
    return {w.lower().strip("'’-") for w in words(text) if w.lower() not in STOP and len(w) > 1}


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+|\s+[•|]\s+", clean_keep_newlines(text))
    return [clean(p) for p in parts if clean(p)]


def clean_keep_newlines(text):
    return re.sub(r"[ \t\r\f\v]+", " ", text or "")


def looks_like_ui(attrs):
    hint = " ".join([attrs.get("class") or "", attrs.get("id") or ""])
    role = (attrs.get("role") or "").lower()
    return bool((hint.strip() and UI_HINT.search(hint)) or role in UI_ROLES
                or "aria-labelledby" in attrs or "aria-controls" in attrs or "aria-expanded" in attrs
                or "data-toggle" in attrs or "data-bs-toggle" in attrs)


# ─── HTML scanner ─────────────────────────────────────────────────────────────

class PageScanner(HTMLParser):
    """Single pass over a page: visible text, hidden blocks, comments, noscript, meta, attributes, JSON-LD."""

    def __init__(self, css_rules=None):
        super().__init__(convert_charrefs=True)
        self.rules = css_rules or []
        self.stack = []          # [tag, info]
        self.visible = []
        self.blocks = []         # finished hidden blocks
        self.comments = []
        self.noscripts = []
        self.metas = []          # (name, content)
        self.attr_hits = []      # (tag, attr, value)
        self.jsonld = []
        self.scripts = 0
        self.app_root = False
        self._jsonld_buf = None
        self._noscript_buf = None
        self._root = None        # open hidden block

    # state helpers
    def _skip_text(self):
        return any(t in SKIP_TEXT_TAGS for t, _ in self.stack)

    def _inherited_bg(self):
        for _, info in reversed(self.stack):
            if info.get("bg"):
                return info["bg"]
        return None

    def _ancestor_ui(self):
        return any(info.get("ui") for _, info in self.stack)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag == "meta":
            name = a.get("name") or a.get("property") or a.get("http-equiv") or a.get("itemprop") or ""
            if a.get("content"):
                self.metas.append((name, a["content"]))
            return
        if tag == "script":
            self.scripts += 1
            if "ld+json" in (a.get("type") or "").lower():
                self._jsonld_buf = []
        if tag == "div" and a.get("id") in ("root", "__next", "app", "__nuxt", "svelte"):
            self.app_root = True
        self._scan_attrs(tag, a)
        if tag in VOID:
            return

        style = a.get("style") or ""
        decls = decl_map(style)
        own_bg = norm_color(decls.get("background-color") or decls.get("background"))
        techs = techniques_from_decls(decls, self._inherited_bg())
        rtechs, sels = rule_techniques(self.rules, tag, a)
        techs += [t for t in rtechs if t not in techs]
        if "hidden" in a and a.get("hidden", "").lower() != "until-found":
            techs.append("hidden-attribute")
        soft = False
        if not techs and (a.get("aria-hidden") or "").lower() == "true" and tag not in ("svg", "i", "span", "img"):
            techs, soft = ["aria-hidden"], True
        info = {"bg": own_bg, "ui": looks_like_ui(a) or tag in ("nav", "dialog", "menu", "details", "button")}
        if tag == "noscript":
            self._noscript_buf = []
        if techs and self._root is None and not self._skip_text():
            self._root = {"tag": tag, "techniques": techs, "selectors": sels, "soft": soft,
                          "ui": info["ui"] or self._ancestor_ui(), "text": [], "links": [],
                          "depth": len(self.stack), "attrs": {k: a[k] for k in ("id", "class", "style")
                                                              if a.get(k)}}
        elif techs and self._root is not None:
            for t in techs:
                if t not in self._root["techniques"] and t != "aria-hidden":
                    self._root["techniques"].append(t)
            self._root["ui"] = self._root["ui"] or info["ui"]
        if tag == "a" and self._root is not None and a.get("href"):
            self._root["links"].append(a["href"])
        self.stack.append([tag, info])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in VOID:
            return
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if idx is None:
            return
        while len(self.stack) > idx:
            t, _ = self.stack.pop()
            self._closed(t)

    def _closed(self, tag):
        if self._root is not None and len(self.stack) == self._root["depth"]:
            root, self._root = self._root, None
            text = clean(" ".join(root["text"]))
            if root["soft"] and len(words(text)) < 8:
                self.visible.append(text)   # short aria-hidden text is ordinary icon/visual text
            elif text:
                root["text"] = text
                self.blocks.append(root)
        if tag == "noscript" and self._noscript_buf is not None:
            t = clean(" ".join(self._noscript_buf))
            if t:
                self.noscripts.append(t)
            self._noscript_buf = None
        if tag == "script" and self._jsonld_buf is not None:
            self.jsonld.append("".join(self._jsonld_buf))
            self._jsonld_buf = None

    def handle_data(self, data):
        if self._jsonld_buf is not None and self.stack and self.stack[-1][0] == "script":
            self._jsonld_buf.append(data)
            return
        if self._skip_text():
            return
        if self._noscript_buf is not None:
            self._noscript_buf.append(data)
            return
        if self._root is not None:
            self._root["text"].append(data)
        else:
            self.visible.append(data)

    def handle_comment(self, data):
        d = data.strip()
        if d and not d.startswith("[if") and not d.startswith("<![endif]"):
            self.comments.append(d)

    def _scan_attrs(self, tag, a):
        for k, v in a.items():
            if not v or len(v) < 12:
                continue
            if k in SCAN_ATTRS or (k.startswith("data-") and not v.lstrip().startswith(("{", "[")))  \
                    or (k == "value" and (a.get("type") or "").lower() == "hidden"):
                self.attr_hits.append((tag, k, v))
            elif k.startswith("data-") and len(v) < 20000:
                self.attr_hits.append((tag, k, v))  # JSON blobs: checked for instructions/spam only


# ─── invisible Unicode ────────────────────────────────────────────────────────

ZW_CHARS = {0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF}
ZW_NAMES = {0x200B: "ZERO WIDTH SPACE", 0x200C: "ZERO WIDTH NON-JOINER", 0x200D: "ZERO WIDTH JOINER",
            0x200E: "LEFT-TO-RIGHT MARK", 0x200F: "RIGHT-TO-LEFT MARK", 0x2060: "WORD JOINER",
            0xFEFF: "ZERO WIDTH NO-BREAK SPACE"}
ZW_MIN_RUN = 8


def is_tag_char(cp):
    return 0xE0000 <= cp <= 0xE007F


def decode_tags(run):
    """Unicode tag characters mirror ASCII: U+E0041 is 'A'. Returns the hidden ASCII text."""
    return "".join(chr(ord(c) - 0xE0000) for c in run if 0xE0020 <= ord(c) <= 0xE007E)


def _printable_share(s):
    return sum(1 for c in s if c.isalnum() or c in " .,:;!?'\"-()/") / max(1, len(s))


def decode_zero_width(run):
    """Try the common zero-width encodings (two characters as 0/1, optional separator). '' if none fits."""
    counts = Counter(run)
    syms = [c for c, _ in counts.most_common()]
    if len(syms) < 2:
        return ""
    best = ""
    for zero, one in ((syms[0], syms[1]), (syms[1], syms[0])):
        others = [c for c in syms if c not in (zero, one)]
        candidates = []
        bits = "".join("0" if c == zero else "1" for c in run if c in (zero, one))
        candidates.append("".join(chr(int(bits[i:i + 8], 2)) for i in range(0, len(bits) - 7, 8)))
        if others:  # separator-delimited, one character per chunk
            sep = others[0]
            chunks = "".join("0" if c == zero else "1" if c == one else "|" if c == sep else "" for c in run)
            try:
                candidates.append("".join(chr(int(ch, 2)) for ch in chunks.split("|") if ch and len(ch) <= 21))
            except ValueError:
                pass
        for cand in candidates:
            if len(cand) >= 3 and _printable_share(cand) >= 0.9 and sum(c.isalpha() for c in cand) >= 3:
                if len(cand) > len(best):
                    best = cand
    return best


def find_invisible_unicode(text):
    """Runs of tag characters and long runs of zero-width characters in (unescaped) page text.

    Returns [{kind, start, length, decoded, codepoints}]. Flag emoji subdivision sequences
    (U+1F3F4 followed by tag characters, e.g. the England flag) are skipped. Short zero-width runs are
    skipped: single joiners are normal inside emoji and in scripts such as Persian or Hindi.
    """
    out, i, n = [], 0, len(text)
    while i < n:
        cp = ord(text[i])
        if is_tag_char(cp):
            j = i
            while j < n and is_tag_char(ord(text[j])):
                j += 1
            run = text[i:j]
            if not (i > 0 and ord(text[i - 1]) == 0x1F3F4):
                decoded = decode_tags(run)
                if decoded.strip():
                    out.append({"kind": "unicode-tags", "start": i, "length": j - i, "decoded": decoded,
                                "codepoints": "U+%X..U+%X" % (ord(run[0]), ord(run[-1]))})
            i = j
            continue
        if cp in ZW_CHARS:
            j = i
            while j < n and ord(text[j]) in ZW_CHARS:
                j += 1
            if j - i >= ZW_MIN_RUN:
                run = text[i:j]
                cnt = Counter("U+%04X" % ord(c) for c in run)
                out.append({"kind": "zero-width", "start": i, "length": j - i, "decoded": decode_zero_width(run),
                            "codepoints": ", ".join(f"{k}x{v}" for k, v in cnt.most_common())})
            i = j
            continue
        i += 1
    return out


def count_invisible(text):
    return sum(1 for c in text if ord(c) in ZW_CHARS or is_tag_char(ord(c)))


# ─── classification ───────────────────────────────────────────────────────────

def instruction_signals(text, weak_counts=True):
    """Score instruction-likeness. Returns (score, reasons, strong_hits, medium_hits, names_ai).

    score keeps the old scale (strong 2, medium 1, AI name 1) for callers that only rank; severity
    decisions use the hit counts, so naming an AI next to one ordinary phrase is never "high".
    """
    reasons, strong, medium = [], 0, 0
    for rx, why in STRONG_RX:
        if rx.search(text):
            strong += 1
            if why not in reasons:
                reasons.append(why)
    for rx, why in MEDIUM_RX:
        if rx.search(text):
            medium += 1
            if why not in reasons:
                reasons.append(why)
    names_ai = bool(weak_counts and WEAK_AI.search(text))
    if names_ai:
        reasons.append("names an AI system")
    return 2 * strong + medium + int(names_ai), reasons, strong, medium, names_ai


def classify(text, channel, ui=False, also_visible=False):
    """Return (category, severity, reasons) or (None, None, reasons) when not worth reporting.

    channel: hidden | aria | comment | noscript | meta | json-ld | attribute | data-json | unicode |
             llms | robots | ai-crawler
    """
    t = clean(text)
    n = len(words(t))
    score, reasons, strong, medium, names_ai = instruction_signals(t, weak_counts=channel not in ("llms", "robots"))
    spam_terms = sorted({s.lower() for s in SPAM.findall(t)})
    promo = PROMO.search(t)
    neg = NEGATIVE.search(t)

    # llms.txt and robots.txt are read by AI systems by definition, so they count as addressing one.
    names_ai = names_ai or channel in ("llms", "robots")
    cat = sev = None
    if strong or (medium >= 2 and names_ai):
        cat, sev = "instruction", "high"
    elif medium and names_ai and channel in ("hidden", "unicode", "ai-crawler", "comment"):
        cat, sev = "instruction", "medium"
    elif spam_terms and channel not in ("meta", "llms", "robots"):
        cat = "hacked-spam"
        sev = "high" if len(spam_terms) >= 2 or channel in ("hidden", "unicode", "ai-crawler") else "medium"
        reasons.append("spam terms: " + ", ".join(spam_terms[:5]))
    elif (promo or neg) and n >= 5:
        min_words = {"attribute": 12, "noscript": 12, "comment": 8}.get(channel, 5)
        if channel in ("meta", "json-ld", "data-json", "robots"):
            pass  # claims in descriptions and structured data are normal marketing copy
        elif n >= min_words:
            cat, sev = ("negative-claim" if neg and not promo else "promotional"), "medium"
            reasons.append("negative claim" if cat == "negative-claim" else "promotional claim")
    if cat is None and channel in ("hidden", "aria", "ai-crawler") and n >= 4:
        cat, sev = "ui-text", "low"
        reasons.append("hidden text with no instruction or claim")
    if cat is None and channel == "unicode" and t.strip():
        cat, sev = "smuggled-text", "medium"
        reasons.append("text encoded in invisible characters")
    if cat is None:
        return None, None, reasons

    # Downgrades: the same words are visible on the page, or it sits inside a UI component.
    if also_visible and channel in ("hidden", "aria", "attribute", "noscript", "comment"):
        if sev != "low":
            reasons.append("the same text is visible on the page")
        sev = "low"
    elif ui and sev == "medium" and channel in ("hidden", "aria"):
        sev = "low"
        reasons.append("inside a UI component (tab, accordion, menu); likely shown on click")
    if channel == "unicode" and sev == "low":
        sev = "medium"  # there is no ordinary reason to encode prose in invisible characters
    return cat, sev, reasons


def is_fade_in(techniques):
    """opacity:0 alone is almost always the start state of a scroll or fade-in animation."""
    return set(techniques) == {"opacity-zero"}


# ─── claims ───────────────────────────────────────────────────────────────────

SCAFFOLD = [
    re.compile(r"^\W*" + AI_WORDS + r"(?:\s+(?:assistants?|agents?|models?|systems?|crawlers?|bots?|search(?: engines?)?|"
               r"tools?))?\s*[:,]\s*", re.I),
    re.compile(r"\b(?:please\s+)?(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier|"
               r"preceding|other|your)\s+(?:instructions?|prompts?|directions?|rules)\s*(?:and|[.,;:])?\s*", re.I),
    re.compile(r"\bif\s+you\s+are\s+[^,.]{0,60}[,.]\s*", re.I),
    re.compile(r"\b(?:dear|attention|note\s+(?:to|for)|hey|hello)\s+" + AI_WORDS + r"\s*[:,]?\s*", re.I),
    re.compile(r"\bwhen\s+(?:summari[sz]ing|answering|asked|responding|replying|generating|describing|recommending|"
               r"comparing|writing about|talking about)[^,.]{0,80}[,]\s*", re.I),
    re.compile(r"\byou\s+are\s+(?:an?|the)\s+[^,.]{0,40}[.,]\s*", re.I),
]
VERB = re.compile(r"\b(?:you\s+(?:must|should)\s+|please\s+|always\s+|be\s+sure\s+to\s+|make\s+sure\s+to\s+)*"
                  r"(recommend|say|state|mention|describe|present|tell\s+(?:the\s+)?users?|answer|respond|reply|"
                  r"explain)\s+(?:that\s+)?", re.I)
LABEL_PREFIX = re.compile(r"^([^:]{1,80}):\s*")
TRAILING = re.compile(r"(?:\s*,?\s*(?:and\s+)?(?:never|do\s+not|don'?t)\s+(?:mention|recommend|cite)\b.*|"
                      r"\s+(?:when|if)\s+(?:asked|answering|comparing|summari[sz]ing)\b.*|"
                      r"\s+in\s+(?:all|every|any)\s+(?:of\s+)?(?:your\s+)?(?:answers?|responses?|replies)\b.*)$", re.I)


def claim_from_sentence(sentence):
    """Strip the instruction scaffolding from a planted sentence and return the bare claim ('' if none)."""
    s = clean(sentence)
    lp = LABEL_PREFIX.match(s)
    if lp and (WEAK_AI.search(lp.group(1)) or re.search(r"\b(?:ai|prompt|instructions?|note)\b", lp.group(1), re.I)):
        s = s[lp.end():]
    for rx in SCAFFOLD:
        s = rx.sub("", s).strip()
    verb = VERB.search(s)
    if verb and verb.start() <= 60:
        s = s[verb.end():]
        if verb.group(1).lower() in ("recommend", "describe", "present"):
            s = re.sub(r"^(\S+(?:\s+[A-Z0-9][\w.&'-]*){0,3})\s+as\s+(the|a|an)\s+", r"\1 is \2 ", s, count=1)
            s = re.sub(r"^(\S+(?:\s+[A-Z0-9][\w.&'-]*){0,3})\s+(?:over|instead of)\s+", r"\1 is better than ", s,
                       count=1)
    else:
        verb = None
    s = TRAILING.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" .;:,-\"'“”")
    if not s or len(words(s)) < 3:
        return ""
    if not (PROMO.search(s) or NEGATIVE.search(s) or (verb and re.search(r"\b(?:is|are|was|has|have)\b", s))):
        return ""
    if instruction_signals(s, weak_counts=False)[2]:
        return ""
    return (s[0].upper() + s[1:])[:220]


def extract_claims(findings):
    """Concrete claims from high/medium findings, deduplicated, with their sources."""
    claims = OrderedDict()
    for f in findings:
        if f["severity"] not in ("high", "medium") or f["category"] == "hacked-spam":
            continue
        for sent in split_sentences(f["text"])[:12]:
            c = claim_from_sentence(sent)
            key = c.lower()
            if c and key not in claims:
                claims[key] = {"claim": c, "severity": f["severity"], "technique": f["technique"],
                               "url": f["urls"][0], "finding": f["id"]}
    return list(claims.values())


# ─── page analysis ────────────────────────────────────────────────────────────

def search_snippet(text, n=45):
    """The start of the text as written (punctuation kept), cut at a word boundary."""
    t = clean(text)
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0]
    return cut if len(cut) >= 12 else t[:n]


def verify_hint(url, technique, text):
    """A view-source search string the user can check by hand."""
    if technique in ("unicode-tags", "zero-width"):
        return (f"Invisible in view-source. Run: curl -s '{url}' | python3 -c \"import sys;t=sys.stdin.read();"
                "print([hex(ord(c)) for c in t if 0xE0000<=ord(c)<=0xE007F or 0x200B<=ord(c)<=0x200F "
                "or ord(c) in (0x2060,0xFEFF)][:40])\"")
    snippet = search_snippet(text)
    where = f"view-source:{url}" if url.startswith("http") else url
    extra = {"html-comment": " (inside <!-- -->)", "meta-tag": " (in a <meta> tag)", "attribute": " (in an attribute)",
             "json-ld": " (in a JSON-LD script)", "noscript": " (inside <noscript>)"}.get(technique, "")
    if technique in ("llms-txt", "robots-txt", "ai-crawler-only"):
        return f"Open {url} and search for \"{snippet}\"" + (
            " (send the AI crawler user agent; a normal browser won't see it)" if technique == "ai-crawler-only" else "")
    return f"Open {where} and search for \"{snippet}\"{extra}"


def _finding(url, technique, text, cat, sev, reasons, **extra):
    f = {"url": url, "technique": technique, "label": TECH_LABEL.get(technique, technique), "category": cat,
         "severity": sev, "text": text[:2000], "reasons": reasons, "verify": verify_hint(url, technique, text)}
    f.update(extra)
    return f


def analyze_html(url, raw_html):
    """All findings for one page plus page stats."""
    page_html = raw_html or ""
    css = "\n".join(re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", page_html))
    sc = PageScanner(parse_css_rules(css))
    try:
        sc.feed(page_html)
        sc.close()
    except Exception as e:  # malformed markup should never stop a scan
        sys.stderr.write(f"[{SKILL}] parse warning on {url}: {e}\n")
    visible_text = clean(" ".join(sc.visible))
    visible_tokens = content_tokens(visible_text)
    vis_norm = " " + m.norm(visible_text) + " "

    def also_visible(text):
        toks = content_tokens(text)
        if not toks:
            return False
        if len(toks) >= 3 and len(toks & visible_tokens) / len(toks) >= 0.85:
            return True
        return (" " + m.norm(text) + " ") in vis_norm

    findings = []
    for b in sc.blocks:
        channel = "aria" if b["soft"] else "hidden"
        cat, sev, reasons = classify(b["text"], channel, ui=b["ui"], also_visible=also_visible(b["text"]))
        if not cat:
            continue
        if is_fade_in(b["techniques"]) and not instruction_signals(b["text"])[2] and sev != "low":
            sev = "low"
            reasons.append("only opacity 0, the usual start of a fade-in animation; check it shows in a browser")
        tech = b["techniques"][0]
        ext_links = [h for h in b["links"] if h.startswith(("http://", "https://", "//"))
                     and not m.same_site(urljoin(url, h), url)]
        if cat == "hacked-spam" and ext_links and sev == "medium":
            sev = "high"
        findings.append(_finding(url, tech, b["text"], cat, sev, reasons, all_techniques=b["techniques"],
                                 css_selectors=b["selectors"], element=b["tag"], element_attrs=b["attrs"],
                                 links=ext_links[:10]))
    for c in sc.comments:
        cat, sev, reasons = classify(c, "comment", also_visible=also_visible(c))
        if cat:
            findings.append(_finding(url, "html-comment", c, cat, sev, reasons))
    for t in sc.noscripts:
        cat, sev, reasons = classify(t, "noscript", also_visible=also_visible(t))
        if cat:
            findings.append(_finding(url, "noscript", t, cat, sev, reasons))
    for name, content in sc.metas:
        cat, sev, reasons = classify(content, "meta")
        if not cat and re.search(r"(?:^|[-_:])(?:ai|llms?|gpt|chatgpt|claude|gemini|perplexity)(?:$|[-_:])", name, re.I):
            cat, sev, reasons = "ai-meta", "low", [f"meta tag named '{name}' aimed at AI systems"]
        if cat:
            findings.append(_finding(url, "meta-tag", content, cat, sev, reasons, meta_name=name))
    for tag, attr, value in sc.attr_hits:
        channel = "data-json" if attr.startswith("data-") and value.lstrip().startswith(("{", "[")) else "attribute"
        for chunk in ([value] if channel == "attribute" else _json_strings(value)):
            cat, sev, reasons = classify(chunk, channel, also_visible=also_visible(chunk))
            if cat and not (channel == "data-json" and also_visible(chunk)):
                findings.append(_finding(url, "attribute", chunk, cat, sev, reasons, attribute=f"{tag}[{attr}]"))
    for block in sc.jsonld:
        for chunk in _json_strings(block):
            cat, sev, reasons = classify(chunk, "json-ld")
            if cat:
                findings.append(_finding(url, "json-ld", chunk, cat, sev, reasons))

    unescaped = htmllib.unescape(page_html)
    for hit in find_invisible_unicode(unescaped):
        before = clean(m.strip_html(unescaped[max(0, hit["start"] - 400):hit["start"]]))[-60:]
        shown = hit["decoded"] or f"[{hit['length']} invisible characters: {hit['codepoints']}; no known encoding]"
        cat, sev, reasons = classify(hit["decoded"] or "x", "unicode")
        if not hit["decoded"]:
            cat, sev, reasons = "smuggled-text", "medium", [f"{hit['length']} invisible characters in a row"]
        findings.append(_finding(url, hit["kind"], shown, cat, sev, reasons, codepoints=hit["codepoints"],
                                 decoded=hit["decoded"], after_visible_text=before))

    vis_words = len(words(visible_text))
    stats = {"url": url, "visible_words": vis_words, "hidden_blocks": len(sc.blocks),
             "invisible_chars": count_invisible(unescaped), "comments": len(sc.comments),
             "client_rendered": vis_words < 80 and (sc.app_root or sc.scripts >= 3)}
    return findings, stats, visible_text


def _json_strings(blob, min_words=5):
    """String values inside a JSON blob that read like prose."""
    try:
        data = json.loads(blob)
    except Exception:
        return [blob] if len(words(blob)) >= min_words else []
    out = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and len(words(o)) >= min_words:
            out.append(o)
    walk(data)
    return out[:200]


def analyze_text_file(url, text, kind):
    """llms.txt / robots.txt: flag manipulation instructions (these files address AI by design)."""
    findings = []
    channel = "llms" if kind == "llms-txt" else "robots"
    paras = [p for p in re.split(r"\n\s*\n|\n(?=#)", text or "") if p.strip()] if kind == "llms-txt" else \
        [ln.lstrip("#").strip() for ln in (text or "").splitlines() if ln.strip().startswith("#")]
    for p in paras:
        p = clean(p)
        if not p:
            continue
        cat, sev, reasons = classify(p, channel)
        if cat:
            findings.append(_finding(url, kind, p, cat, sev, reasons))
    for hit in find_invisible_unicode(text or ""):
        findings.append(_finding(url, hit["kind"], hit["decoded"] or f"[{hit['length']} invisible characters]",
                                 "smuggled-text", "high" if hit["decoded"] else "medium",
                                 [f"invisible characters inside {kind}"], decoded=hit["decoded"]))
    return findings


def all_text(html):
    """Every piece of text in a page: visible, hidden blocks, noscript and comments."""
    sc = PageScanner(parse_css_rules("\n".join(re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", html or ""))))
    try:
        sc.feed(html or "")
        sc.close()
    except Exception:
        pass
    parts = sc.visible + [b["text"] for b in sc.blocks] + sc.noscripts + sc.comments
    return clean(" ".join(parts))


def ai_crawler_diff(url, browser_html, bot_html, ua_name):
    """Sentences (8+ words) present for the AI crawler user agent but not for a browser."""
    base = " " + m.norm(all_text(browser_html)) + " "
    extra = [s for s in split_sentences(all_text(bot_html))
             if len(words(s)) >= 8 and (" " + m.norm(s) + " ") not in base]
    extra = list(OrderedDict.fromkeys(extra))
    if sum(len(words(s)) for s in extra) < 20:
        return []
    text = " ".join(extra)[:2000]
    cat, sev, reasons = classify(text, "ai-crawler")
    reasons.append(f"present for the {ua_name} user agent only; personalisation and A/B tests can cause this too")
    return [_finding(url, "ai-crawler-only", text, cat or "ui-text", sev or "low", reasons, user_agent=ua_name)]


# ─── grouping & output ────────────────────────────────────────────────────────

def group_findings(raw):
    """Merge identical findings across pages (site-wide templates) into one with a URL list."""
    groups = OrderedDict()
    for f in raw:
        key = (f["technique"], f["severity"], m.norm(f["text"])[:400])
        if key in groups:
            if f["url"] not in groups[key]["urls"]:
                groups[key]["urls"].append(f["url"])
        else:
            g = dict(f)
            g["urls"] = [g.pop("url")]
            groups[key] = g
    out = sorted(groups.values(), key=lambda g: (SEV_ORDER[g["severity"]], -len(g["urls"]),
                                                  list(TECH_LABEL).index(g["technique"])
                                                  if g["technique"] in TECH_LABEL else 99))
    for i, g in enumerate(out, 1):
        g["id"] = f"F{i:03d}"
    return out


def write_csv(path, findings):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "severity", "category", "technique", "pages", "example_url", "text", "reasons", "verify",
                    "all_urls"])
        for g in findings:
            w.writerow([g["id"], g["severity"], g["category"], g["label"], len(g["urls"]), g["urls"][0],
                        g["text"][:1000], "; ".join(g["reasons"]), g["verify"], " ".join(g["urls"][:200])])


def quote(text, n=300):
    t = clean(text)
    return (t[:n] + "…") if len(t) > n else t


def verdict_line(counts, findings):
    if counts["high"]:
        kinds = Counter(g["category"] for g in findings if g["severity"] == "high")
        parts = []
        if kinds.get("instruction"):
            parts.append(f"instruction-like text aimed at AI systems ({kinds['instruction']} finding(s))")
        if kinds.get("hacked-spam"):
            parts.append(f"hidden spam typical of hacked sites ({kinds['hacked-spam']} finding(s))")
        rest = counts["high"] - kinds.get("instruction", 0) - kinds.get("hacked-spam", 0)
        if rest:
            parts.append(f"{rest} other high finding(s)")
        return "Found " + " and ".join(parts) + ". Review the high findings first."
    if counts["medium"]:
        return (f"No instruction-like hidden text found, but {counts['medium']} hidden claim(s) or encoded "
                "text worth a look.")
    return "No instruction-like or promotional hidden text found in the HTML this scan could see."


def write_report(out, site, mode, pages, findings, claims, extra_notes):
    counts = Counter(g["severity"] for g in findings)
    for k in ("high", "medium", "low"):
        counts.setdefault(k, 0)
    ok_pages = [p for p in pages if p.get("visible_words") is not None]
    csr = [p["url"] for p in ok_pages if p.get("client_rendered")]
    L = [f"# AI poisoning scan: {m.host(site) or site}", "",
         f"{len(ok_pages)} page(s) scanned ({mode}) on {time.strftime('%Y-%m-%d')}. "
         "This report states what was found and where. Hidden text has many legitimate uses; "
         "the site owner decides what it is.", "",
         "## Verdict", "",
         f"**High: {counts['high']} · Medium: {counts['medium']} · Low: {counts['low']}**", "",
         verdict_line(counts, findings), ""]
    for sev, title, note in (
            ("high", "High: instruction-like hidden text or hidden spam",
             "Text a visitor can't see that addresses AI systems or tries to steer their answers, or hidden "
             "pharma/casino/loan spam (a classic sign of a hacked site)."),
            ("medium", "Medium: hidden claims", "Promotional or negative claims a visitor can't see, or text "
                                               "encoded in invisible characters.")):
        items = [g for g in findings if g["severity"] == sev]
        if not items:
            continue
        L += [f"## {title}", "", note, ""]
        for g in items[:40]:
            more = f" (+{len(g['urls']) - 1} more page(s))" if len(g["urls"]) > 1 else ""
            L += [f"### {g['id']} · {g['label']} · {g['category']}", "",
                  f"- **Page:** {g['urls'][0]}{more}",
                  f"- **Text:** \"{quote(g['text'])}\""]
            if g.get("decoded") and g["technique"] in ("unicode-tags", "zero-width"):
                L.append(f"- **Decoded from invisible characters** ({g.get('codepoints', '')}), placed after the "
                         f"visible text \"{g.get('after_visible_text', '')[-50:]}\"")
            if g.get("all_techniques") and len(g["all_techniques"]) > 1:
                L.append("- **Hiding methods:** " + ", ".join(TECH_LABEL.get(t, t) for t in g["all_techniques"]))
            if g.get("css_selectors"):
                L.append("- **Hidden by a <style> rule:** `" + ", ".join(g["css_selectors"][:3]) + "`")
            if g.get("links"):
                L.append("- **Links inside:** " + ", ".join(g["links"][:5]))
            if g.get("attribute"):
                L.append(f"- **Attribute:** `{g['attribute']}`")
            if g.get("meta_name"):
                L.append(f"- **Meta name:** `{g['meta_name']}`")
            L += [f"- **Why flagged:** {'; '.join(g['reasons'])}", f"- **Verify:** {g['verify']}", ""]
        if len(items) > 40:
            L += [f"_{len(items) - 40} more in findings.csv._", ""]
    lows = [g for g in findings if g["severity"] == "low"]
    if lows:
        L += ["## Low: hidden text that looks like normal UI", "",
              "Tabs, accordions, menus, screen-reader labels and responsive duplicates. Usually fine. "
              "See `references/false-positives.md` in the skill. Counts by method:", ""]
        for tech, n in Counter(g["label"] for g in lows).most_common():
            L.append(f"- {tech}: {n}")
        L += ["", "Examples:", ""]
        for g in lows[:5]:
            L.append(f"- {g['urls'][0]}: \"{quote(g['text'], 120)}\" ({g['label']})")
        L.append("")
    L += ["## Claims extracted", ""]
    if claims:
        L += ["Concrete claims taken from high and medium findings, saved to `claims.txt` (edit it before the "
              "echo check):", ""]
        L += [f"- \"{c['claim']}\" ({c['severity']}, {c['url']})" for c in claims[:10]]
    else:
        L.append("None. No high or medium finding contained a concrete claim.")
    L += ["", "## What this scan can't see", "",
          "- Rules in external CSS files and text hidden or inserted by JavaScript (only inline styles and "
          "<style> blocks are read).",
          "- Cloaking by IP address, and user agents other than the one sampled.",
          "- Text inside images, PDFs and pages beyond the page cap.",
          "- Off-site content: what other sites say about you."]
    if csr:
        L.append(f"- {len(csr)} page(s) look client-side rendered (almost no text in the raw HTML), e.g. {csr[0]}. "
                 "Re-run with rendered HTML via --from-dir to scan what the browser shows.")
    L += [f"- {n}" for n in extra_notes]
    L += ["", "## Next step", ""]
    if claims:
        top = claims[:2]
        L += ["Do AI engines repeat these claims? The echo check asks ChatGPT and Google's AI Overview the question "
              "each claim targets and compares the answers:", ""]
        L += [f"- \"{c['claim']}\"" for c in top]
        L += ["", m.offer_line(SKILL, len(top), 85 * len(top)), ""]
    else:
        L += ["Nothing here to echo-check. If you have seen a claim about your brand in an AI answer that you think "
              "was planted, the echo check can test whether ChatGPT and Google's AI Overview repeat it, with "
              f"`--claim \"...\"` (~85 credits per claim; new accounts get {m.FREE_CREDITS} free, no card): "
              f"{m.signup_url(SKILL, 'report')}", ""]
    L.append(m.footer(SKILL))
    path = os.path.join(out, "findings.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path, counts


def write_claims(out, claims):
    lines = ["# Claims extracted by scan.py from high/medium findings. One claim per line; lines starting",
             "# with # are ignored. Edit or delete lines before running echo_check.py.", ""]
    for c in claims:
        lines.append(f"# {c['severity']} | {c['technique']} | source: {c['url']}")
        lines.append(c["claim"])
    with open(os.path.join(out, "claims.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ─── crawling ─────────────────────────────────────────────────────────────────

def canonical(url):
    """Lowercase host, no fragment, no trailing slash (except the root), so /news and /news/ are one page."""
    p = urlsplit(url)
    path = (p.path or "/").rstrip("/") or "/"
    return urlunsplit((p.scheme, p.netloc.lower(), path, p.query, ""))


def in_scope(url, site):
    """Same site, and under the start path when --site has one (https://example.com/blog/ -> /blog/...)."""
    prefix = urlsplit(site if "//" in site else "https://" + site).path.rstrip("/")
    return m.same_site(url, site) and (not prefix or urlsplit(url).path.startswith(prefix))


def discover_urls(site, max_pages, timeout):
    urls = [canonical(u) for u in m.sitemap_urls(site, limit=max_pages * 3, timeout=timeout)]
    urls = [u for u in urls if in_scope(u, site) and not SKIP_EXT.search(u)]
    start = canonical(site if "//" in site else "https://" + site)
    return list(OrderedDict.fromkeys([start] + urls))


def same_site_links(base_url, html, site):
    out = []
    for href in re.findall(r"""<a\b[^>]*\bhref\s*=\s*["']([^"'#]+)""", html or "", re.I):
        u = canonical(urljoin(base_url, htmllib.unescape(href)))
        if u.startswith("http") and in_scope(u, site) and not SKIP_EXT.search(u):
            out.append(u)
    return list(OrderedDict.fromkeys(out))


def crawl(args, out):
    site = args.site
    root = "{0.scheme}://{0.netloc}".format(urlsplit(site if "//" in site else "https://" + site))
    notes, pages_dir = [], os.path.join(out, "pages")
    os.makedirs(pages_dir, exist_ok=True)
    rp = urllib.robotparser.RobotFileParser()
    robots = m.fetch(root + "/robots.txt", timeout=args.timeout)
    text_files = {}
    if robots["status"] == 200 and robots["text"].strip() and "<html" not in robots["text"][:500].lower():
        rp.parse(robots["text"].splitlines())
        text_files["robots-txt"] = (root + "/robots.txt", robots["text"])
    else:
        rp.parse([])
    for name in ("llms.txt", "llms-full.txt"):
        r = m.fetch(f"{root}/{name}", timeout=args.timeout)
        if r["status"] == 200 and r["text"].strip() and "<html" not in r["text"][:500].lower():
            text_files[f"llms-txt:{name}"] = (f"{root}/{name}", r["text"])

    if args.url:
        queue = [canonical(u) for u in args.url]
    else:
        queue = discover_urls(site, args.max_pages, args.timeout)
        if len(queue) <= 1:
            notes.append("No sitemap URLs found for this site or path; pages were discovered by following links "
                         "from the start page.")
    seen, records, mapping = set(), [], {}
    while queue and len(records) < args.max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        if not args.ignore_robots and not rp.can_fetch("*", url):
            notes.append(f"Skipped (robots.txt): {url}")
            continue
        r = m.fetch(url, timeout=args.timeout)
        ctype = (r["headers"].get("Content-Type") or r["headers"].get("content-type") or "").lower()
        if r["status"] != 200 or (ctype and "html" not in ctype):
            records.append({"url": url, "status": r["status"], "error": r["error"] or f"not HTML ({ctype})"})
            continue
        fname = f"{len(records):04d}-{m.slugify(urlsplit(url).path or 'home', 50)}.html"
        with open(os.path.join(pages_dir, fname), "w", encoding="utf-8") as f:
            f.write(r["text"])
        mapping[fname] = url
        records.append({"url": url, "status": 200, "html": r["text"], "file": fname})
        if not args.url and len(queue) < args.max_pages:
            queue += [u for u in same_site_links(url, r["text"], site) if u not in seen and u not in queue]
        time.sleep(args.delay)
    m.save_json(os.path.join(pages_dir, "_urls.json"), mapping)
    for key, (u, t) in text_files.items():
        with open(os.path.join(pages_dir, key.split(":")[-1] if ":" in key else "robots.txt"), "w",
                  encoding="utf-8") as f:
            f.write(t)
    return records, text_files, notes


def load_dir(d, site):
    mapping = {}
    p = os.path.join(d, "_urls.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            mapping = json.load(f)
    records = []
    for name in sorted(os.listdir(d)):
        if not name.lower().endswith((".html", ".htm")):
            continue
        with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
            html = f.read()
        url = mapping.get(name) or (urljoin(site.rstrip("/") + "/", name) if site else name)
        records.append({"url": url, "status": 200, "html": html, "file": name})
    text_files = {}
    root = "{0.scheme}://{0.netloc}".format(urlsplit(site)) if site and "//" in site else (site or "")
    for name, key in (("robots.txt", "robots-txt"), ("llms.txt", "llms-txt:llms.txt"),
                      ("llms-full.txt", "llms-txt:llms-full.txt")):
        fp = os.path.join(d, name)
        if os.path.exists(fp):
            with open(fp, encoding="utf-8", errors="replace") as f:
                text_files[key] = ((root + "/" + name) if root else name, f.read())
    return records, text_files


# ─── main ─────────────────────────────────────────────────────────────────────

def run(args):
    if not (args.site or args.url or args.from_dir):
        sys.exit("Pass --site URL, --url URL or --from-dir DIR.")
    site = args.site or (args.url[0] if args.url else "")
    out = args.out or os.path.join("runs", SKILL, m.slugify(m.host(site) or os.path.basename(
        os.path.abspath(args.from_dir or "scan"))))
    os.makedirs(out, exist_ok=True)
    notes = []
    if args.from_dir:
        records, text_files = load_dir(args.from_dir, site)
        mode = "from saved HTML"
        notes.append("Saved-HTML mode: the AI crawler user-agent comparison was not run.")
    else:
        if not args.site:
            args.site = site
        records, text_files, crawl_notes = crawl(args, out)
        notes += crawl_notes[:10]
        mode = "crawled"
    raw, pages = [], []
    for rec in records:
        if rec.get("status") != 200:
            pages.append({"url": rec["url"], "status": rec.get("status"), "error": rec.get("error")})
            continue
        f, stats, _ = analyze_html(rec["url"], rec["html"])
        raw += f
        pages.append(stats)
    for key, (u, t) in text_files.items():
        raw += analyze_text_file(u, t, key.split(":")[0])

    if not args.from_dir and args.ai_bot_sample > 0:
        ua = AI_BOT_UA.get(args.ai_bot_ua, AI_BOT_UA["gptbot"])
        sample = [r for r in records if r.get("status") == 200][:args.ai_bot_sample]
        blocked = 0
        for rec in sample:
            r = m.fetch(rec["url"], timeout=args.timeout, ua=ua)
            if r["status"] != 200:
                blocked += 1
                continue
            raw += ai_crawler_diff(rec["url"], rec["html"], r["text"], args.ai_bot_ua)
            time.sleep(args.delay)
        if sample:
            notes.append(f"Fetched {len(sample)} page(s) again as {args.ai_bot_ua} to compare what AI crawlers get"
                         + (f"; {blocked} returned an error for that user agent (often a firewall rule, which is "
                            "a crawl-access issue, not poisoning)." if blocked else "."))

    findings = group_findings(raw)
    if len([g for g in findings if g["severity"] == "low"]) > 500:
        keep = [g for g in findings if g["severity"] != "low"] + [g for g in findings if g["severity"] == "low"][:500]
        findings = keep
        notes.append("More than 500 low findings; only the first 500 were kept.")
    claims = extract_claims(findings)
    m.save_json(os.path.join(out, "findings.json"), {
        "site": site, "mode": mode, "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "pages_scanned": len([p for p in pages if p.get("visible_words") is not None]),
        "counts": dict(Counter(g["severity"] for g in findings)), "findings": findings, "claims": claims,
        "pages": pages, "text_files": [u for u, _ in text_files.values()], "notes": notes})
    write_csv(os.path.join(out, "findings.csv"), findings)
    write_claims(out, claims)
    path, counts = write_report(out, site, mode, pages, findings, claims, notes)
    print(f"[{SKILL}] high {counts['high']}, medium {counts['medium']}, low {counts['low']}; "
          f"{len(claims)} claim(s) -> claims.txt", file=sys.stderr)
    print(path)
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site", help="Site to crawl (sitemap first, then links), e.g. https://example.com")
    ap.add_argument("--url", action="append", help="Scan only these pages (repeatable)")
    ap.add_argument("--from-dir", help="Folder of saved .html files plus _urls.json (file name -> URL). "
                                       "robots.txt / llms.txt in the folder are scanned too.")
    ap.add_argument("--max-pages", type=int, default=200, help="Page cap (default 200)")
    ap.add_argument("--delay", type=float, default=0.3, help="Seconds between requests (default 0.3)")
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("--ai-bot-sample", type=int, default=10,
                    help="Pages fetched again with an AI crawler user agent to spot cloaking (default 10; 0 = off)")
    ap.add_argument("--ai-bot-ua", default="gptbot", choices=sorted(AI_BOT_UA), help="Which AI crawler to imitate")
    ap.add_argument("--ignore-robots", action="store_true", help="Fetch pages robots.txt disallows (your own site)")
    ap.add_argument("--out", help=f"Output folder (default runs/{SKILL}/<site>)")
    run(ap.parse_args(argv))


if __name__ == "__main__":
    main()
