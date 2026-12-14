"""Find the developer stack in text: install commands, imports, frameworks, package -> product.

Used by docs_audit.py (on documentation pages) and default_stack.py (on AI answers).
Python 3.9+ standard library only.
"""

import os
import re
from collections import Counter

# ─── install commands ─────────────────────────────────────────────────────────

_MANAGERS = [
    (r"npm\s+(?:install|i|add)", "npm"),
    (r"pnpm\s+(?:add|install|i)", "npm"),
    (r"yarn\s+add", "npm"),
    (r"bun\s+(?:add|install|i)", "npm"),
    (r"npx\s+expo\s+install", "npm"),
    (r"(?:python3?\s+-m\s+)?pip3?\s+install", "pypi"),
    (r"uv\s+(?:add|pip\s+install)", "pypi"),
    (r"poetry\s+add", "pypi"),
    (r"pipenv\s+install", "pypi"),
    (r"go\s+get", "go"),
    (r"cargo\s+add", "cargo"),
    (r"gem\s+install", "gem"),
    (r"bundle\s+add", "gem"),
    (r"composer\s+require", "composer"),
    (r"dotnet\s+add\s+package", "nuget"),
]
INSTALL_RE = re.compile(
    r"(?im)(?:^|[\s`$>(\"'])(" + "|".join(p for p, _ in _MANAGERS) + r")\b([^\n`;&|<>#]*)")
_TOKEN_OK = re.compile(r"^(?:@[\w.-]+/)?[\w.-]+(?:/[\w.-]+)*(?:\[[\w,.-]+\])?(?:[@=<>~^!].*)?$")


def _ecosystem(manager):
    for pattern, eco in _MANAGERS:
        if re.fullmatch(pattern, manager.strip(), re.I):
            return eco
    return "other"


def clean_package(token, eco):
    """Strip quotes, versions and extras: 'resend@^4' -> 'resend', 'fastapi[all]==0.1' -> 'fastapi'."""
    t = token.strip().strip("'\"")
    if eco == "npm":
        if t.startswith("@"):
            scope, _, rest = t.partition("/")
            t = scope + "/" + rest.split("@", 1)[0]
        else:
            t = t.split("@", 1)[0]
    elif eco == "go":
        t = t.split("@", 1)[0]
        t = re.sub(r"/v\d+$", "", t)
    else:
        t = re.split(r"[\[=<>~!@^]", t, 1)[0]
    return t.lower()


def install_commands(text):
    """[(ecosystem, [packages], raw_command)] in the order they appear."""
    out = []
    for mt in INSTALL_RE.finditer(text or ""):
        manager, rest = mt.group(1), mt.group(2)
        eco = _ecosystem(manager)
        pkgs = []
        for tok in rest.split():
            if tok.startswith("-"):
                continue
            if tok.startswith("\\"):
                break
            if not _TOKEN_OK.match(tok.strip("'\"")):
                break
            p = clean_package(tok, eco)
            if p and p not in ("install", "add", "i") and p not in pkgs:
                pkgs.append(p)
        if pkgs:
            out.append((eco, pkgs, (manager + " " + " ".join(rest.split())).strip()))
    return out


# ─── imports ──────────────────────────────────────────────────────────────────

_JS_IMPORT = re.compile(r"""(?m)^\s*import\s+(?:type\s+)?(?:[\w*{}\s,$]+\s+from\s+)?['"]([^'"]+)['"]""")
_JS_REQUIRE = re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""")
_PY_IMPORT = re.compile(r"(?m)^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import\b|import\s+([A-Za-z_][\w.]*)[ \t]*(?:$|,|as\b|#))")
_GO_IMPORT = re.compile(r'"((?:github\.com|gitlab\.com|go\.[\w-]+)/[^"\s]+)"')
NODE_BUILTINS = {"fs", "path", "os", "http", "https", "crypto", "url", "util", "stream", "events",
                 "child_process", "buffer", "zlib", "net", "querystring", "assert", "process"}
PY_STDLIB = {"os", "sys", "json", "re", "typing", "datetime", "asyncio", "time", "logging", "pathlib",
             "smtplib", "email", "ssl", "base64", "hashlib", "hmac", "uuid", "random", "dataclasses",
             "functools", "itertools", "collections", "subprocess", "urllib", "http", "contextlib",
             "secrets", "enum", "abc", "math", "io", "string", "textwrap", "traceback", "decimal"}


def imports(text):
    """Third-party packages imported in code: [(ecosystem, package)] in order, de-duplicated."""
    found = []
    for mt in _JS_IMPORT.finditer(text or ""):
        found.append((mt.start(), "npm", mt.group(1)))
    for mt in _JS_REQUIRE.finditer(text or ""):
        found.append((mt.start(), "npm", mt.group(1)))
    for mt in _PY_IMPORT.finditer(text or ""):
        found.append((mt.start(), "pypi", mt.group(1) or mt.group(2)))
    for mt in _GO_IMPORT.finditer(text or ""):
        found.append((mt.start(), "go", mt.group(1)))
    out, seen = [], set()
    for _, eco, spec in sorted(found):
        pkg = _import_root(eco, spec)
        if pkg and pkg not in seen:
            seen.add(pkg)
            out.append((eco, pkg))
    return out


def _import_root(eco, spec):
    if eco == "npm":
        if spec.startswith((".", "/", "~", "node:")) or spec.startswith("@/"):
            return None
        parts = spec.split("/")
        root = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
        return None if root in NODE_BUILTINS else root.lower()
    if eco == "pypi":
        root = spec.split(".")[0]
        return None if root in PY_STDLIB else root.lower()
    if eco == "go":
        return re.sub(r"/v\d+$", "", "/".join(spec.split("/")[:3])).lower()
    return None


# ─── frameworks ───────────────────────────────────────────────────────────────

# key, label, group (one task per group), regex
FRAMEWORKS = [
    ("nextjs", "Next.js", "nextjs", r"next\.?js"),
    ("react", "React", "react", r"\breact\b(?![\s-]*(?:native|email))"),
    ("remix", "Remix", "remix", r"\bremix\b"),
    ("sveltekit", "SvelteKit", "sveltekit", r"svelte\s?kit"),
    ("nuxt", "Nuxt", "nuxt", r"\bnuxt\b"),
    ("vue", "Vue", "vue", r"\bvue(?:\.js)?\b"),
    ("astro", "Astro", "astro", r"\bastro\b"),
    ("angular", "Angular", "angular", r"\bangular\b"),
    ("node", "Node.js", "node", r"node\.?js"),
    # "Express" alone is too common (Stripe Express, express checkout); need .js, a server word or a /express path
    ("express", "Express", "node", r"\bexpress\.?js\b|\bexpress\s+(?:api|app|server|backend|middleware)s?\b|"
                                   r"/express(?=/|$|\s)"),
    ("bun", "Bun", "node", r"\bbun\b"),
    ("python", "Python", "python", r"\bpython\b"),
    ("fastapi", "FastAPI", "python", r"\bfastapi\b"),
    ("django", "Django", "python", r"\bdjango\b"),
    ("flask", "Flask", "python", r"\bflask\b"),
    ("go", "Go", "go", r"\bgolang\b|\bgo\s+sdk\b|\bgo\s+get\b|[/-]go(?=/|$|\s|\.md)|\bgo\b(?=\s*(?:\)|,|$))"),
    ("ruby", "Ruby", "ruby", r"\bruby\b"),
    ("rails", "Rails", "ruby", r"\brails\b"),
    ("php", "PHP", "php", r"\bphp\b"),
    ("laravel", "Laravel", "php", r"\blaravel\b"),
    ("java", "Java", "java", r"\bjava\b(?!script)"),
    ("dotnet", ".NET", "dotnet", r"\.net\b|\bc#"),
    ("rust", "Rust", "rust", r"\brust\b"),
    ("elixir", "Elixir", "elixir", r"\belixir\b"),
    ("workers", "Cloudflare Workers", "workers", r"cloudflare\s+workers"),
    ("react_native", "React Native", "react_native", r"react[\s-]native|\bexpo\b"),
]
FW_LABEL = {k: label for k, label, _, _ in FRAMEWORKS}
# Stack groups in the order developers most often prompt about them.
GROUP_PRIORITY = ["nextjs", "python", "node", "react", "go", "ruby", "php", "java", "dotnet", "rust",
                  "sveltekit", "nuxt", "vue", "remix", "astro", "angular", "workers", "react_native", "elixir"]
FW_GROUP = {k: g for k, _, g, _ in FRAMEWORKS}


def ordered_groups(groups):
    """Framework groups sorted by GROUP_PRIORITY (unknown groups last)."""
    rank = {g: i for i, g in enumerate(GROUP_PRIORITY)}
    return sorted(set(groups), key=lambda g: (rank.get(g, 99), g))


def detect_frameworks(text):
    """Counter of framework key -> number of matches."""
    c = Counter()
    for key, _, _, rx in FRAMEWORKS:
        n = len(re.findall(rx, text or "", re.I | re.M))
        if n:
            c[key] = n
    return c


# ─── package -> product ───────────────────────────────────────────────────────

def load_package_map(path=None):
    """Read references/packages.md: returns ({package: product}, {glue packages})."""
    if path is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "references", "packages.md")
    pkg_map, glue = {}, set()
    if not os.path.exists(path):
        return pkg_map, glue
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0] and cells[0] not in ("package", "---") and not set(cells[0]) <= {"-"}:
            pkg_map[cells[0].lower()] = cells[2]
    glue_part = text.split("## Glue packages", 1)
    if len(glue_part) == 2:
        body = glue_part[1].split("\n\n", 2)[-1]
        glue = {g.strip().lower() for g in re.split(r"[,\n]", body) if g.strip() and ":" not in g}
    return pkg_map, glue


def _compact(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def product_for(pkg, pkg_map, glue, names=()):
    """(product or None, how) for one package name. how: map | name | glue | unknown."""
    p = (pkg or "").lower()
    if p in glue:
        return None, "glue"
    if p in pkg_map:
        return pkg_map[p], "map"
    comp = _compact(p)
    for name in sorted(names, key=lambda n: -len(_compact(n))):
        n = _compact(name)
        if len(n) >= 3 and n in comp:
            return name, "name"
    return None, "unknown"
