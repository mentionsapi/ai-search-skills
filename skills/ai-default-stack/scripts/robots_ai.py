"""robots.txt rules for AI crawlers and AI agents. Python 3.8+ standard library only.

Implements the parts of RFC 9309 that matter here: user-agent groups (several groups for the same
agent are merged), the most specific matching group wins over `*`, the longest matching rule wins,
Allow wins a tie, and `*` / `$` wildcards in paths.
"""

import re

# (token, owner, role). role "answer": fetches pages when someone asks a question or for an AI
# search index. role "training": collects data for model training. Blocking "training" bots is a
# policy choice; blocking "answer" bots keeps pages out of live AI answers.
AI_AGENTS = [
    ("OAI-SearchBot", "OpenAI", "answer"),
    ("ChatGPT-User", "OpenAI", "answer"),
    ("GPTBot", "OpenAI", "training"),
    ("Claude-SearchBot", "Anthropic", "answer"),
    ("Claude-User", "Anthropic", "answer"),
    ("ClaudeBot", "Anthropic", "training"),
    ("PerplexityBot", "Perplexity", "answer"),
    ("Perplexity-User", "Perplexity", "answer"),
    ("Googlebot", "Google", "answer"),
    ("Google-Extended", "Google", "training"),
    ("Bingbot", "Microsoft", "answer"),
    ("Applebot-Extended", "Apple", "training"),
    ("CCBot", "Common Crawl", "training"),
    ("meta-externalagent", "Meta", "training"),
]


def parse(text):
    """Return a list of (agents, rules). agents: lowercase tokens. rules: [(allow, path)]."""
    groups, agents, rules = [], [], []
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip().lower(), val.strip()
        if key == "user-agent":
            if rules:  # a user-agent line after rules starts a new group
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(val.lower())
        elif key in ("allow", "disallow") and agents:
            if key == "disallow" and not val:
                continue  # "Disallow:" with no path allows everything
            rules.append((key == "allow", val))
    if agents:
        groups.append((agents, rules))
    return groups


def _rules_for(groups, token):
    token = token.lower()
    specific = [r for agents, rules in groups if token in agents for r in rules]
    matched = any(token in agents for agents, _ in groups)
    if matched:
        return specific, "specific"
    star = [r for agents, rules in groups if "*" in agents for r in rules]
    has_star = any("*" in agents for agents, _ in groups)
    return star, ("*" if has_star else "none")


def _pattern(path):
    anchored = path.endswith("$")
    body = re.escape(path[:-1] if anchored else path).replace(r"\*", ".*")
    return re.compile("^" + body + ("$" if anchored else ""))


def allowed(groups, token, path="/"):
    """(allowed: bool, group: 'specific'|'*'|'none', rule: str or None)."""
    rules, which = _rules_for(groups, token)
    best = None  # (length, allow, raw)
    for allow, rule_path in rules:
        if not rule_path.startswith("/") and not rule_path.startswith("*"):
            rule_path = "/" + rule_path
        if _pattern(rule_path).match(path):
            length = len(rule_path)
            if best is None or length > best[0] or (length == best[0] and allow and not best[1]):
                best = (length, allow, ("Allow: " if allow else "Disallow: ") + rule_path)
    if best is None:
        return True, which, None
    return best[1], which, best[2]


def audit(robots_status, robots_text, paths=("/",)):
    """Check every AI agent against robots.txt for the given paths.

    robots_status: HTTP status of /robots.txt (None = not fetched). Per RFC 9309, a 4xx means
    "no rules" (everything allowed) and a 5xx or unreachable file means "assume disallowed".
    Returns a list of dicts: token, owner, role, status (allowed|blocked|partial|unknown), detail.
    """
    rows = []
    if robots_status is None:
        return [dict(token=t, owner=o, role=r, status="unknown", detail="robots.txt not checked")
                for t, o, r in AI_AGENTS]
    if robots_status == 0 or robots_status >= 500:
        return [dict(token=t, owner=o, role=r, status="blocked",
                     detail=f"robots.txt unreachable (status {robots_status}); crawlers treat that as disallow")
                for t, o, r in AI_AGENTS]
    groups = parse(robots_text) if robots_status == 200 else []
    for token, owner, role in AI_AGENTS:
        results = [(p,) + allowed(groups, token, p) for p in paths]
        blocked = [r for r in results if not r[1]]
        if not blocked:
            rules_hit = list(dict.fromkeys(r[3] for r in results if r[3]))
            status, detail = "allowed", ", ".join(rules_hit) or "no rule blocks it"
        else:
            status = "blocked" if len(blocked) == len(results) else "partial"
            detail = ", ".join(dict.fromkeys(f"{r[3]} ({r[2]} group)" for r in blocked))
            if status == "partial":
                detail += " on " + ", ".join(r[0] for r in blocked)
        rows.append(dict(token=token, owner=owner, role=role, status=status, detail=detail))
    return rows
