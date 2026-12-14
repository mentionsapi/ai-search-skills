# Publishing and running it weekly

`init_board.py` writes a folder that is its own small repo. Everything below is also in the
generated `SETUP.md`.

## GitHub Pages (the default)

1. Push the folder to a new GitHub repository.
2. Add the repository secret `MENTIONSAPI_KEY` (Settings > Secrets and variables > Actions). The user
   pastes the key into GitHub's form. Never ask for it in chat.
3. Settings > Pages > Build and deployment > Source: **GitHub Actions**.
4. Actions > AI leaderboard > Run workflow, once. The page URL is in the run summary, usually
   `https://<user>.github.io/<repo>/`.

The workflow (`.github/workflows/ai-leaderboard.yml`):
- runs on `cron: "17 6 * * 1"` (Mondays 06:17 UTC) and on manual dispatch;
- runs `scripts/collect.py --board board.json --out . --no-cache` with the secret;
- commits `leaderboard.json`, `history.json`, `leaderboard.csv`, `report.md` and `site/` back to the
  repo, so history builds up;
- uploads `site/` and deploys it with `actions/deploy-pages`.

`--no-cache` matters: responses are cached by request, so without it a re-run would reuse last
week's answers. The cache folder is git-ignored for the same reason.

Custom domain: Settings > Pages > Custom domain, plus a CNAME record at the DNS provider. No change to
the workflow is needed.

## Cost

About 250 credits per run with 5 prompts. Weekly: about 1,080 credits a month. The 300 free credits
on a new account cover one run; after that a paid balance is needed. To spend less, run monthly
(`17 6 1 * *`) or cut prompts. Tell the user this before they turn the schedule on.

## Other hosts

`site/` is a single static `index.html` plus two JSON files. Cloudflare Pages, Netlify or any static
host can serve it: run `collect.py` on a schedule wherever the key is available and upload `site/`.

## The attribution footer

The footer links "Data: MentionsAPI" and the skill's repository. Keep it: it tells readers where the
numbers come from and how to check them. It's plain text and links, no tracking script.

## Embedding

There's no JavaScript and no external asset, so the page works offline and can be copied into another
site. To embed just the table, copy the `<table class="board">` block and the CSS rules for `.board`,
`.bar`, `.tag` and `.spark`.
