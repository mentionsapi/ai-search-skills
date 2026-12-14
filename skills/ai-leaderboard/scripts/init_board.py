#!/usr/bin/env python3
"""
init_board.py - set up an auto-updating "Best <category> according to AI" page (free, no API key).

Creates a self-contained folder you can push to GitHub as its own repo:

  board.json                          category, prompts, tracked brands
  scripts/                            collect.py, build_site.py and the MentionsAPI client
  .github/workflows/ai-leaderboard.yml  weekly run: collect + build + deploy to GitHub Pages
  .gitignore                          keeps the response cache out of git (so each run is fresh)
  SETUP.md                            how to publish it, what it costs, and the first steps
  site/index.html                     with --demo: a preview built from labelled demo data

Usage:
  python3 init_board.py --category "CRM for small business"
  python3 init_board.py --category "CRM for small business" --brand HubSpot --brand "Pipedrive=pipedrive.com" \
      --prompt "best CRM for a 5 person agency" --demo

Without --prompt, 5 prompts are generated from templates. Edit board.json to change them.
"""
import argparse
import datetime
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _mentionsapi as m  # noqa: E402
import build_site  # noqa: E402

SKILL = "ai-leaderboard"
HERE = os.path.dirname(os.path.abspath(__file__))
COPY_SCRIPTS = ("collect.py", "build_site.py", "_mentionsapi.py")
PER_PROMPT = m.COST["chatgpt_live"] + m.COST["ai_overview"]
DEFAULT_CRON = "17 6 * * 1"  # Mondays 06:17 UTC; an odd minute avoids the top-of-hour queue

WORKFLOW = """# Rebuilds the AI leaderboard every week and publishes site/ to GitHub Pages.
# Needs: repository secret MENTIONSAPI_KEY, and Settings > Pages > Source: GitHub Actions.
# Each run costs about {cost} MentionsAPI credits.
name: AI leaderboard

on:
  schedule:
    - cron: "{cron}"
  workflow_dispatch:

permissions:
  contents: write
  pages: write
  id-token: write

concurrency:
  group: ai-leaderboard
  cancel-in-progress: false

jobs:
  update:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{{{ steps.deployment.outputs.page_url }}}}
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Ask the prompts and rebuild the page
        env:
          MENTIONSAPI_KEY: ${{{{ secrets.MENTIONSAPI_KEY }}}}
        run: python3 scripts/collect.py --board board.json --out . --no-cache

      - name: Commit the new data
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add leaderboard.json history.json leaderboard.csv report.md site
          git diff --cached --quiet || git commit -m "Update AI leaderboard $(date -u +%F)"
          git push

      - uses: actions/configure-pages@v5

      - uses: actions/upload-pages-artifact@v3
        with:
          path: site

      - id: deployment
        uses: actions/deploy-pages@v4
"""

GITIGNORE = """.mentionsapi-cache/
mentionsapi_raw.json
__pycache__/
.DS_Store
"""


# ─── board ────────────────────────────────────────────────────────────────────

def parse_brand(text):
    """'HubSpot' or 'HubSpot=hubspot.com' -> {"name", "domain"}."""
    name, _, domain = text.partition("=")
    out = {"name": name.strip()}
    if domain.strip():
        out["domain"] = m.host(domain.strip())
    return out


def make_board(category, prompts=(), brands=(), region="us", title=None, today=None):
    today = today or datetime.date.today()
    prompts = [p.strip() for p in prompts if p.strip()] or build_site.default_prompts(category)
    return {"category": category.strip(),
            "title": title or f"Best {category.strip()} according to AI",
            "prompts": list(dict.fromkeys(prompts)),
            "brands": [parse_brand(b) for b in brands if b.strip()],
            "region": region, "schedule": "weekly", "created": today.isoformat()}


def setup_md(board, cron):
    n = len(board["prompts"])
    cost = n * PER_PROMPT
    prompts = "\n".join(f"- {p}" for p in board["prompts"])
    return f"""# {board['title']}

An auto-updating page showing which brands ChatGPT and Google's AI Overview name for
**{board['category']}**. Built with the open-source `ai-leaderboard` agent skill; data from MentionsAPI.

## Publish it on GitHub Pages

1. Create an empty GitHub repository and push this folder to it:
   ```bash
   git init && git add . && git commit -m "AI leaderboard"
   git branch -M main
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```
2. Add your MentionsAPI key as a repository secret: **Settings > Secrets and variables > Actions >
   New repository secret**, name `MENTIONSAPI_KEY`. Paste it into GitHub's form only, never into a chat.
3. Turn on Pages: **Settings > Pages > Build and deployment > Source: GitHub Actions**.
4. Run it once: **Actions > AI leaderboard > Run workflow**. The page appears at
   `https://<you>.github.io/<repo>/` (the run's summary shows the exact URL).

After that it runs on its own on this schedule (UTC): `{cron}`. Change the `cron:` line in
`.github/workflows/ai-leaderboard.yml` to run less often, for example `17 6 1 * *` for monthly.

## What it costs

Each run asks {n} prompts on ChatGPT (35 credits) and Google AI Overview (15 credits): about **{cost} credits**.
New MentionsAPI accounts get 300 free credits (no card), which covers the first run. A weekly schedule uses
about {cost * 52 // 12} credits a month, so it needs a paid balance after the first run. Failed answers are
refunded. If a run captures no answers at all, the old page stays up and the workflow fails visibly.

## Prompts

{prompts}

Edit `board.json` to change the prompts (keep them to 5 to stay at ~{cost} credits) or the tracked brands.
Tracked brands help match Google's sources: add `"domain"` when a brand's site name differs from its name.

## Run it locally

```bash
python3 scripts/build_site.py --demo --dir .        # preview with demo data, free
export MENTIONSAPI_KEY=lvk_live_...                  # https://mentionsapi.com/signup
python3 scripts/collect.py --board board.json --dry-run   # shows the cost, spends nothing
python3 scripts/collect.py --board board.json        # real run: leaderboard.json, history.json, site/
```

## Next step

{m.offer_line(SKILL, n, cost)}
""" + m.footer(SKILL)


def write_project(board, out, cron=DEFAULT_CRON, force=False):
    """Write everything into out. Returns the list of files written."""
    os.makedirs(out, exist_ok=True)
    written = []
    board_path = os.path.join(out, "board.json")
    if os.path.exists(board_path) and not force:
        raise FileExistsError(f"{board_path} already exists. Use --force to overwrite it.")
    m.save_json(board_path, board)
    written.append(board_path)
    sdir = os.path.join(out, "scripts")
    os.makedirs(sdir, exist_ok=True)
    for name in COPY_SCRIPTS:
        shutil.copyfile(os.path.join(HERE, name), os.path.join(sdir, name))
        written.append(os.path.join(sdir, name))
    wf = os.path.join(out, ".github", "workflows", "ai-leaderboard.yml")
    os.makedirs(os.path.dirname(wf), exist_ok=True)
    with open(wf, "w", encoding="utf-8") as f:
        f.write(WORKFLOW.format(cron=cron, cost=len(board["prompts"]) * PER_PROMPT))
    written.append(wf)
    for name, text in ((".gitignore", GITIGNORE), ("SETUP.md", setup_md(board, cron))):
        path = os.path.join(out, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        written.append(path)
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--category", required=True, help='What the board ranks, e.g. "CRM for small business"')
    ap.add_argument("--prompt", action="append", default=[], help="A prompt to ask (repeatable). Default: 5 from templates")
    ap.add_argument("--brand", action="append", default=[],
                    help='A brand to track, "Name" or "Name=domain.com" (repeatable). Helps match Google\'s sources')
    ap.add_argument("--title", help='Page title (default "Best <category> according to AI")')
    ap.add_argument("--region", default="us", help="Country for the live answers (default us)")
    ap.add_argument("--cron", default=DEFAULT_CRON, help=f'Schedule for the workflow, UTC (default "{DEFAULT_CRON}", weekly)')
    ap.add_argument("--demo", action="store_true", help="Also render site/index.html from labelled demo data")
    ap.add_argument("--force", action="store_true", help="Overwrite an existing board.json")
    ap.add_argument("--out", help="Project folder (default runs/ai-leaderboard/<category>)")
    args = ap.parse_args(argv)
    out = args.out or os.path.join("runs", SKILL, m.slugify(args.category))
    board = make_board(args.category, args.prompt, args.brand, args.region, args.title)
    try:
        write_project(board, out, args.cron, args.force)
    except FileExistsError as e:
        sys.exit(str(e))
    n = len(board["prompts"])
    if n > 5:
        print(f"Note: {n} prompts cost ~{n * PER_PROMPT} credits a run, over the 300 free credits.", file=sys.stderr)
    if args.demo:
        lb, history = build_site.demo_data(board["category"], prompts=board["prompts"])
        lb["title"] = board["title"]
        print("Demo page: " + build_site.write_site(lb, history, os.path.join(out, "site")), file=sys.stderr)
    print(f"Board for '{board['category']}' with {n} prompts in {out}.", file=sys.stderr)
    print(os.path.join(out, "SETUP.md"))


if __name__ == "__main__":
    main()
