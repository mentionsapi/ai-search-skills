"""Offline tests for ai-leaderboard. Run from the repo root:
python3 -m unittest discover -s skills/ai-leaderboard/tests -t skills/ai-leaderboard
"""
import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

import _mentionsapi as m  # noqa: E402
import build_site  # noqa: E402
import collect  # noqa: E402
import init_board  # noqa: E402

TODAY = datetime.date(2026, 12, 14)
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    return env


def run(script, *args, scripts=SCRIPTS):
    return subprocess.run([sys.executable, os.path.join(scripts, script)] + list(args),
                          capture_output=True, text=True, env=clean_env(), timeout=60)


class Checker(HTMLParser):
    """Tag-balance check: every non-void element closes in order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.hrefs, self.doctype, self.tags = [], [], [], False, set()

    def handle_decl(self, decl):
        self.doctype = decl.lower() == "doctype html"

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        if tag == "a":
            self.hrefs.append(dict(attrs).get("href"))
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):  # <polyline .../> inside SVG
        self.tags.add(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}>, open: {self.stack[-3:]}")
            return
        self.stack.pop()


def check_html(test, page):
    c = Checker()
    c.feed(page)
    c.close()
    test.assertTrue(c.doctype, "missing <!DOCTYPE html>")
    test.assertEqual(c.errors, [])
    test.assertEqual(c.stack, [], "unclosed elements")
    test.assertNotIn("script", c.tags, "the page should have no JavaScript")
    test.assertIn(m.site_url("ai-leaderboard", "leaderboard"), c.hrefs, "attribution link missing")
    test.assertIn('<html lang="en">', page)
    test.assertIn('name="viewport"', page)
    test.assertIn("prefers-color-scheme:dark", page)
    test.assertIn("Data: <a", page)
    return c


def fixture_results():
    gpt = fixture("chatgpt_live_email_api.json")
    return [({"query": "p1", "mode": "chatgpt_live"}, gpt),
            ({"query": "p1", "mode": "ai_overview"}, fixture("ai_overview_email_disagree.json")),
            ({"query": "p2", "mode": "chatgpt_live"}, gpt),
            ({"query": "p2", "mode": "ai_overview"}, fixture("ai_overview_failed.json")),
            ({"query": "p3", "mode": "chatgpt_live"}, {"_error": "HTTP 500"}),
            ({"query": "p3", "mode": "ai_overview"}, fixture("ai_overview_dog_leash.json"))]


BOARD = {"category": "transactional email API", "title": "Best transactional email API according to AI",
         "prompts": ["p1", "p2", "p3"], "region": "us", "schedule": "weekly",
         "brands": [{"name": "Postmark"}, {"name": "PetSafe", "domain": "petsafe.com"}, {"name": "Brevo"}]}


class NamesTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(collect.brand_key("HubSpot CRM"), "hubspot")
        self.assertEqual(collect.brand_key("Monday.com"), "monday")
        self.assertEqual(collect.domain_key("postmarkapp.com"), "postmark")

    def test_variants_merge_and_board_name_wins(self):
        n = collect.Names([{"name": "HubSpot"}])
        self.assertEqual(n.add("HubSpot CRM"), "HubSpot")
        self.assertEqual(n.add("Zoho CRM"), "Zoho CRM")
        self.assertEqual(n.add("Zoho Bigin"), "Zoho Bigin")  # different product, kept apart
        self.assertEqual(n.by_domain("https://www.zoho.com/crm/"), "Zoho CRM")
        self.assertEqual(n.by_domain("https://www.hubspot.com/pricing"), "HubSpot")
        self.assertIsNone(n.by_domain("https://www.reddit.com/r/crm"))


class LeaderboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lb = collect.build_leaderboard(fixture_results(), BOARD, today=TODAY)
        cls.by_name = {b["name"]: b for b in cls.lb["brands"]}

    def test_counts_exclude_failed_surfaces(self):
        self.assertEqual(self.lb["answers_captured"], 4)
        self.assertEqual(self.lb["answers_failed"], 2)
        p2 = self.lb["prompts"][1]["surfaces"]["ai_overview"]
        self.assertEqual(p2["status"], "failed")
        self.assertNotIn("brands", p2)

    def test_chatgpt_order_gives_position(self):
        self.assertEqual(self.by_name["Resend"]["avg_position"], 1.0)
        self.assertEqual(self.by_name["SendGrid"]["avg_position"], 5.0)
        self.assertEqual(self.by_name["Resend"]["answers"], 2)

    def test_google_sources_add_known_brands(self):
        p1 = self.lb["prompts"][0]["surfaces"]["ai_overview"]
        self.assertEqual(p1["brands"], ["Brevo", "SendGrid"])  # Brevo from the board, SendGrid from ChatGPT
        self.assertEqual(self.by_name["SendGrid"]["surfaces"], ["chatgpt", "ai_overview"])
        self.assertIsNone(self.by_name["Brevo"]["avg_position"])
        self.assertIn("PetSafe", self.by_name)  # product cards and petsafe.com in the dog AI Overview

    def test_ranking(self):
        self.assertEqual(self.lb["brands"][0]["name"], "SendGrid")  # 3 of 4 answers
        self.assertEqual(self.lb["brands"][0]["answer_share"], 0.75)
        ranks = [b["rank"] for b in self.lb["brands"]]
        self.assertEqual(ranks, list(range(1, len(ranks) + 1)))
        self.assertTrue(collect.summary(self.lb).startswith("SendGrid leads: named in 3 of 4 answers (75%)"))

    def test_no_ai_overview_is_not_an_answer(self):
        none = {"providers": {"ai_overview": {"surface_present": False, "citations": []}}}
        lb = collect.build_leaderboard([({"query": "p1", "mode": "chatgpt_live"}, fixture("chatgpt_live_email_api.json")),
                                        ({"query": "p1", "mode": "ai_overview"}, none)],
                                       dict(BOARD, prompts=["p1"]), today=TODAY)
        self.assertEqual((lb["answers_captured"], lb["no_ai_overview"], lb["answers_failed"]), (1, 1, 0))

    def test_history_one_entry_per_date(self):
        old = [{"date": "2026-12-07", "brands": {}}, {"date": "2026-12-14", "brands": {}},
               {"date": "2026-11-30", "brands": {}, "demo": True}]
        h = collect.append_history(old, collect.history_entry(self.lb))
        self.assertEqual([x["date"] for x in h], ["2026-12-07", "2026-12-14"])
        self.assertIn("SendGrid", h[-1]["brands"])


class RenderTest(unittest.TestCase):
    def test_demo_page(self):
        lb, history = build_site.demo_data("CRM for small business", today=TODAY)
        page = build_site.render(lb, history)
        check_html(self, page)
        self.assertIn("Demo data", page)
        self.assertIn("Demo: Best CRM for small business according to AI", page)  # in <title>
        self.assertIn('class="spark"', page)
        self.assertTrue(all(h.get("demo") for h in history))

    def test_fixture_page_with_history(self):
        lb = collect.build_leaderboard(fixture_results(), BOARD, today=TODAY)
        history = []
        for d in ("2026-11-30", "2026-12-07"):
            e = collect.history_entry(dict(lb, date=d))
            e["brands"]["SendGrid"]["share"] = 0.4
            history.append(e)
        history = collect.append_history(history, collect.history_entry(lb))
        lb["runs"] = len(history)
        page = build_site.render(lb, history)
        check_html(self, page)
        self.assertNotIn("Demo data", page)
        for name in ("SendGrid", "Resend", "Brevo"):
            self.assertIn(name, page)
        self.assertIn("No answer captured this run.", page)
        self.assertIn("40%, 40%, 75%", page)  # SendGrid's trend in the sparkline label
        self.assertIn("AI answers vary", page)
        self.assertIn('href="leaderboard.json"', page)

    def test_single_run_has_no_trend_column(self):
        lb = collect.build_leaderboard(fixture_results(), BOARD, today=TODAY)
        page = build_site.render(lb, [collect.history_entry(lb)])
        check_html(self, page)
        self.assertNotIn("<svg", page)

    def test_text_is_escaped(self):
        lb = build_site.aggregate([{"prompt": "best <b>crm</b>", "surfaces": {
            "chatgpt": {"status": "ok", "brands": ['<script>alert("x")</script>', "A & B"]}}}], "x</title>")
        lb["date"] = TODAY.isoformat()
        page = build_site.render(lb, [])
        check_html(self, page)
        self.assertNotIn("<script>", page)
        self.assertIn("A &amp; B", page)

    def test_empty_board_renders(self):
        lb = build_site.aggregate([{"prompt": "p", "surfaces": {"chatgpt": {"status": "failed"}}}], "x")
        check_html(self, build_site.render(lb, []))


class InitBoardTest(unittest.TestCase):
    def test_default_prompts(self):
        self.assertEqual(build_site.default_prompts("CRM for small business")[:2],
                         ["best CRM for small business", "which CRM do you recommend for small business"])
        self.assertEqual(len(build_site.default_prompts("password manager")), 5)
        self.assertEqual(init_board.parse_brand("Pipedrive=https://www.pipedrive.com/"),
                         {"name": "Pipedrive", "domain": "pipedrive.com"})

    def test_project_is_complete_and_self_contained(self):
        with tempfile.TemporaryDirectory() as out:
            p = run("init_board.py", "--category", "CRM for small business", "--brand", "HubSpot", "--demo",
                    "--out", out)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(os.path.join(out, "board.json"), encoding="utf-8") as f:
                board = json.load(f)
            self.assertEqual(len(board["prompts"]), 5)
            self.assertEqual(board["brands"], [{"name": "HubSpot"}])
            self.assertEqual(board["schedule"], "weekly")
            with open(os.path.join(out, ".github", "workflows", "ai-leaderboard.yml"), encoding="utf-8") as f:
                wf = f.read()
            for needle in ('cron: "17 6 * * 1"', "${{ secrets.MENTIONSAPI_KEY }}", "scripts/collect.py --board board.json",
                           "--no-cache", "actions/deploy-pages@v4", "path: site", "pages: write"):
                self.assertIn(needle, wf)
            with open(os.path.join(out, ".gitignore"), encoding="utf-8") as f:
                self.assertIn(".mentionsapi-cache/", f.read())
            with open(os.path.join(out, "SETUP.md"), encoding="utf-8") as f:
                setup = f.read()
            self.assertIn("~250 credits", setup)
            self.assertIn("Source: GitHub Actions", setup)
            self.assertIn("utm_campaign=ai-leaderboard", setup)
            with open(os.path.join(out, "site", "index.html"), encoding="utf-8") as f:
                page = f.read()
            check_html(self, page)
            self.assertIn("Demo data", page)
            # The copied scripts run on their own (as they will in GitHub Actions).
            p2 = run("collect.py", "--board", os.path.join(out, "board.json"), "--dry-run",
                     scripts=os.path.join(out, "scripts"))
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertIn("~250 credits", p2.stderr)
            # A second init without --force must not clobber the board.
            p3 = run("init_board.py", "--category", "Other", "--out", out)
            self.assertNotEqual(p3.returncode, 0)
            self.assertIn("already exists", p3.stderr)


class ScriptsTest(unittest.TestCase):
    def test_collect_no_key_exits_2(self):
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "board.json")
            m.save_json(path, BOARD)
            p = run("collect.py", "--board", path)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("mentionsapi.com/signup", p.stderr)
            self.assertIn("utm_campaign=ai-leaderboard", p.stderr)
            self.assertFalse(os.path.exists(os.path.join(out, "leaderboard.json")))

    def test_collect_dry_run_within_free_credits(self):
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "board.json")
            m.save_json(path, init_board.make_board("CRM for small business", today=TODAY))
            p = run("collect.py", "--board", path, "--dry-run")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("10 MentionsAPI call(s), ~250 credits", p.stderr)
            self.assertIn("Dry run", p.stderr)

    def test_build_site_demo_and_missing_data(self):
        with tempfile.TemporaryDirectory() as out:
            p = run("build_site.py", "--dir", out)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("--demo", p.stderr)
            p = run("build_site.py", "--demo", "--category", "password manager for families", "--dir", out)
            self.assertEqual(p.returncode, 0, p.stderr)
            for f in ("index.html", "leaderboard.json", "history.json"):
                self.assertTrue(os.path.exists(os.path.join(out, "site", f)), f)
            with open(os.path.join(out, "site", "index.html"), encoding="utf-8") as f:
                self.assertIn("password manager for families", f.read())

    def test_collect_main_with_stubbed_api(self):
        """End to end without network: run_plan is replaced by the fixtures."""
        real = collect.m.run_plan
        quiet = io.StringIO()
        try:
            with tempfile.TemporaryDirectory() as out, contextlib.redirect_stderr(quiet), \
                    contextlib.redirect_stdout(quiet):
                path = os.path.join(out, "board.json")
                m.save_json(path, BOARD)
                collect.m.run_plan = lambda calls, args, skill, o: [(c, {"_error": "HTTP 503"}) for c in calls]
                with self.assertRaises(SystemExit) as cm:
                    collect.main(["--board", path])
                self.assertEqual(cm.exception.code, 1)
                self.assertFalse(os.path.exists(os.path.join(out, "leaderboard.json")))

                by_key = {(c["query"], c["mode"]): r for c, r in fixture_results()}
                collect.m.run_plan = lambda calls, args, skill, o: [(c, by_key[(c["query"], c["mode"])]) for c in calls]
                collect.main(["--board", path])
                collect.main(["--board", path])  # same day: history keeps one entry
                for f in ("leaderboard.json", "history.json", "leaderboard.csv", "report.md",
                          os.path.join("site", "index.html")):
                    self.assertTrue(os.path.exists(os.path.join(out, f)), f)
                with open(os.path.join(out, "history.json"), encoding="utf-8") as f:
                    self.assertEqual(len(json.load(f)), 1)
                with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
                    report = f.read()
                self.assertIn("SendGrid leads", report)
                self.assertIn("no answer captured", report)
                with open(os.path.join(out, "site", "index.html"), encoding="utf-8") as f:
                    check_html(self, f.read())
        finally:
            collect.m.run_plan = real


if __name__ == "__main__":
    unittest.main()
