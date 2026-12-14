"""Offline tests for open-lanes. Run from the repo root:
python3 -m unittest discover -s skills/open-lanes/tests -t skills/open-lanes
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

import lanes  # noqa: E402
import map_problems as mp  # noqa: E402


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    return env


def run(script, *args, cwd=None):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args),
                          capture_output=True, text=True, env=clean_env(), cwd=cwd, timeout=60)


class MapProblemsTest(unittest.TestCase):
    def test_split_niche_and_noun(self):
        self.assertEqual(mp.split_niche("invoicing for freelancers"), ("invoicing", "freelancers"))
        self.assertEqual(mp.split_niche("project management"), ("project management", None))
        self.assertEqual(mp.product_noun("invoicing"), "software")
        self.assertEqual(mp.product_noun("transactional email api"), "")
        self.assertEqual(mp.product_noun("standing desk"), "")
        self.assertEqual(mp.product_noun("invoicing", override="app"), "app")
        self.assertEqual(mp.singular("agencies"), "agency")
        self.assertEqual(mp.singular("freelancers"), "freelancer")
        self.assertEqual(mp.singular("small business"), "small business")

    def test_generate_covers_all_intents_with_competitors(self):
        qs = mp.generate("invoicing for freelancers", ["chase late payments"], ["freelancers", "designers"],
                         ["FreshBooks", "Wave"])
        intents = {q["intent"] for q in qs}
        self.assertEqual(intents, set(mp.INTENTS))
        texts = [q["question"] for q in qs]
        self.assertIn("best invoicing software for freelancers", texts)
        self.assertIn("what do freelancers use instead of FreshBooks", texts)
        self.assertIn("FreshBooks vs Wave for freelancers", texts)
        self.assertIn("best way to chase late payments as a freelancer", texts)

    def test_setting_is_not_treated_as_people(self):
        texts = [q["question"] for q in mp.generate("standing desk for small apartments")]
        self.assertFalse(any("a small apartment use" in t or "do small apartments" in t for t in texts))
        self.assertFalse(any(" free " in f" {t} " for t in texts), "physical products shouldn't get 'free'")

    def test_dedupe_word_order(self):
        qs = [{"question": "best crm for agencies", "intent": "best-for", "source": "head"},
              {"question": "Best CRM for agencies", "intent": "best-for", "source": "template"},
              {"question": "for agencies best crm", "intent": "cheapest", "source": "template"}]
        self.assertEqual(len(mp.dedupe(qs)), 1)

    def test_specificity_prefers_specific(self):
        generic, _ = mp.specificity("best invoicing software")
        specific, why = mp.specificity("best way to send invoices in two currencies as a freelancer",
                                       ["freelancers"], ["send invoices in two currencies"])
        self.assertGreater(specific, generic)
        self.assertIn("states a real problem", why)

    def test_pick_top_mixes_intents_and_keeps_head(self):
        qs = mp.generate("invoicing for freelancers", ["chase late payments"], ["freelancers"], ["FreshBooks"])
        qs = mp.score_all(mp.dedupe(qs), ["freelancers"], ["chase late payments"], ["FreshBooks"])
        top = mp.pick_top(qs, 5)
        self.assertEqual(len(top), 5)
        self.assertEqual(top[0]["question"], "best invoicing software for freelancers")
        self.assertEqual(len({q["intent"] for q in top}), 5)

    def test_end_to_end_writes_files(self):
        with tempfile.TemporaryDirectory() as out:
            p = run("map_problems.py", "--niche", "invoicing for freelancers", "--problem", "chase late payments",
                    "--competitor", "FreshBooks", "--out", out)
            self.assertEqual(p.returncode, 0, p.stderr)
            for f in ("questions.txt", "question_map.md", "question_map.json", "questions.csv"):
                self.assertTrue(os.path.exists(os.path.join(out, f)), f)
            with open(os.path.join(out, "questions.txt"), encoding="utf-8") as f:
                self.assertEqual(len(f.read().split("\n")), 6)  # 5 lines + trailing newline
            with open(os.path.join(out, "question_map.md"), encoding="utf-8") as f:
                md = f.read()
            self.assertIn("## Next step", md)
            self.assertIn("~250 credits", md)
            self.assertIn("utm_campaign=open-lanes", md)
            self.assertIn("not a measurement", md)
            self.assertTrue(p.stdout.strip().endswith("question_map.md"))


class SourceAndBrandTest(unittest.TestCase):
    def test_source_kinds(self):
        k = lambda u, t="": lanes.source_kind(u, t, now_year=2026)  # noqa: E731
        self.assertEqual(k("https://www.reddit.com/r/nextjs/comments/1/x/"), "ugc")
        self.assertEqual(k("https://www.youtube.com/watch?v=1"), "ugc")
        self.assertEqual(k("https://community.hubspot.com/t5/x"), "ugc")
        self.assertEqual(k("https://www.g2.com/categories/crm", "Best CRM"), "directory")
        self.assertEqual(k("https://site.com/blog/best-email-apis-2023", "10 Best Email APIs in 2023"),
                         "listicle_old")
        self.assertEqual(k("https://site.com/blog/best-email-apis", "Best Email APIs (2026)"), "listicle")
        self.assertEqual(k("https://sendgrid.com/en-us/pricing", "Pricing"), "vendor")
        self.assertEqual(k("https://resend.com/"), "vendor")
        self.assertEqual(k("https://bestfriends.org/pet-care-resources/how-stop-dog-pulling-leash"), "other")

    def test_brand_keys(self):
        self.assertEqual(lanes.brand_key("HubSpot CRM"), "hubspot")
        self.assertEqual(lanes.domain_key("postmarkapp.com"), "postmark")
        self.assertEqual(lanes.domain_key("https://www.getharvest.com/pricing"), "harvest")
        self.assertTrue(lanes.keys_match(lanes.brand_key("Amazon SES"), lanes.domain_key("aws.amazon.com")))
        self.assertFalse(lanes.keys_match("aws", "awsome"))  # prefixes under 4 characters don't count

    def test_surface_states(self):
        self.assertEqual(lanes.surface(fixture("chatgpt_live_email_api.json"), "chatgpt")[0], "ok")
        st, err = lanes.surface(fixture("ai_overview_failed.json"), "ai_overview")
        self.assertEqual((st, err), ("failed", "upstream_unavailable"))
        self.assertEqual(lanes.surface(fixture("ai_overview_no_answer.json"), "ai_overview")[0], "no_answer")
        self.assertEqual(lanes.surface({"_error": "HTTP 500"}, "chatgpt")[0], "failed")

    def test_chatgpt_tools_in_order(self):
        slot = fixture("chatgpt_live_email_api.json")["providers"]["chatgpt"]
        names = [t["name"] for t in lanes.chatgpt_tools(slot)]
        self.assertEqual(names, ["Resend", "Postmark", "Amazon SES", "Mailgun", "SendGrid"])

    def test_aio_product_cards_count_by_title_only(self):
        slot = fixture("ai_overview_dog_leash.json")["providers"]["ai_overview"]
        brands = lanes.aio_brands(slot, ["Spark Paws", "PetSafe"], 2026)
        self.assertEqual(brands, ["PetSafe", "Spark Paws"])  # product-card titles, in citation order
        self.assertEqual(lanes.aio_brands(slot, ["Halti"], 2026), [])


class LaneScoringTest(unittest.TestCase):
    QS = ["disagree q", "owned q", "failed q", "no aio q", "dog q", "never ran q"]

    @classmethod
    def setUpClass(cls):
        gpt = fixture("chatgpt_live_email_api.json")
        pairs = [("disagree q", gpt, fixture("ai_overview_email_disagree.json")),
                 ("owned q", gpt, fixture("ai_overview_email_owned.json")),
                 ("failed q", gpt, fixture("ai_overview_failed.json")),
                 ("no aio q", gpt, fixture("ai_overview_no_answer.json")),
                 ("dog q", {"_error": "HTTP 500"}, fixture("ai_overview_dog_leash.json"))]
        results = []
        for q, g, a in pairs:
            results.append(({"query": q, "mode": "chatgpt_live"}, g))
            results.append(({"query": q, "mode": "ai_overview"}, a))
        cls.rows = {r["question"]: r for r in lanes.analyse(results, ["Resend"], now_year=2026, questions=cls.QS)}

    def test_disagreement_is_an_open_lane(self):
        r = self.rows["disagree q"]
        self.assertEqual(r["ai_overview"]["brands"], ["Brevo", "SendGrid"])
        self.assertAlmostEqual(r["overlap"], 1 / 6, places=2)
        self.assertEqual(r["verdict"], "open lane")
        self.assertEqual(r["coverage"], "full")
        self.assertEqual(r["oldest_year"], 2023)
        codes = [c["code"] for c in r["reasons"]]
        self.assertIn("disagree", codes)
        self.assertIn("weak", codes)

    def test_same_leader_everywhere_is_owned(self):
        r = self.rows["owned q"]
        self.assertEqual(r["owner"], "Resend")
        self.assertEqual(r["verdict"], "owned")
        self.assertEqual(r["score"], 0)

    def test_failed_surface_is_missing_data_not_absence(self):
        r = self.rows["failed q"]
        self.assertEqual(r["ai_overview"]["status"], "failed")
        self.assertNotIn("disagree", r["components"])
        self.assertEqual(r["verdict"], "unclear")
        self.assertNotIn("brands", r["ai_overview"])

    def test_no_ai_answer_is_its_own_open_lane(self):
        r = self.rows["no aio q"]
        self.assertEqual(r["components"]["disagree"], 35)
        self.assertEqual(r["components"]["no_winner"], 25)
        self.assertEqual(r["verdict"], "open lane")

    def test_unrun_question_has_no_data(self):
        self.assertEqual(self.rows["never ran q"]["verdict"], "no data")
        self.assertIsNone(self.rows["never ran q"]["score"])

    def test_headline_and_outputs(self):
        rows = [self.rows[q] for q in self.QS]
        h = lanes.headline(rows)
        self.assertTrue(h.startswith("2 of 6 questions are open lanes"), h)
        self.assertIn("'owned q' is owned by Resend on both engines", h)
        self.assertIn("no AI answer for 1", h)
        with tempfile.TemporaryDirectory() as out:
            path = lanes.write_outputs(rows, {"niche": "email api", "region": "us", "date": "2026-12-14"}, out)
            with open(path, encoding="utf-8") as f:
                md = f.read()
            self.assertIn("no answer captured", md)
            self.assertIn("one sample", md)
            self.assertIn("MentionsAPI", md)
            with open(os.path.join(out, "lanes.json"), encoding="utf-8") as f:
                self.assertEqual(len(json.load(f)["questions"]), 6)
            self.assertTrue(os.path.exists(os.path.join(out, "lanes.csv")))


class ApiScriptTest(unittest.TestCase):
    def test_no_key_exits_2_with_signup(self):
        with tempfile.TemporaryDirectory() as out:
            p = run("lanes.py", "-q", "best invoicing software for freelancers", "--out", out)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn("mentionsapi.com/signup", p.stderr)
            self.assertIn("utm_campaign=open-lanes", p.stderr)

    def test_dry_run_default_plan_within_free_credits(self):
        with tempfile.TemporaryDirectory() as out:
            mp_run = run("map_problems.py", "--niche", "invoicing for freelancers", "--competitor", "FreshBooks",
                         "--out", out)
            self.assertEqual(mp_run.returncode, 0, mp_run.stderr)
            p = run("lanes.py", "--questions", os.path.join(out, "questions.txt"), "--dry-run")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("10 MentionsAPI call(s), ~250 credits", p.stderr)
            self.assertIn("Dry run", p.stderr)
            self.assertFalse(os.path.exists(os.path.join(out, "lanes.md")))


if __name__ == "__main__":
    unittest.main()
