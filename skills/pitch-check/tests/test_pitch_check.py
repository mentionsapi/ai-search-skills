"""Offline tests for pitch-check. Run from the repo root: python3 tools/run_tests.py pitch-check

Nothing reaches the network: the API is replaced by tests/fakeapi.py and answers come from the
constructed fixtures in tests/fixtures (made-up roofing companies).
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, HERE)

import _agency as a  # noqa: E402
import _mentionsapi as m  # noqa: E402
import fakeapi  # noqa: E402
import pitch  # noqa: E402

PROSPECT, SUMMIT, OAKLINE = "Fernhill Roofing", "Summit Ridge Roofing", "Oakline Exteriors"
QUESTIONS = ["who is the best roofer for storm damage repair in Tulsa",
             "roofing company in Tulsa that handles insurance claims",
             "how much does a new roof cost in Tulsa and who should I call"]
ALL = [f"{who}_q{i}.json" for who in ("fernhill", "summit", "oakline") for i in (1, 2, 3)]
TWO = ["--competitor", SUMMIT, "--competitor", OAKLINE]
FULL = ["--full", "--max-credits", "1485"]


def fx(name):
    return fakeapi.fixture(FIX, name)


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    return env


def run(*args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "pitch.py")] + list(args),
                          capture_output=True, text=True, env=clean_env(), timeout=60)


def questions(n=3):
    return [x for q in QUESTIONS[:n] for x in ("-q", q)]


class PitchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "out")

    def tearDown(self):
        self.tmp.cleanup()

    def api(self, names=ALL, balance=None, change=None):
        bodies = [fx(n) for n in names]
        if change:
            bodies = [change(copy.deepcopy(b)) for b in bodies]
        return fakeapi.FakeAPI(bodies, balance=balance)

    def go(self, api, *extra, date="2026-12-23", prospect=PROSPECT, n=3, domain="fernhillroofing.example"):
        argv = ["--prospect", prospect, "--out", self.root] + questions(n) + list(extra)
        if domain:
            argv += ["--domain", domain]
        with fakeapi.offline(m, api), mock.patch.object(a, "today", lambda: date):
            return fakeapi.run_main(pitch.main, argv)

    def read(self, name, date="2026-12-23"):
        with open(os.path.join(self.root, date, name), encoding="utf-8") as f:
            return f.read()

    def data(self, date="2026-12-23"):
        return json.loads(self.read("pitch.json", date))


class TestCommandLine(PitchCase):
    def cli(self, *extra, n=3):
        return run("--prospect", PROSPECT, "--out", self.root, *(questions(n) + list(extra)))

    def test_no_key_exits_2_with_tagged_signup_link(self):
        r = self.cli(*TWO)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("utm_campaign=pitch-check", r.stderr)
        self.assertIn("export MENTIONSAPI_KEY", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_default_dry_run_is_a_one_check_preview_with_the_full_cost(self):
        r = self.cli("--dry-run", *TWO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Preview (the default run): question 1 of 3 for Fernhill Roofing only, on six AI engines, "
                      "one check. --full runs the whole pitch.", r.stderr)
        self.assertIn("1 MentionsAPI call(s), ~165 credits", r.stderr)
        self.assertIn("  - All live engines                165  Fernhill Roofing: who is the best roofer for storm "
                      "damage repair in Tulsa", r.stderr)
        self.assertIn("Dry run: nothing spent.", r.stderr)
        self.assertIn("The full pitch (3 questions, 2 competitors): 9 checks, 1,485 credits.", r.stderr)
        self.assertIn("1,485 credits: the $5 Monthly plan (1,000 credits a month) plus 1 top-up pack of 1,000 "
                      "credits at $4 ($9 in all), or the $54 Annual plan (12,000 credits up front).", r.stderr)
        self.assertIn("Free accounts get 300 credits once and cannot buy top-ups.", r.stderr)
        self.assertIn("https://mentionsapi.com/app/billing", r.stderr)
        self.assertIn("To run it: add --full --max-credits 1485", r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertFalse(os.path.exists(self.root))

    def test_full_dry_run_prices_every_question_for_every_brand(self):
        r = self.cli("--dry-run", "--full", *TWO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("9 MentionsAPI call(s), ~1485 credits", r.stderr)
        self.assertEqual(r.stderr.count("  - All live engines "), 9)
        for name in (PROSPECT, SUMMIT, OAKLINE):
            self.assertEqual(r.stderr.count(f"165  {name}: "), 3)
        self.assertIn("To run it: drop --dry-run and add --max-credits 1485", r.stderr)

    def test_over_the_cap_exits_3_and_names_the_flag(self):
        r = self.cli("--full", *TWO)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("over --max-credits 300. To run it, add --max-credits 1485.", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_other_sizes(self):
        r = self.cli("--dry-run", "--full", "--competitor", SUMMIT, n=2)
        self.assertIn("4 MentionsAPI call(s), ~660 credits", r.stderr)
        self.assertIn("660 credits: covered by the $5 Monthly plan (1,000 credits a month).", r.stderr)
        r = self.cli("--dry-run", "--full", *TWO, "--competitor", "Redbud Roofing Co")
        self.assertIn("12 MentionsAPI call(s), ~1980 credits", r.stderr)

    def test_one_question_and_no_competitor_is_the_whole_pitch(self):
        r = self.cli("--dry-run", n=1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Preview", r.stderr)
        self.assertIn("1 MentionsAPI call(s), ~165 credits", r.stderr)
        self.assertIn("165 credits: fits in the 300 free credits a new account gets.", r.stderr)

    def test_one_question_with_a_competitor_previews_the_prospect(self):
        r = self.cli("--dry-run", "--competitor", SUMMIT, n=1)
        self.assertIn("Preview (the default run): the question for Fernhill Roofing only, on six AI engines", r.stderr)
        self.assertIn("The full pitch (1 question, 1 competitor): 2 checks, 330 credits.", r.stderr)

    def test_limits_and_bad_input(self):
        r = self.cli("--dry-run", "-q", "which roofer in Tulsa offers the longest warranty")
        self.assertEqual(r.returncode, 1)
        self.assertIn("A pitch takes up to 3 questions; you gave 4.", r.stderr)
        r = self.cli("--dry-run", *TWO, "--competitor", "Redbud Roofing Co", "--competitor", "Fourth Roofing")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Up to 3 competitors; you gave 4.", r.stderr)
        r = run("--prospect", PROSPECT, "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Give at least one buyer question", r.stderr)
        r = run("--prospect", PROSPECT, "--questions", os.path.join(self.tmp.name, "nope.txt"), "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Can't read", r.stderr)
        r = run("--prospect", "  ", "-q", QUESTIONS[0], "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(run("-q", QUESTIONS[0]).returncode, 2)  # argparse: --prospect is required

    def test_a_mistyped_country_stops_before_anything_is_asked(self):
        r = run("--prospect", PROSPECT, "-q", QUESTIONS[0], "--out", self.root, "--dry-run", "--region", "england")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--region 'england' is not a two-letter country code", r.stderr)
        self.assertFalse(os.path.exists(self.root))
        r = run("--prospect", PROSPECT, "-q", QUESTIONS[0], "--out", self.root, "--dry-run", "--region", " GB ")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_competitor_given_twice_or_equal_to_the_prospect_is_asked_once(self):
        r = self.cli("--dry-run", "--full", "--competitor", SUMMIT, "--competitor", "summit ridge roofing",
                     "--competitor", "FERNHILL ROOFING", n=1)
        self.assertIn("2 MentionsAPI call(s), ~330 credits", r.stderr)

    def test_questions_can_come_from_a_file_and_a_question_naming_the_prospect_is_noted(self):
        path = os.path.join(self.tmp.name, "questions.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# Fernhill\n- " + QUESTIONS[0] + "\n\n2. is Fernhill Roofing any good for hail damage\n")
        r = run("--prospect", PROSPECT, "--questions", path, "--dry-run", "--full")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2 MentionsAPI call(s), ~330 credits", r.stderr)
        self.assertIn("Note: question 2 names the brand", r.stderr)


class TestPreview(PitchCase):
    def test_preview_asks_question_one_for_the_prospect_and_writes_the_real_page(self):
        api = self.api(balance=300)
        code, out, err = self.go(api, "--agency", "Brightside Search", *TWO)
        self.assertEqual(code, 0, err)
        self.assertEqual(api.asked(), [(QUESTIONS[0], PROSPECT, "all_live")])
        self.assertEqual(api.balance, 135)
        d = self.data()
        self.assertTrue(d["preview"])
        self.assertEqual((d["questions_asked"], d["questions_total"], len(d["brands"])), (1, 3, 1))
        md = self.read("pitch.md")
        self.assertIn("> **Preview: question 1 of 3, Fernhill Roofing only. The full pitch covers all 3 questions "
                      "and adds the head-to-head with Summit Ridge Roofing and Oakline Exteriors.**", md)
        self.assertIn("**Fernhill Roofing is named in 1 of 6 AI answers.**", md)
        self.assertIn("| Fernhill Roofing | 1 of 6 answers | 0/1 | 0/1 | 1/1 | 0/1 | 0/1 | 0/1 |", md)
        self.assertIn("## Where Fernhill Roofing is missing", md)
        self.assertIn("## Method and limits", md)
        page = self.read("pitch.html")
        fakeapi.check_html(self, page)
        self.assertIn("Preview: question 1 of 3, Fernhill Roofing only.", page)
        for name in ("pitch.md", "pitch.html", "pitch.json"):
            self.assertTrue(os.path.exists(os.path.join(self.root, "2026-12-23", name)), name)
        self.assertEqual(out.strip(), os.path.join(self.root, "2026-12-23", "pitch.md"))
        self.assertIn("Fernhill Roofing is named in 1 of 6 AI answers (preview: question 1 of 3, Fernhill Roofing "
                      "only).", err)
        self.assertIn("The full pitch (3 questions, 2 competitors): 9 checks, 1,485 credits.", err)
        self.assertIn("(165 credits), so 1,320 are still to be charged.", err)
        self.assertIn("To run it: add --full --max-credits 1485", err)

    def test_the_full_run_after_the_preview_reuses_its_check(self):
        api = self.api(balance=3000)
        self.go(api, *TWO)
        code, _, err = self.go(api, *(TWO + FULL))
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 9)
        self.assertIn("Credits charged this run: 1292.", err)  # 8 new checks; one engine failed in one of them
        self.assertFalse(self.data()["preview"])

    def test_preview_notes(self):
        self.assertEqual(pitch.preview_note("Acme", 1, ["Bolt"]),
                         "Preview, Acme only. The full pitch adds the head-to-head with Bolt.")
        self.assertEqual(pitch.preview_note("Acme", 2, []),
                         "Preview: question 1 of 2, Acme only. The full pitch covers both questions.")


class TestFullPitch(PitchCase):
    def setUp(self):
        super().setUp()
        self.api_used = self.api(balance=2000)
        self.code, self.out, self.err = self.go(self.api_used, "--agency", "Brightside Search", *(TWO + FULL))
        self.assertEqual(self.code, 0, self.err)
        self.md, self.page, self.d = self.read("pitch.md"), self.read("pitch.html"), self.data()

    def test_the_gap_is_the_headline(self):
        self.assertIn("**Fernhill Roofing is named in 4 of 18 AI answers; Summit Ridge Roofing in 13.**", self.md)
        self.assertIn("3 questions, each asked once on six AI engines for each brand. Oakline Exteriors is named "
                      "in 8 of 17.", self.md)
        self.assertEqual(self.d["headline"]["text"],
                         "Fernhill Roofing is named in 4 of 18 AI answers; Summit Ridge Roofing in 13.")
        self.assertIn("Fernhill Roofing is named in 4 of 18 AI answers; Summit Ridge Roofing in 13.", self.err)
        self.assertIn("Fernhill Roofing is named in <b>4 of 18</b> AI answers; Summit Ridge Roofing in 13.", self.page)
        self.assertLess(self.md.index("## Headline"), self.md.index("## Engine by engine"))

    def test_engine_by_engine_head_to_head(self):
        for row in ("| Fernhill Roofing | 4 of 18 answers | 1/3 | 1/3 | 1/3 | 0/3 | 1/3 | 0/3 |",
                    "| Summit Ridge Roofing | 13 of 18 answers | 3/3 | 3/3 | 2/3 | 1/3 | 2/3 | 2/3 |",
                    "| Oakline Exteriors | 8 of 17 answers | 3/3 | 2/3 | 1/3 | 1/3 | 1/3 | 0/2 |"):
            self.assertIn(row, self.md)
        self.assertEqual([(b["name"], b["role"], b["headline"]["named"], b["headline"]["answered"])
                          for b in self.d["brands"]],
                         [(PROSPECT, "prospect", 4, 18), (SUMMIT, "competitor", 13, 18), (OAKLINE, "competitor", 8, 17)])

    def test_an_engine_that_failed_is_not_a_no(self):
        oak = self.d["brands"][2]
        self.assertEqual((oak["headline"]["failed"], oak["engines"]["bing_copilot"]["answered"]), (1, 2))
        self.assertIn("| who is the best roofer for storm damage repair in Tulsa | 1 of 6 | 6 of 6 | 2 of 5 |", self.md)
        self.assertNotIn("8 of 18", self.md)

    def test_where_the_prospect_is_missing_and_who_is_named_there(self):
        self.assertIn("- \"who is the best roofer for storm damage repair in Tulsa\": not named by ChatGPT, Gemini, "
                      "Google AI Overview, Google AI Mode or Microsoft Copilot. ChatGPT named Oakline Exteriors, "
                      "Redbud Roofing Co and Summit Ridge Roofing there.", self.md)
        self.assertIn("- \"roofing company in Tulsa that handles insurance claims\": not named by Perplexity, "
                      "Google AI Overview or Microsoft Copilot.", self.md)
        self.assertIn("- \"how much does a new roof cost in Tulsa and who should I call\": not named by any of the "
                      "6 engines that answered. ChatGPT named Oakline Exteriors and Summit Ridge Roofing there.", self.md)
        q1 = self.d["questions"][0]
        self.assertEqual(q1["missing_on"], ["ChatGPT", "Gemini", "Google AI Overview", "Google AI Mode",
                                            "Microsoft Copilot"])
        self.assertEqual(q1["named_there"], {"engines": ["ChatGPT"],
                                             "brands": [OAKLINE, "Redbud Roofing Co", SUMMIT]})
        # On question 2 ChatGPT did name the prospect, so nobody is "named there".
        self.assertEqual(self.d["questions"][1]["named_there"], {"engines": [], "brands": []})

    def test_pages_behind_the_answers(self):
        self.assertIn("Fernhill Roofing's own site (fernhillroofing.example) is cited in 2 of the 18 answers that "
                      "showed sources.", self.md)
        self.assertIn("1. [What a new roof costs in Tulsa (2026)](https://roofcostcalculator.example/tulsa) "
                      "(6 answers)", self.md)
        s = self.d["sources"]
        self.assertEqual((s["own_site_answers"], s["answers_with_sources"]), (2, 18))
        self.assertEqual(s["pages"][0], {"url": "https://roofcostcalculator.example/tulsa",
                                         "title": "What a new roof costs in Tulsa (2026)",
                                         "domain": "roofcostcalculator.example", "answers": 6})
        self.assertEqual(len(s["pages"]), 5)
        self.assertNotIn("fernhillroofing.example", json.dumps(s["pages"]))

    def test_only_the_question_and_the_brand_are_sent(self):
        self.assertEqual(len(self.api_used.posts), 9)
        for p in self.api_used.posts:
            self.assertEqual(set(p), {"query", "brand", "mode", "region", "include"})
            self.assertEqual((p["mode"], p["region"]), ("all_live", "us"))
        sent = json.dumps(self.api_used.posts)
        self.assertNotIn("fernhillroofing.example", sent)
        self.assertNotIn("Brightside", sent)

    def test_the_page_is_white_label_and_ends_with_the_method_note(self):
        for text in (self.md, self.page):
            self.assertNotIn("mentionsapi", text.lower())
            self.assertNotIn("skill", text.lower())
        self.assertIn("Prepared by Brightside Search · 2026-12-23 · Region US", self.md)
        last = self.md.strip().split("## ")[-1]
        self.assertTrue(last.startswith("Method and limits"))
        self.assertIn("Asked on 2026-12-23, region US.", last)
        self.assertIn("separately for each brand", last)
        self.assertIn("It is not a forecast and it promises no result.", last)
        self.assertIn("never counted as \"not named\"", last)
        self.assertIn("Not measured:", last)
        self.assertEqual(self.d["data_source"], "MentionsAPI")

    def test_nothing_on_the_page_promises_a_result(self):
        for text in (self.md.lower(), self.page.lower()):
            for word in ("guarantee", "we will", "will rank", "will be named", "will improve"):
                self.assertNotIn(word, text)

    def test_html_is_one_self_contained_page(self):
        c = fakeapi.check_html(self, self.page)
        self.assertIn("style", c.tags)
        self.assertEqual(len(c.hrefs), 5)  # the five cited pages, nothing else
        self.assertIn("@media print", self.page)
        self.assertEqual(self.d["checks"], {"planned": 9, "not_run": 0, "running": 0})
        self.assertTrue(self.d["complete"])


class TestWording(PitchCase):
    def test_different_denominators_are_both_shown(self):
        code, _, err = self.go(self.api(), "--competitor", OAKLINE, "--full", "--max-credits", "990")
        self.assertEqual(code, 0, err)
        self.assertIn("**Fernhill Roofing is named in 4 of 18 AI answers; Oakline Exteriors in 8 of 17.**",
                      self.read("pitch.md"))

    def test_an_engine_with_no_ai_answer_is_kept_out_of_the_total(self):
        def no_overview(body):
            if body["brand"] == PROSPECT and body["query"] == QUESTIONS[2]:
                body["providers"]["ai_overview"].update(surface_present=False, mentioned=False, citations=[])
            return body
        code, _, err = self.go(self.api(change=no_overview), *(TWO + FULL))
        self.assertEqual(code, 0, err)
        md = self.read("pitch.md")
        self.assertIn("**Fernhill Roofing is named in 4 of 17 AI answers; Summit Ridge Roofing in 13 of 18.**", md)
        self.assertIn("Not in Fernhill Roofing's total: 1 showed no AI answer for the question.", md)
        self.assertIn("| Fernhill Roofing | 4 of 17 answers | 1/3 | 1/3 | 1/3 | 0/2 | 1/3 | 0/3 |", md)
        self.assertIn("not named by any of the 5 engines that answered", md)

    def test_a_prospect_named_everywhere(self):
        code, _, err = self.go(self.api(), prospect=SUMMIT, n=1, domain="")
        self.assertEqual(code, 0, err)
        md = self.read("pitch.md")
        self.assertIn("**Summit Ridge Roofing is named in 6 of 6 AI answers.**", md)
        self.assertIn("Summit Ridge Roofing was named by every engine that answered, on every question asked.", md)
        self.assertIn("No site was given for the prospect, so whether the answers cite it was not checked.", md)
        self.assertNotIn("Most-cited pages", md)
        self.assertNotIn("Preview", md)
        fakeapi.check_html(self, self.read("pitch.html"))

    def test_a_new_day_is_a_new_pitch(self):
        api = self.api()
        self.go(api, n=1, date="2026-12-23")
        self.go(api, n=1, date="2026-12-24")
        self.assertEqual(len(api.posts), 2)
        self.assertTrue(os.path.exists(os.path.join(self.root, "2026-12-24", "pitch.html")))


class TestStops(PitchCase):
    def test_out_of_credits_keeps_what_was_captured_then_finishes_after_a_top_up(self):
        api = self.api(balance=500)  # pays for the three checks of question 1, not for the rest
        code, _, err = self.go(api, *(TWO + FULL))
        self.assertEqual(code, 0, err)
        self.assertIn("Out of MentionsAPI credits (33 left, 165 needed).", err)
        self.assertIn("The account ran out of credits part-way.", err)
        self.assertEqual(api.balance, 33)
        d = self.data()
        self.assertFalse(d["complete"])
        self.assertEqual(d["checks"], {"planned": 9, "not_run": 6, "running": 0})
        md = self.read("pitch.md")
        self.assertIn("> This page is incomplete: of 9 checks, 6 checks were not run. Run the same command again "
                      "to fill them in.", md)
        self.assertIn("**Fernhill Roofing is named in 1 of 6 AI answers; Summit Ridge Roofing in 6.**", md)
        self.assertIn("| roofing company in Tulsa that handles insurance claims | not run | not run | not run |", md)
        self.assertNotIn("mentionsapi", md.lower())

        api.balance = 2000
        code, _, err = self.go(api, *(TWO + FULL))
        self.assertEqual(code, 0, err)
        self.assertEqual(api.balance, 2000 - 6 * 165)
        self.assertTrue(self.data()["complete"])
        self.assertIn("named in 4 of 18 AI answers; Summit Ridge Roofing in 13", self.read("pitch.md"))

    def test_nothing_captured_for_the_prospect_writes_no_pitch(self):
        code, out, err = self.go(self.api(balance=100), *TWO)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("No answer was captured for Fernhill Roofing, so no pitch was written.", err)
        self.assertFalse(os.path.exists(os.path.join(self.root, "2026-12-23", "pitch.md")))

    def test_everything_typed_by_the_user_is_escaped(self):
        nasty, rival = "<b>Bold</b> & Sons Roofing", "Evil<script>alert(1)</script>Co"
        question = "best <i>roofer</i> | for \"storm\" & hail repair in Tulsa"
        mine, theirs = fx("fernhill_q1.json"), fx("summit_q1.json")
        mine.update(query=question, brand=nasty)
        theirs.update(query=question, brand=rival)
        mine["providers"]["chatgpt"]["brand_entities"] = [{"name": "<img src=x onerror=alert(2)>"}]
        mine["providers"]["gemini"]["citations"] = [
            {"url": "javascript:alert(4)", "title": "bad link"},
            {"url": "https://ok.example/a?b=1&c=2", "title": "<u>Title</u> & more"}]
        code, _, err = self.go(fakeapi.FakeAPI([mine, theirs]), "-q", question, "--competitor", rival,
                               "--agency", "A<script>alert(3)</script>B", "--full", "--max-credits", "330",
                               prospect=nasty, n=0)
        self.assertEqual(code, 0, err)
        page = self.read("pitch.html")
        c = fakeapi.check_html(self, page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("<img", page.lower())
        self.assertNotIn("<b>Bold", page)
        self.assertNotIn("javascript:", page)
        self.assertIn("&lt;b&gt;Bold&lt;/b&gt; &amp; Sons Roofing", page)
        self.assertIn("Evil&lt;script&gt;alert(1)&lt;/script&gt;Co", page)
        self.assertIn("A&lt;script&gt;alert(3)&lt;/script&gt;B", page)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", page)
        self.assertIn("&lt;u&gt;Title&lt;/u&gt; &amp; more", page)
        self.assertIn("https://ok.example/a?b=1&c=2", c.hrefs)
        md = self.read("pitch.md")
        self.assertNotIn("<script", md)
        self.assertNotIn("javascript:", md)
        self.assertIn("best &lt;i&gt;roofer&lt;/i&gt; \\| for \"storm\" & hail repair in Tulsa", md)
        for line in md.splitlines():  # a pipe typed by the user never adds a table column
            if line.startswith("| best &lt;i&gt;roofer"):
                self.assertEqual(len(line.replace("\\|", "").split("|")), 5)


if __name__ == "__main__":
    unittest.main()
