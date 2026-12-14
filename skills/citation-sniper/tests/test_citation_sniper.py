"""Offline tests for citation-sniper. Run from the repo root:
    python3 -m unittest discover -s skills/citation-sniper/tests -t skills/citation-sniper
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

import harvest_questions as hq  # noqa: E402
import snipe  # noqa: E402

TODAY = datetime.date(2026, 12, 14)


def api(name):
    with open(os.path.join(FIX, "api", name), encoding="utf-8") as f:
        return json.load(f)


def result(name):
    data = api(name)
    return {"query": data["query"], "mode": data["mode"]}, data


def no_key_env():
    env = dict(os.environ)
    env.pop("MENTIONSAPI_KEY", None)
    env.pop("MENTIONSAPI_API_KEY", None)
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reachable, in case a test goes wrong
    return env


class QuestionScoring(unittest.TestCase):
    def test_real_questions_score_high(self):
        for q in ("How do I stop my dog from pulling on the leash?",
                  "What is the best keyword research tool for beginners?",
                  "Ahrefs vs Semrush for small agencies"):
            self.assertGreaterEqual(hq.question_score(q, "h2"), 50, q)

    def test_navigation_rhetorical_and_page_bound_score_low(self):
        self.assertEqual(hq.question_score("Contact us", "h2"), 0)
        self.assertEqual(hq.question_score("Frequently Asked Questions", "h2"), 0)
        self.assertEqual(hq.question_score("Do you want to go viral on Facebook?", "text"), 0)
        self.assertLess(hq.question_score("Can I cancel this?", "text"), 50)
        self.assertLess(hq.question_score("Who should use the website SEO checker?", "h2"),
                        hq.question_score("Who should use an SEO checker for local businesses?", "h2"))

    def test_title_site_name_removed(self):
        self.assertEqual(hq.clean_text("How do I stop pulling? - LeashLab", "title"), "How do I stop pulling?")
        self.assertEqual(hq.clean_text("Step 1: Stop when the leash goes tight", "h2"),
                         "Stop when the leash goes tight")

    def test_clustering_merges_near_duplicates_only(self):
        cands = [
            {"text": "How long can a puppy stay in a crate at night?", "url": "a", "kind": "h2", "section": "/b/"},
            {"text": "How long can puppies stay in a crate at night", "url": "b", "kind": "h2", "section": "/b/"},
            {"text": "Does a no-pull harness stop a dog from pulling?", "url": "a", "kind": "faq", "section": "/b/"},
            {"text": "How do I stop my dog from pulling on the leash?", "url": "a", "kind": "h1", "section": "/b/"},
        ]
        for c in cands:
            c["score"] = hq.question_score(c["text"], c["kind"])
        rows = hq.cluster(cands)
        self.assertEqual(len(rows), 3)
        crate = [r for r in rows if "crate" in r["question"]][0]
        self.assertEqual(crate["pages"], 2)

    def test_pick_top_spreads_across_pages(self):
        rows = [{"question": f"q{i}", "score": 90 - i, "section": "/b/", "source_url": "one", "pages": 1}
                for i in range(5)]
        rows.append({"question": "other", "score": 60, "section": "/b/", "source_url": "two", "pages": 1})
        top = hq.pick_top(rows, 3)
        self.assertIn("other", [r["question"] for r in top])


class HarvestFromDir(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as out:
            proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, "harvest_questions.py"),
                                   "--from-dir", os.path.join(FIX, "site"), "--out", out],
                                  capture_output=True, text=True, timeout=60, env=no_key_env())
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in ("report.md", "questions.txt", "questions.csv", "questions.json"):
                self.assertTrue(os.path.exists(os.path.join(out, name)), name)
            with open(os.path.join(out, "questions.txt"), encoding="utf-8") as f:
                qs = [ln.strip() for ln in f if ln.strip()]
            self.assertIn("How do I stop my dog from pulling on the leash?", qs)
            self.assertIn("How long does loose leash training take for an adult dog?", qs)  # FAQ JSON-LD
            self.assertIn("Should I use a prong collar to stop pulling?", qs)  # <summary>
            self.assertFalse(any("Contact" in q or "Conclusion" in q for q in qs))
            with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
                report = f.read()
            self.assertIn("`/products/`", report.split("## Gaps")[1])  # products have no question pages
            self.assertIn("client-side rendered", report)
            self.assertIn("## Next step", report)
            self.assertIn("utm_campaign=citation-sniper", report)
            self.assertNotIn("dashboard", report.lower())

    def test_questions_file_and_topic_without_site(self):
        with tempfile.TemporaryDirectory() as out:
            qfile = os.path.join(out, "mine.txt")
            with open(qfile, "w", encoding="utf-8") as f:
                f.write("best crm for a 10 person marketing agency\ncontact\n")
            res = hq.analyse([], hq.file_candidates(qfile), ["crm for agencies"], 15)
            top = [r["question"] for r in res["top"]]
            self.assertEqual(top[0], "best crm for a 10 person marketing agency")
            self.assertNotIn("contact", top)


class SourceWeakness(unittest.TestCase):
    def test_source_types(self):
        self.assertEqual(snipe.source_type("https://www.reddit.com/r/dogs/comments/x/y/"), "forum")
        self.assertEqual(snipe.source_type("https://gardening.stackexchange.com/questions/1/x"), "forum")
        self.assertEqual(snipe.source_type("https://forums.example.com/t/leash/123"), "forum")
        self.assertEqual(snipe.source_type("https://medium.com/@a/b"), "open-publishing")
        self.assertEqual(snipe.source_type("https://www.youtube.com/watch?v=x"), "video")
        self.assertEqual(snipe.source_type("https://www.cdc.gov/x"), "authority")
        self.assertEqual(snipe.source_type("https://www.dogstrust.org.uk/dog-advice"), "web")

    def test_old_reddit_thread_is_weak(self):
        s = snipe.score_source({"url": "https://www.reddit.com/r/puppy101/comments/a/b_2021/",
                                "title": "Puppy won't stop biting (2021)"}, "how do I stop my puppy biting", TODAY)
        self.assertGreaterEqual(s["weakness"], 70)
        self.assertIn("ugc", s["tags"])
        self.assertIn("stale", s["tags"])
        self.assertEqual(s["year"], 2021)

    def test_year_from_today_not_hardcoded(self):
        cite = {"url": "https://x.com/2025/guide", "title": "Guide"}
        self.assertNotIn("stale", snipe.score_source(cite, "guide", datetime.date(2026, 6, 1))["tags"])
        self.assertIn("stale", snipe.score_source(cite, "guide", datetime.date(2027, 6, 1))["tags"])

    def test_off_topic_and_thin_and_page_date(self):
        s = snipe.score_source({"url": "https://agg.example/top-50-gadgets", "title": "50 Best Gadgets of 2026"},
                               "how do I stop my dog pulling on the leash", TODAY,
                               {"words": 180, "date": "2022-03-01", "csr": False})
        self.assertIn("offtopic", s["tags"])
        self.assertIn("thin", s["tags"])
        self.assertIn("stale", s["tags"])  # page date beats the 2026 in the title
        self.assertEqual(s["year"], 2022)

    def test_authority_is_strong(self):
        s = snipe.score_source({"url": "https://en.wikipedia.org/wiki/Leash", "title": "Leash - Wikipedia"},
                               "what is a leash", TODAY)
        self.assertEqual(s["weakness"], 0)

    def test_page_facts(self):
        html = ('<html><head><meta property="article:modified_time" content="2021-05-02T10:00:00Z"></head>'
                '<body><nav>menu words here</nav><p>' + "word " * 120 + '</p></body></html>')
        facts = snipe.page_facts(html)
        self.assertEqual(facts["date"], "2021-05-02")
        self.assertGreaterEqual(facts["words"], 120)
        self.assertFalse(facts["csr"])


class SnipeAnalysis(unittest.TestCase):
    def analyse(self, *names, domain="leashlab.com", pages=None, questions=()):
        return snipe.analyse([result(n) for n in names], domain, TODAY, pages, questions)

    def test_real_dog_leash_fixture_is_hard_and_drops_shopping_links(self):
        res = self.analyse("ai_overview_dog_leash.json")
        v = res["verdicts"][0]
        self.assertEqual(v["status"], "hard")
        domains = [s["domain"] for s in v["sources"]]
        self.assertNotIn("google.com", domains)
        self.assertIn("bestfriends.org", domains)

    def test_reddit_question_is_a_snipe_with_angle(self):
        v = self.analyse("ai_overview_reddit_synthetic.json")["verdicts"][0]
        self.assertEqual(v["status"], "snipe")
        self.assertGreaterEqual(v["opportunity"], 60)
        self.assertEqual(v["sources"][0]["domain"], "reddit.com")
        self.assertIn("reddit.com thread", v["angle"])

    def test_failed_surface_is_no_data_not_weak(self):
        v = self.analyse("ai_overview_failed.json")["verdicts"][0]
        self.assertEqual(v["status"], "failed")
        self.assertEqual(v["error"], "upstream_unavailable")
        self.assertEqual(v["opportunity"], 0)

    def test_no_ai_answer_and_defend(self):
        res = self.analyse("ai_overview_no_answer_synthetic.json", "ai_overview_yours_synthetic.json")
        status = {v["question"]: v["status"] for v in res["verdicts"]}
        self.assertEqual(status["which leash length is best for recall training a beagle"], "no_ai_answer")
        self.assertEqual(status["what is the best no pull harness for a large dog"], "defend")

    def test_ai_mode_fixture_parses(self):
        v = self.analyse("ai_mode_crm.json", domain="example.com")["verdicts"][0]
        self.assertEqual(v["surface"], "ai_mode")
        self.assertEqual(len(v["sources"]), 5)

    def test_headline_and_report(self):
        names = ("ai_overview_reddit_synthetic.json", "ai_overview_dog_leash.json", "ai_overview_failed.json",
                 "ai_overview_no_answer_synthetic.json", "ai_overview_yours_synthetic.json")
        res = self.analyse(*names, questions=[api(n)["query"] for n in names] + ["never ran"])
        head = snipe.headline(res)
        self.assertTrue(head.startswith("1 of 4 questions cite something you can beat"), head)
        self.assertIn("1 cites a Reddit thread from 2021", head)
        self.assertIn("already cited on 1", head)
        with tempfile.TemporaryDirectory() as out:
            path = snipe.write_outputs(res, out, "leashlab.com", ["ai_overview"], "us", TODAY, False)
            with open(path, encoding="utf-8") as f:
                report = f.read()
            self.assertIn("## Snipe list", report)
            self.assertIn("No data captured", report)
            self.assertIn("No AI answer shown", report)
            self.assertIn("never ran", report)
            self.assertIn("AI answers change between runs", report)
            with open(os.path.join(out, "snipe_list.csv"), encoding="utf-8") as f:
                self.assertEqual(len(f.read().strip().splitlines()), 6)


class SnipeCli(unittest.TestCase):
    def run_snipe(self, *extra):
        qfile = os.path.join(FIX, "questions.txt")
        with tempfile.TemporaryDirectory() as out:
            return subprocess.run([sys.executable, os.path.join(SCRIPTS, "snipe.py"), "--questions", qfile,
                                   "--domain", "leashlab.com", "--out", out, *extra],
                                  capture_output=True, text=True, timeout=60, env=no_key_env())

    def test_no_key_exits_2_with_signup(self):
        proc = self.run_snipe()
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("mentionsapi.com/signup", proc.stderr)
        self.assertIn("utm_campaign=citation-sniper", proc.stderr)

    def test_dry_run_default_plan_fits_free_credits(self):
        proc = self.run_snipe("--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("15 MentionsAPI call(s), ~225 credits", proc.stderr)
        self.assertIn("nothing spent", proc.stderr)

    def test_over_budget_refuses(self):
        proc = self.run_snipe("--modes", "ai_overview,ai_mode")
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("--max-questions 6", proc.stderr)


if __name__ == "__main__":
    unittest.main()
