#!/usr/bin/env python3
"""Regenerate .claude-plugin/marketplace.json and manifest.json from each skill's SKILL.md frontmatter."""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "https://github.com/mentionsapi/ai-search-skills"
VERSION = "1.2.0"
# The order the README uses: problem skills, then the agency skills, then the API toolkit skills.
ORDER = ["citation-sniper", "citation-heist", "ai-default-stack", "ai-shopper-test", "open-lanes",
         "ai-leaderboard", "ai-poisoning-detector", "what-ai-says-about-me",
         "ai-visibility-report", "client-roster-check", "pitch-check",
         "mentions-full", "mentions-check", "mentions-discover"]
OWNER = {"name": "MentionsAPI", "url": "https://github.com/mentionsapi"}


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    out = {}
    for line in (m.group(1) if m else "").splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def short(desc):
    first = re.split(r"(?<=[.!?])\s", desc, maxsplit=1)[0]
    return first if len(first) <= 200 else first[:197].rstrip() + "..."


def main():
    skills = [ROOT / "skills" / n for n in ORDER if (ROOT / "skills" / n / "SKILL.md").exists()]
    extra = sorted(p for p in (ROOT / "skills").iterdir() if (p / "SKILL.md").exists() and p not in skills)
    skills += extra
    metas = [(p.name, frontmatter(p / "SKILL.md")) for p in skills]
    plugins = [{
        "name": name, "source": "./", "strict": False, "version": VERSION,
        "description": short(meta.get("description", "")),
        "author": OWNER, "homepage": f"{REPO}/tree/main/skills/{name}", "repository": REPO, "license": "MIT-0",
        "category": "marketing", "keywords": ["ai-search", "geo", "aeo", "seo", "mentionsapi"],
        "skills": [f"./skills/{name}"],
    } for name, meta in metas]
    plugins.append({
        "name": "ai-search-skills", "source": "./", "strict": False, "version": VERSION,
        "description": "Every skill in this repo in one install.", "author": OWNER, "homepage": REPO,
        "repository": REPO, "license": "MIT-0", "category": "marketing",
        "keywords": ["ai-search", "geo", "aeo", "seo", "mentionsapi"],
        "skills": [f"./skills/{n}" for n, _ in metas],
    })
    plugins.append({
        "name": "google-spam-checker",
        "source": {"source": "github", "repo": "mentionsapi/google-spam-checker"}, "strict": False,
        "description": "Audit a site for Google spam-update and core-update risk and get a prioritized fix report.",
        "author": OWNER, "homepage": "https://github.com/mentionsapi/google-spam-checker", "license": "MIT",
        "category": "marketing", "keywords": ["seo", "google", "spam-update", "core-update"],
        "skills": ["./skills/google-spam-checker"],
    })
    market = {"$schema": "https://json.schemastore.org/claude-code-marketplace.json", "name": "ai-search-skills",
              "description": "Agent skills that each fix one AI search problem, by MentionsAPI.", "owner": OWNER,
              "plugins": plugins}
    (ROOT / ".claude-plugin").mkdir(exist_ok=True)
    (ROOT / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market, indent=2) + "\n", encoding="utf-8")
    manifest = {"name": "ai-search-skills", "version": VERSION,
                "description": "Agent skills that each fix one AI search problem, with live AI answers from MentionsAPI.",
                "author": "MentionsAPI", "homepage": "https://mentionsapi.com", "repository": REPO, "license": "MIT-0",
                "skills": [{"name": n, "path": f"skills/{n}", "description": m.get("description", "")} for n, m in metas]}
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(metas)} skills -> .claude-plugin/marketplace.json, manifest.json")


if __name__ == "__main__":
    main()
