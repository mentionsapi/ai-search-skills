"""Offline tests for what-ai-says-about-me. Run from the repo root:
python3 -m unittest discover -s skills/what-ai-says-about-me/tests -t skills/what-ai-says-about-me
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
FIX = os.path.join(HERE, "fixtures")
PAGES = os.path.join(FIX, "pages")
sys.path.insert(0, SCRIPTS)

import _mentionsapi as m  # noqa: E402
import ask_engines as ae  # noqa: E402
import build_profile as bp  # noqa: E402

NAME = "Priya Raman"


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def read_file(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def no_key_env():
    env = dict(os.environ)
    env.pop("MENTIONSAPI_KEY", None)
    env.pop("MENTIONSAPI_API_KEY", None)
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reachable, in case a test goes wrong
    return env


def build(out, *extra):
    return subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "build_profile.py"), "--name", NAME,
         "--facts", os.path.join(FIX, "facts.yml"), "--from-dir", PAGES,
         "--link", "https://priyaraman.dev/", "--link", "https://github.com/priyaraman-dev",
         "--link", "https://www.linkedin.com/in/priyaraman-dev", "--out", out] + list(extra),
        capture_output=True, text=True, env=no_key_env(), timeout=60)


class ProfileCase(unittest.TestCase):
    """Builds facts.json once from the fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        cls.proc = build(cls.out, "--i-am-this-person")
        cls.profile = json.loads(read_file(os.path.join(cls.out, "facts.json")))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, ignore_errors=True)

    def facts(self, key):
        return [f["value"] for f in self.profile["facts"] if f["key"] == key]


class TestBuildProfile(ProfileCase):
    def test_runs_and_writes_outputs(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertTrue(self.proc.stdout.strip().endswith("profile_audit.md"))
        for name in ("facts.json", "questions.txt", "profile_audit.md"):
            self.assertTrue(os.path.exists(os.path.join(self.out, name)), name)
        self.assertEqual(self.profile["consent"], "self")

    def test_facts_with_sources(self):
        self.assertIn("Fernleaf Analytics", self.facts("company"))
        self.assertIn("Brightwave Labs", self.facts("company"))       # GitHub @brightwave-labs + about page
        self.assertIn("Bengaluru, India", self.facts("location"))
        self.assertNotIn("Bengaluru", self.facts("location"))           # folded into "Bengaluru, India"
        self.assertIn("IIT Madras", self.facts("education"))
        self.assertIn("https://x.com/priyaraman_dev", self.facts("x"))
        company = [f for f in self.profile["facts"] if f["value"] == "Fernleaf Analytics"][0]
        self.assertIn("you", company["sources"])
        self.assertTrue(any("structured data" in s for s in company["sources"]))

    def test_other_people_in_schema_ignored(self):
        self.assertNotIn("CTO", self.facts("role"))  # Arun Mehta's Person block on the same page

    def test_questions(self):
        qs = read_file(os.path.join(self.out, "questions.txt")).splitlines()
        self.assertEqual(qs[0], "Who is Priya Raman?")
        self.assertIn("Who is Priya Raman, founder of Fernleaf Analytics?", qs)
        self.assertIn("What is Priya Raman known for?", qs)
        self.assertTrue(any(q.startswith("Is Priya Raman a good founder") for q in qs))

    def test_audit(self):
        md = read_file(os.path.join(self.out, "profile_audit.md"))
        self.assertIn("Different locations", md)            # Bengaluru vs Bangalore (GitHub)
        self.assertIn("Profiles missing from your sameAs", md)
        self.assertIn("linkedin.com blocks automated requests", md)
        self.assertIn("Name-collision risk", md)
        self.assertIn("~265 credits", md)
        self.assertIn("utm_campaign=what-ai-says-about-me", md)
        self.assertEqual(self.profile["audit"]["collision_risk"], "medium")

    def test_name_variants(self):
        self.assertEqual(self.profile["name_variants"][:2], ["Priya Raman", "P. Raman"])


class TestHelpers(unittest.TestCase):
    def test_parse_facts_text(self):
        got = bp.parse_facts_text("# c\nTitle: Founder\ncompany = \"Acme, Inc.\"\nknown for:\n  - x\n  - y\nbad line\n")
        self.assertEqual(got, [("role", "Founder"), ("company", "Acme, Inc."), ("known_for", "x"), ("known_for", "y")])
        self.assertEqual(bp.norm_value("company", "Acme, Inc."), "Acme")
        self.assertEqual(bp.parse_fact_flag("city=Berlin"), ("location", "Berlin"))

    def test_github_facts(self):
        facts, info = bp.facts_from_github(load("pages/github_priyaraman-dev.json"), "https://github.com/priyaraman-dev")
        vals = {(f["key"], f["value"]) for f in facts}
        self.assertIn(("company", "Brightwave Labs"), vals)
        self.assertIn(("location", "Bangalore"), vals)
        self.assertIn(("website", "https://priyaraman.dev"), vals)
        self.assertEqual(info["name"], "Priya Raman")
        self.assertEqual(bp.github_user("https://github.com/priyaraman-dev"), "priyaraman-dev")
        self.assertIsNone(bp.github_user("https://github.com/priyaraman-dev/repo"))

    def test_collision_risk(self):
        self.assertEqual(bp.collision_risk("John Smith")[0], "high")
        self.assertEqual(bp.collision_risk("Priya Raman")[0], "medium")
        self.assertEqual(bp.collision_risk("Xanthe Okonkwo-Vale")[0], "low")

    def test_location_cut_at_sentence(self):
        self.assertEqual(bp.clean_location("Bengaluru, India. Before"), "Bengaluru, India")


class TestConsent(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_build_profile_refuses_without_consent(self):
        r = build(self.out)
        self.assertEqual(r.returncode, bp.CONSENT_EXIT)
        self.assertIn("Refusing", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "facts.json")))

    def test_ask_engines_refuses_without_consent_even_on_dry_run(self):
        facts = os.path.join(self.out, "facts.json")
        m.save_json(facts, {"name": NAME, "known_for": ["founder of Fernleaf Analytics"], "facts": []})
        for extra in ([], ["--dry-run"]):
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "ask_engines.py"), "--facts", facts] + extra,
                               capture_output=True, text=True, env=no_key_env(), timeout=60)
            self.assertEqual(r.returncode, bp.CONSENT_EXIT, r.stderr)
            self.assertIn("Refusing", r.stderr)
            self.assertNotIn("credits", r.stderr)  # refused before any plan is shown

    def test_have_consent_accepted(self):
        r = build(self.out, "--have-consent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(read_file(os.path.join(self.out, "facts.json")))["consent"], "consent")


class TestAskEnginesCli(ProfileCase):
    def run_ask(self, *extra):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, "ask_engines.py"),
                               "--facts", os.path.join(self.out, "facts.json")] + list(extra),
                              capture_output=True, text=True, env=no_key_env(), timeout=60)

    def test_dry_run(self):
        r = self.run_ask("--i-am-this-person", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("~265 credits", r.stderr)
        self.assertIn("Who is Priya Raman, founder of Fernleaf Analytics?", r.stderr)
        self.assertIn("Dry run", r.stderr)
        calls = ae.build_calls(self.profile, ae.default_question(self.profile), list(m.ASK_PROVIDERS))
        self.assertLessEqual(m.plan_cost(calls), 300)
        self.assertEqual(calls[0]["providers"], ["openai", "anthropic", "gemini", "perplexity"])
        self.assertEqual(calls[0]["track_brands"], [NAME])

    def test_no_key_exits_2(self):
        r = self.run_ask("--have-consent")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn(m.signup_url("what-ai-says-about-me"), r.stderr)


class TestFactMatching(ProfileCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        q = ae.default_question(cls.profile)
        calls = ae.build_calls(cls.profile, q, list(m.ASK_PROVIDERS))
        ask = m._normalise(calls[0], load("ask__who-is-priya-raman.json"))
        cls.results = [(calls[0], ask), (calls[1], load("ai_overview__priya-raman.json"))]
        cls.cards, cls.failures = ae.analyse(cls.profile, cls.results)
        cls.by = {c["engine"]: c for c in cls.cards}

    def test_all_engines_present_in_order(self):
        self.assertEqual([c["engine"] for c in self.cards],
                         ["ChatGPT", "Claude", "Gemini", "Perplexity", "Google AI Overview"])

    def test_match_fact(self):
        self.assertEqual(ae.match_fact("role", "Co-founder & CEO", "She is the cofounder of X."), "confirmed")
        self.assertEqual(ae.match_fact("company", "Fernleaf Analytics Inc.", "at Fernleaf Analytics"), "confirmed")
        self.assertEqual(ae.match_fact("location", "Bengaluru, India", "a Bengaluru-based startup"), "partial")
        self.assertEqual(ae.match_fact("education", "IIT Madras", "studied at MIT"), "missing")

    def test_chatgpt_right(self):
        c = self.by["ChatGPT"]
        self.assertEqual(c["verdict"], "Mostly right")
        self.assertEqual((c["confirmed"], c["total_facts"]), (4, 4))
        self.assertEqual(c["possible_errors"], [])          # Brightwave Labs is known from her own pages
        self.assertEqual(c["own_pages_cited"], ["https://priyaraman.dev/about"])
        self.assertLessEqual(len(c["quote"]), 301)

    def test_claude_doesnt_know(self):
        c = self.by["Claude"]
        self.assertEqual(c["verdict"], "Doesn't know you")
        echoed = [f for f in c["facts"] if f["status"] == "confirmed"]
        self.assertTrue(all(f["in_question"] for f in echoed))  # it only repeated the question

    def test_gemini_namesake(self):
        c = self.by["Gemini"]
        self.assertEqual(c["verdict"], "May be describing someone else")
        self.assertTrue(any("different field" in s for s in c["namesake_signs"]))
        vals = {e["value"] for e in c["possible_errors"]}
        self.assertIn("Chennai", vals)
        self.assertIn("actress", vals)

    def test_perplexity_flags(self):
        c = self.by["Perplexity"]
        self.assertTrue(c["verdict"].startswith("Partly right"))
        vals = {e["value"] for e in c["possible_errors"]}
        self.assertIn("product manager at Zenlytics", vals)
        self.assertIn("San Francisco", vals)
        self.assertEqual(c["own_pages_cited"], ["https://github.com/priyaraman-dev"])  # not someone-else's LinkedIn

    def test_overview_excerpt(self):
        c = self.by["Google AI Overview"]
        self.assertTrue(c["excerpt_only"])
        self.assertEqual(c["verdict"], "Mostly right")
        self.assertFalse(any("google.com/search" in u for u in c["citations"]))

    def test_failed_overview_is_not_a_miss(self):
        q = ae.default_question(self.profile)
        calls = ae.build_calls(self.profile, q, list(m.ASK_PROVIDERS))
        cards, failures = ae.analyse(self.profile, [(calls[1], load("ai_overview__failed.json"))])
        self.assertEqual(cards, [])
        self.assertEqual(failures[0]["engine"], "Google AI Overview")

    def test_fix_list_and_report(self):
        fixes = ae.fix_list(self.profile, self.cards)
        joined = " ".join(fixes)
        self.assertIn("Engines missed", joined)
        self.assertIn("Chennai", joined)
        self.assertIn("Talk page", joined)                 # Wikipedia was cited
        self.assertNotIn("someone-else-priya", joined)     # never suggests editing others' pages
        out = tempfile.mkdtemp()
        try:
            path = ae.write_outputs(out, self.profile, ae.default_question(self.profile), self.cards,
                                    self.failures, fixes, "us")
            md = read_file(path)
            self.assertIn("## Gemini: May be describing someone else", md)
            self.assertIn("one sample", md)
            self.assertIn("(yours)", md)
            data = json.loads(read_file(os.path.join(out, "what_ai_says.json")))
            self.assertEqual(len(data["engines"]), 5)
            rows = list(csv.reader(read_file(os.path.join(out, "what_ai_says.csv")).splitlines()))
            self.assertEqual(rows[0], ["engine", "verdict", "fact", "value", "status"])
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
