"""Offline tests for citation-heist. Run from the repo root:
    python3 -m unittest discover -s skills/citation-heist/tests -t skills/citation-heist
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

import compare_pages as cp  # noqa: E402
import recheck  # noqa: E402
import recon  # noqa: E402

TODAY = datetime.date(2026, 12, 14)
QUESTION = "best transactional email api for a next.js app"
CITED_URL = "https://mailbench.dev/best-email-api-nextjs"
PAGE_URL = "https://postbox.io/email-apis"
YOURS = "reactemailtemplates.com"  # appears in the real ChatGPT fixture as retrieved, not cited


def html(name):
    with open(os.path.join(FIX, "pages", name), encoding="utf-8") as f:
        return f.read()


def result(name):
    with open(os.path.join(FIX, "api", name), encoding="utf-8") as f:
        data = json.load(f)
    return {"query": data["query"], "mode": data["mode"]}, data


def no_key_env():
    env = dict(os.environ)
    env.pop("MENTIONSAPI_KEY", None)
    env.pop("MENTIONSAPI_API_KEY", None)
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reachable, in case a test goes wrong
    return env


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args],
                          capture_output=True, text=True, timeout=60, env=no_key_env())


def baseline_results():
    return [result("ai_overview_email_api_failed.json"), result("ai_mode_email_api_synthetic.json"),
            result("chatgpt_live_email_api.json")]


def write_baseline(folder, created):
    surfaces = recon.fill_missing(recon.summarise(baseline_results(), YOURS))
    base = recon.snapshot(QUESTION, YOURS, "reactemailtemplates", "us", surfaces, now=created)
    path = os.path.join(folder, "baseline.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(base, f)
    return path, base


class PageFeatures(unittest.TestCase):
    def setUp(self):
        self.cited = cp.page_features(html("cited.html"), CITED_URL, QUESTION, TODAY)
        self.yours = cp.page_features(html("page.html"), PAGE_URL, QUESTION, TODAY)

    def test_direct_answer(self):
        self.assertTrue(self.cited["direct_answer"])
        self.assertFalse(self.yours["direct_answer"])
        self.assertIn("transactional", self.yours["missing_terms_in_opening"])

    def test_signals(self):
        c = self.cited
        self.assertEqual(c["date"], "2026-11-20")
        self.assertTrue(c["has_date_modified"])
        self.assertIn("Dana Ruiz", c["authors"])
        self.assertTrue(c["credentials"])
        self.assertEqual(c["schema_types"], ["Article", "FAQPage"])  # BreadcrumbList is generic
        self.assertEqual(c["tables"], 1)
        self.assertGreaterEqual(c["figures"], 10)
        self.assertGreaterEqual(c["first_hand"], 2)
        self.assertEqual(c["internal_links"], 2)
        self.assertIsNone(self.yours["date"])
        self.assertFalse(self.yours["byline"])

    def test_nav_and_footer_excluded(self):
        self.assertNotIn("Newsletter", self.cited["headings"])

    def test_gaps_ranked_with_direct_answer_first(self):
        gaps = cp.find_gaps(self.cited, self.yours)
        factors = [g["factor"] for g in gaps[:5]]
        self.assertEqual(factors[0], "Direct answer in the first 100 words")
        self.assertIn("Sub-topic coverage", factors)
        self.assertIn("Freshness", factors)

    def test_missing_sections_skip_boilerplate_and_matches(self):
        missing = cp.missing_sections(self.cited, self.yours)
        self.assertIn("How we tested", missing)
        self.assertNotIn("Pricing compared", missing)  # yours has it
        self.assertNotIn("Related articles", missing)

    def test_missing_facts_are_whole_sentences(self):
        facts = cp.missing_facts(self.cited, self.yours)
        self.assertIn("Each provider sent the same 10,000 messages over 48 hours.", facts)
        self.assertFalse(any(f.startswith("How we tested") for f in facts))

    def test_no_gap_when_pages_match(self):
        gaps = cp.find_gaps(self.cited, self.cited)
        self.assertEqual(gaps, [])

    def test_client_rendered_page_flagged(self):
        shell = "<html><head><script>" + "var a=1;" * 900 + "</script></head><body><div id=root></div></body></html>"
        self.assertTrue(cp.page_features(shell, PAGE_URL, QUESTION, TODAY)["csr"])

    def test_parse_date_formats(self):
        self.assertEqual(cp.parse_date("Updated March 3, 2025"), datetime.date(2025, 3, 3))
        self.assertEqual(cp.parse_date("3 Mar 2025"), datetime.date(2025, 3, 3))
        self.assertEqual(cp.parse_date("2025-03-03T10:00:00Z"), datetime.date(2025, 3, 3))


class CompareCli(unittest.TestCase):
    def test_from_dir_end_to_end(self):
        with tempfile.TemporaryDirectory() as out:
            proc = run("compare_pages.py", "--from-dir", os.path.join(FIX, "pages"), "--cited", CITED_URL,
                       "--page", PAGE_URL, "--question", QUESTION, "--out", out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(os.path.join(out, "gap.md"), encoding="utf-8") as f:
                gap = f.read()
            with open(os.path.join(out, "brief.md"), encoding="utf-8") as f:
                brief = f.read()
            self.assertIn("| Factor | Cited page | Your page |", gap)
            self.assertIn("## The 5 most important gaps", gap)
            self.assertIn("## Next step", gap)
            self.assertIn("recon.py", gap)
            self.assertIn("170 total", gap)
            self.assertIn("utm_campaign=citation-heist", gap)
            self.assertIn("## 1. Put the answer at the top", brief)
            self.assertIn("How we tested", brief)
            self.assertIn("Article (with author, datePublished, dateModified)", brief)
            self.assertIn("don't copy", brief.lower())
            self.assertTrue(os.path.exists(os.path.join(out, "compare.json")))

    def test_baseline_fills_question_and_points_to_recheck(self):
        with tempfile.TemporaryDirectory() as out:
            path, _ = write_baseline(out, datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc))
            proc = run("compare_pages.py", "--baseline", path, "--from-dir", os.path.join(FIX, "pages"),
                       "--cited", CITED_URL, "--page", PAGE_URL)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(os.path.join(out, "gap.md"), encoding="utf-8") as f:
                gap = f.read()
            self.assertIn(QUESTION, gap)
            self.assertIn("recheck.py", gap)


class Recon(unittest.TestCase):
    def setUp(self):
        self.surfaces = recon.fill_missing(recon.summarise(baseline_results(), YOURS))

    def test_failed_surface_is_no_data(self):
        s = self.surfaces["ai_overview"]
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["error"], "upstream_unavailable")
        self.assertFalse(s["cited_you"])

    def test_retrieved_not_cited_marks_close(self):
        s = self.surfaces["chatgpt"]
        self.assertEqual(s["status"], "answered")
        self.assertEqual(len(s["citations"]), 8)
        self.assertEqual(s["yours_retrieved_not_cited"],
                         ["https://reactemailtemplates.com/blog/best-email-api-for-nextjs"])
        cited_urls = {recon.norm_url(c["url"]) for c in s["citations"]}
        self.assertFalse(any(recon.norm_url(r["url"]) in cited_urls for r in s["retrieved_not_cited"]))
        self.assertIn("you're close", recon.headline(self.surfaces))

    def test_cited_domain_detected(self):
        surfaces = recon.summarise(baseline_results(), "resend.com")
        self.assertTrue(surfaces["chatgpt"]["cited_you"])
        self.assertTrue(surfaces["ai_mode"]["cited_you"])
        self.assertIn("2 of 2 surfaces", recon.headline(surfaces))

    def test_top_competitor_cited_on_most_surfaces(self):
        top = recon.top_competitor(self.surfaces, YOURS)
        self.assertEqual(top["url"], "https://dreamlit.ai/blog/best-email-api-providers")
        self.assertEqual(top["surfaces"], ["Google AI Mode", "ChatGPT"])

    def test_partial_run_fills_missing_surfaces(self):
        surfaces = recon.fill_missing(recon.summarise([result("chatgpt_live_email_api.json")], YOURS))
        self.assertEqual(set(surfaces), {"ai_overview", "ai_mode", "chatgpt"})
        self.assertIn("run stopped", surfaces["ai_mode"]["error"])

    def test_report_and_baseline(self):
        with tempfile.TemporaryDirectory() as out:
            base = recon.snapshot(QUESTION, YOURS, "x", "us", self.surfaces,
                                  page=recon.pick_page(self.surfaces))
            path, cmd = recon.write_outputs(base, out, SCRIPTS)
            with open(path, encoding="utf-8") as f:
                report = f.read()
            self.assertIn("compare_pages.py", cmd)
            self.assertIn("--page https://reactemailtemplates.com/blog/best-email-api-for-nextjs", cmd)
            self.assertIn("(yours: you're close)", report)
            self.assertIn("No answer captured", report)
            with open(os.path.join(out, "baseline.json"), encoding="utf-8") as f:
                saved = json.load(f)
            self.assertTrue(saved["created_at"].endswith("Z"))
            self.assertEqual(saved["top_competitor_url"], "https://dreamlit.ai/blog/best-email-api-providers")

    def test_no_key_exits_2(self):
        with tempfile.TemporaryDirectory() as out:
            proc = run("recon.py", "--question", QUESTION, "--domain", YOURS, "--out", out)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("mentionsapi.com/signup", proc.stderr)
        self.assertIn("utm_campaign=citation-heist", proc.stderr)

    def test_dry_run_costs_85(self):
        with tempfile.TemporaryDirectory() as out:
            proc = run("recon.py", "--question", QUESTION, "--domain", YOURS, "--out", out, "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("3 MentionsAPI call(s), ~85 credits", proc.stderr)


class Recheck(unittest.TestCase):
    def test_before_after(self):
        old = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            _, base = write_baseline(folder, old)
            after_results = [result("ai_overview_email_api_after_synthetic.json"),
                             result("ai_mode_email_api_synthetic.json"), result("chatgpt_live_email_api.json")]
            surfaces = recon.fill_missing(recon.summarise(after_results, YOURS))
            after = recon.snapshot(QUESTION, YOURS, "x", "us", surfaces,
                                   now=datetime.datetime(2026, 12, 14, tzinfo=datetime.timezone.utc))
            rows = recheck.compare(base, surfaces)
            verdicts = {r["surface"]: r["verdict"] for r in rows}
            self.assertEqual(verdicts["ai_overview"], "cited now (no baseline)")
            self.assertEqual(verdicts["ai_mode"], "still not cited")
            self.assertEqual(verdicts["chatgpt"], "close")
            path = recheck.write_outputs(base, after, rows, os.path.join(folder, "recheck-2026-12-14"), folder)
            with open(path, encoding="utf-8") as f:
                report = f.read()
            self.assertIn("Cited on 1 of 3 surfaces on 2026-12-14, 0 of 2 on 2026-12-01.", report)
            self.assertIn("signal, not proof", report)
            self.assertIn("| Google AI Overview | no data | yes |", report)

    def test_won_and_lost(self):
        before = {"status": "answered", "cited_you": False}
        self.assertEqual(recheck.verdict(before, {"status": "answered", "cited_you": True}), "won")
        self.assertEqual(recheck.verdict({"status": "answered", "cited_you": True},
                                         {"status": "answered", "cited_you": False}), "lost")
        self.assertEqual(recheck.verdict(before, {"status": "failed", "cited_you": False}), "no data")
        self.assertEqual(recheck.verdict(before, {"status": "no_ai_answer", "cited_you": False}), "no AI answer")

    def test_refuses_before_seven_days(self):
        with tempfile.TemporaryDirectory() as folder:
            path, _ = write_baseline(folder, datetime.datetime.now(datetime.timezone.utc))
            proc = run("recheck.py", "--baseline", path)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("--force", proc.stderr)
            self.assertNotIn("MENTIONSAPI_KEY is not set", proc.stderr)
            forced = run("recheck.py", "--baseline", path, "--force")
            self.assertEqual(forced.returncode, 2, forced.stderr)
            self.assertIn("mentionsapi.com/signup", forced.stderr)

    def test_dry_run_old_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            path, _ = write_baseline(folder, datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc))
            proc = run("recheck.py", "--baseline", path, "--dry-run")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("~85 credits", proc.stderr)
            self.assertNotIn("days old", proc.stderr)


if __name__ == "__main__":
    unittest.main()
