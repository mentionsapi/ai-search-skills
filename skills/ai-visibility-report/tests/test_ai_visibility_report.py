"""Offline tests for ai-visibility-report. Run from the repo root:
python3 tools/run_tests.py ai-visibility-report

Nothing reaches the network: the API is replaced by tests/fakeapi.py and answers come from the
constructed fixtures in tests/fixtures (fictional brands).
"""
import copy
import csv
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
import report  # noqa: E402

BRAND = "Larkfield CRM"
DOMAIN = "larkfieldcrm.example"
QUESTIONS = [
    "best crm for a ten person sales team",
    "which crm is easiest to set up for a small agency",
    "crm with built in invoicing for freelancers",
    "affordable crm with email automation for startups",
    "what crm do real estate teams use for follow ups",
]
BRAND_FIXTURES = ["q1_full.json", "q2_partial.json", "q3_no_overview.json", "q4_strong.json", "q5_weak.json"]
ALL_FIXTURES = BRAND_FIXTURES + ["q1_grok.json"] + [f"pinewell_q{i}.json" for i in range(1, 6)]


def fx(name):
    return fakeapi.fixture(FIX, name)


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    return env


def run(*args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "report.py")] + list(args),
                          capture_output=True, text=True, env=clean_env(), timeout=60)


class ReportCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "larkfield")
        self.qfile = os.path.join(self.tmp.name, "questions.txt")
        with open(self.qfile, "w", encoding="utf-8") as f:
            f.write("# buyer questions\n\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(QUESTIONS, 1)) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def api(self, names=ALL_FIXTURES, balance=None, change=None):
        bodies = [fx(n) for n in names]
        if change:
            bodies = [change(copy.deepcopy(b)) for b in bodies]
        return fakeapi.FakeAPI(bodies, balance=balance)

    def go(self, api, *extra, date="2026-12-23", questions=True, brand=BRAND, key="lvk_test_not_a_real_key"):
        argv = ["--brand", brand, "--out", self.root] + (["--questions", self.qfile] if questions else [])
        with fakeapi.offline(m, api, key=key), mock.patch.object(a, "today", lambda: date):
            return fakeapi.run_main(report.main, argv + list(extra))

    def read(self, name, date="2026-12-23"):
        with open(os.path.join(self.root, date, name), encoding="utf-8") as f:
            return f.read()

    def data(self, date="2026-12-23"):
        return json.loads(self.read("report.json", date))


class TestCommandLine(ReportCase):
    def test_no_key_exits_2_with_tagged_signup_link(self):
        r = run("--brand", BRAND, "--questions", self.qfile, "--out", self.root)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("mentionsapi.com/signup", r.stderr)
        self.assertIn("utm_campaign=ai-visibility-report", r.stderr)
        self.assertIn("export MENTIONSAPI_KEY", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_default_dry_run_is_a_one_check_preview_with_the_full_cost(self):
        r = run("--brand", BRAND, "--questions", self.qfile, "--out", self.root, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Preview (the default run): question 1 of 5", r.stderr)
        self.assertIn("1 MentionsAPI call(s), ~165 credits", r.stderr)
        self.assertIn("Dry run: nothing spent.", r.stderr)
        self.assertIn("The full report (5 questions): 5 checks, 825 credits.", r.stderr)
        self.assertIn("825 credits: covered by the $5 Monthly plan (1,000 credits a month).", r.stderr)
        self.assertIn("Free accounts get 300 credits once and cannot buy top-ups.", r.stderr)
        self.assertIn("https://mentionsapi.com/app/billing", r.stderr)
        self.assertIn("To run it: add --full --max-credits 825", r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertFalse(os.path.exists(self.root))

    def test_full_dry_run_prices_every_question(self):
        r = run("--brand", BRAND, "--questions", self.qfile, "--out", self.root, "--full", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("5 MentionsAPI call(s), ~825 credits", r.stderr)
        self.assertEqual(r.stderr.count("All live engines"), 5)
        self.assertIn("To run it: drop --dry-run and add --max-credits 825", r.stderr)
        self.assertNotIn("Preview", r.stderr)

    def test_ten_questions_cost_1650_and_need_a_top_up(self):
        ten = [f"-q=which crm should a team of {n} people choose this year" for n in range(2, 12)]
        r = run("--brand", BRAND, "--out", self.root, "--full", "--dry-run", *ten)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("10 MentionsAPI call(s), ~1650 credits", r.stderr)
        self.assertIn("1,650 credits: the $5 Monthly plan (1,000 credits a month) plus 1 top-up pack of 1,000 "
                      "credits at $4 ($9 in all), or the $54 Annual plan (12,000 credits up front).", r.stderr)

    def test_grok_and_competitors_are_priced_per_question(self):
        r = run("--brand", BRAND, "--questions", self.qfile, "--out", self.root, "--full", "--dry-run",
                "--with-grok", "--competitor", "Pinewell", "--competitor", "Harborline CRM")
        # 5 questions x (165 + 35 for Grok + 2 competitors x 165) = 20 checks, 2,650 credits
        self.assertIn("20 MentionsAPI call(s), ~2650 credits", r.stderr)
        self.assertEqual(r.stderr.count("  - Grok "), 5)
        self.assertEqual(r.stderr.count("  - All live engines "), 15)
        self.assertIn("plus 2 top-up packs of 1,000 credits at $4 each ($13 in all)", r.stderr)

    def test_over_the_cap_exits_3_and_names_the_flag(self):
        r = run("--brand", BRAND, "--questions", self.qfile, "--out", self.root, "--full")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("over --max-credits 300. To run it, add --max-credits 825.", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_bad_input_exits_1(self):
        self.assertEqual(run("--brand", BRAND, "--out", self.root).returncode, 1)
        many = [f"-q=buyer question number {n} about choosing a crm" for n in range(26)]
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", *many)
        self.assertEqual(r.returncode, 1)
        self.assertIn("up to 25 questions; you gave 26", r.stderr)
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", "-q", "crm " * 130)
        self.assertEqual(r.returncode, 1)
        self.assertIn("the limit is 480", r.stderr)
        r = run("--brand", BRAND, "--questions", os.path.join(self.tmp.name, "missing.txt"), "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Can't read", r.stderr)

    def test_a_mistyped_country_stops_before_anything_is_asked(self):
        q = ["-q", "which crm is best for a ten person sales team"]
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", *q, "--region", "england")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--region 'england' is not a two-letter country code", r.stderr)
        self.assertFalse(os.path.exists(self.root))
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", *q, "--region", " GB ")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_question_that_names_the_brand_gets_a_note(self):
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", "-q", "is Larkfield CRM good for small teams")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Note: question 1 names the brand", r.stderr)

    def test_one_question_is_the_whole_report_not_a_preview(self):
        r = run("--brand", BRAND, "--out", self.root, "--dry-run", "-q", QUESTIONS[0])
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Preview", r.stderr)
        self.assertIn("165 credits: fits in the 300 free credits a new account gets.", r.stderr)


class TestPreview(ReportCase):
    def test_preview_runs_one_check_and_writes_the_real_files(self):
        api = self.api(balance=300)
        code, out, err = self.go(api, "--domain", DOMAIN)
        self.assertEqual(code, 0, err)
        self.assertEqual(api.asked(), [(QUESTIONS[0], BRAND, "all_live")])
        self.assertEqual(api.balance, 135)
        d = self.data()
        self.assertTrue(d["preview"])
        self.assertEqual((d["questions_asked"], d["questions_total"]), (1, 5))
        self.assertEqual((d["headline"]["named"], d["headline"]["answered"]), (4, 6))
        md = self.read("report.md")
        self.assertIn("> **Preview: question 1 of 5. The full report covers all 5 questions.**", md)
        self.assertIn("**Larkfield CRM was named in 4 of 6 AI answers.**", md)
        self.assertNotIn("%", md.split("## Engine by engine")[0])  # six answers: counts, no percentage
        self.assertIn("## Method and limits", md)
        page = self.read("report.html")
        self.assertIn("Preview: question 1 of 5. The full report covers all 5 questions.", page)
        fakeapi.check_html(self, page)
        for name in ("report.md", "report.html", "report.json", "report.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.root, "2026-12-23", name)), name)
        self.assertEqual(out.strip(), os.path.join(self.root, "2026-12-23", "report.md"))
        self.assertIn("named in 4 of 6 AI answers (preview: question 1 of 5)", err)
        self.assertIn("The full report (5 questions): 5 checks, 825 credits.", err)
        self.assertIn("(165 credits), so 660 are still to be charged.", err)
        self.assertIn("660 credits: covered by the $5 Monthly plan (1,000 credits a month).", err)
        self.assertIn("To run it: add --full --max-credits 825", err)

    def test_full_run_after_the_preview_reuses_its_check(self):
        api = self.api(balance=1000)
        self.go(api)
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 5)  # 1 for the preview + 4 new
        self.assertIn("1 of these already has a saved result in this folder and won't be charged again", err)
        self.assertIn("Credits charged this run: 605.", err)
        self.assertFalse(self.data()["preview"])

    def test_preview_says_what_the_full_report_adds(self):
        api = self.api()
        code, _, err = self.go(api, "--with-grok", "--competitor", "Pinewell")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 1)
        self.assertIn("The full report covers all 5 questions and adds Grok and the head-to-head with Pinewell.",
                      self.read("report.md"))
        self.assertIn("The full report (5 questions, with Grok, 1 competitor): 15 checks, 1,825 credits.", err)
        self.assertNotIn("## Head to head", self.read("report.md"))


class TestFullReport(ReportCase):
    def setUp(self):
        super().setUp()
        self.api_used = self.api(BRAND_FIXTURES, balance=1000)
        self.code, self.out, self.err = self.go(self.api_used, "--domain", DOMAIN, "--agency", "Brightside Search",
                                                "--client", "Larkfield Software Ltd", "--full", "--max-credits", "825")
        self.assertEqual(self.code, 0, self.err)
        self.md, self.page, self.d = self.read("report.md"), self.read("report.html"), self.data()

    def test_headline_counts_only_engines_that_answered(self):
        self.assertEqual(len(self.api_used.posts), 5)
        t = self.d["headline"]
        self.assertEqual((t["named"], t["answered"], t["failed"], t["no_answer"]), (12, 27, 2, 1))
        self.assertIn("**Larkfield CRM was named in 12 of 27 AI answers (44%).**", self.md)
        self.assertIn("5 questions, each asked once on 6 AI engines. 27 answers were captured. Not in the totals: "
                      "2 could not be captured and 1 showed no AI answer for the question.", self.md)
        self.assertIn("named in 12 of 27 AI answers.", self.err)

    def test_engine_scoreboard(self):
        board = {e["id"]: e for e in self.d["scoreboard"]}
        self.assertEqual([(board[s]["named"], board[s]["answered"]) for s in
                          ("chatgpt", "gemini", "perplexity", "ai_overview", "ai_mode", "bing_copilot")],
                         [(3, 5), (3, 5), (2, 5), (1, 3), (2, 5), (1, 4)])
        self.assertEqual(board["chatgpt"]["typical_position"], 2)
        self.assertEqual(board["perplexity"]["typical_position"], 4.5)
        self.assertIn("| Google AI Overview | 1 of 3 questions | 1 | 1 no answer captured, 1 no AI answer shown |", self.md)
        self.assertIn("| Microsoft Copilot | 1 of 4 questions | 2 | 1 no answer captured |", self.md)

    def test_a_failed_engine_is_no_answer_captured_never_not_named(self):
        row = self.d["questions"][1]
        self.assertEqual(row["cells"]["ai_overview"]["state"], "failed")
        self.assertEqual(row["cells"]["bing_copilot"]["state"], "failed")
        self.assertEqual((row["named"], row["answered"]), (2, 4))
        self.assertIn("| which crm is easiest to set up for a small agency | #1 | not named | #4 | "
                      "no answer captured | not named | no answer captured | 2 of 4 |", self.md)
        self.assertIn("No answer captured", self.page)

    def test_no_ai_answer_shown_is_reported_separately(self):
        row = self.d["questions"][2]
        self.assertEqual(row["cells"]["ai_overview"]["state"], "no_answer")
        self.assertEqual((row["named"], row["answered"], row["no_answer"]), (0, 5, 1))
        self.assertIn("| crm with built in invoicing for freelancers | not named | not named | not named | "
                      "no AI answer shown | not named | not named | 0 of 5 |", self.md)

    def test_other_brands_come_from_chatgpt_alone_and_leave_the_client_out(self):
        # ChatGPT is the only live engine that lists the brands an answer names.
        brands = {b["name"]: b["answers"] for b in self.d["other_brands"]["brands"]}
        self.assertEqual(self.d["other_brands"]["answers"], 5)
        self.assertEqual(brands["Pinewell"], 5)
        self.assertEqual(brands["Harborline CRM"], 3)
        self.assertNotIn("Larkfield CRM", brands)
        self.assertIn("## Other brands named (ChatGPT)", self.md)
        self.assertIn("| Pinewell | 5 of 5 |", self.md)
        self.assertNotIn("ChatGPT and Gemini", self.md + self.page)

    def test_sources_and_own_site(self):
        s = self.d["sources"]
        self.assertEqual(s["own_site_answers"], 4)
        self.assertNotIn(DOMAIN, [x["domain"] for x in s["sites"]])
        self.assertEqual(s["sites"][0], {"domain": "smallbizsoftware.example", "answers": 7})
        self.assertIn("Larkfield CRM's own site (larkfieldcrm.example) was cited in 4 of the 27 answers that "
                      "showed sources.", self.md)

    def test_where_to_act(self):
        act = self.d["act"]
        self.assertEqual([x["question"] for x in act["no_presence"]], [QUESTIONS[2]])
        self.assertIn("\"crm with built in invoicing for freelancers\": none of the 5 engines that answered "
                      "named Larkfield CRM.", self.md)
        self.assertEqual(act["pages"][0]["url"], "https://pinewell.example/crm-for-small-teams")
        self.assertEqual(act["pages"][0]["answers"], 6)
        self.assertTrue(all(DOMAIN not in p["url"] for p in act["pages"]))
        self.assertIn("Nothing here guarantees a change in what the engines say.", self.md)

    def test_client_files_are_white_label_and_end_with_the_method_note(self):
        for text in (self.md, self.page, self.read("report.csv")):
            self.assertNotIn("mentionsapi", text.lower())
            self.assertNotIn("skill", text.lower())
        self.assertIn("# AI visibility report: Larkfield Software Ltd", self.md)
        self.assertIn("Prepared by Brightside Search · 2026-12-23 · Region US", self.md)
        self.assertIn("Prepared by Brightside Search", self.page)
        last = self.md.strip().split("## ")[-1]
        self.assertTrue(last.startswith("Method and limits"))
        self.assertIn("Asked on 2026-12-23, region US. Each question was put once to ChatGPT, Gemini, Perplexity, "
                      "Google AI Overview, Google AI Mode and Microsoft Copilot.", last)
        self.assertIn("One sample per engine.", last)
        self.assertIn("Not measured:", last)
        self.assertEqual(self.d["tool"], "ai-visibility-report")  # the json may say where it came from
        self.assertEqual(self.d["data_source"], "MentionsAPI")

    def test_html_is_one_self_contained_page(self):
        c = fakeapi.check_html(self, self.page)
        self.assertIn("style", c.tags)
        self.assertIn("@media print", self.page)
        self.assertIn("<span class=\"c named\">#2</span>", self.page)
        self.assertIn("<span class=\"c absent\">Not named</span>", self.page)
        self.assertIn("<span class=\"c none\">No AI answer shown</span>", self.page)
        self.assertTrue(all(h.startswith("https://") for h in c.hrefs))

    def test_csv_has_one_row_per_question_and_engine(self):
        rows = list(csv.DictReader(self.read("report.csv").splitlines()))
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[0], {"brand": BRAND, "question": QUESTIONS[0], "engine": "ChatGPT", "status": "named",
                                   "position": "2", "excerpt": rows[0]["excerpt"], "sources_cited": "2",
                                   "own_site_cited": "no"})
        status = [r["status"] for r in rows]
        self.assertEqual(status.count("no_answer_captured"), 2)
        self.assertEqual(status.count("no_ai_answer_shown"), 1)
        self.assertEqual(status.count("named"), 12)
        self.assertEqual([r["own_site_cited"] for r in rows].count("yes"), 4)

    def test_raw_responses_are_kept_next_to_the_report(self):
        raw = json.loads(self.read("mentionsapi_raw.json"))
        self.assertEqual(len(raw), 5)


class TestExtras(ReportCase):
    def test_head_to_head_and_grok(self):
        api = self.api()
        code, _, err = self.go(api, "--full", "--max-credits", "400", "--with-grok", "--competitor", "Pinewell",
                               "-q", QUESTIONS[0], questions=False)
        self.assertEqual(code, 0, err)
        self.assertEqual(api.asked(), [(QUESTIONS[0], BRAND, "all_live"), (QUESTIONS[0], BRAND, "grok_live"),
                                       (QUESTIONS[0], "Pinewell", "all_live")])
        d = self.data()
        self.assertEqual([e["label"] for e in d["engines"]][-1], "Grok")
        self.assertEqual(d["questions"][0]["cells"]["grok"]["state"], "named")
        self.assertEqual((d["headline"]["named"], d["headline"]["answered"]), (5, 7))
        self.assertEqual((d["head_to_head"]["headline"]["named"], d["head_to_head"]["headline"]["answered"]), (4, 6))
        self.assertEqual(d["competitors"][0]["name"], "Pinewell")
        self.assertEqual((d["competitors"][0]["headline"]["named"], d["competitors"][0]["headline"]["answered"]), (6, 6))
        md = self.read("report.md")
        self.assertIn("## Head to head", md)
        self.assertIn("| Larkfield CRM | 4 of 6 answers | 1/1 | 1/1 | 0/1 | 1/1 | 1/1 | 0/1 |", md)
        self.assertIn("| Pinewell | 6 of 6 answers | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |", md)
        self.assertIn("Each competitor was checked in its own run of the same questions", md)
        self.assertIn("Google AI Mode, Microsoft Copilot and Grok.", md)
        rows = list(csv.DictReader(self.read("report.csv").splitlines()))
        self.assertEqual(len(rows), 7 + 6)
        self.assertEqual({r["brand"] for r in rows}, {BRAND, "Pinewell"})
        fakeapi.check_html(self, self.read("report.html"))

    def test_five_questions_against_a_competitor(self):
        api = self.api(balance=2000)
        code, _, err = self.go(api, "--full", "--max-credits", "1650", "--competitor", "Pinewell")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 10)
        self.assertIn("| Larkfield CRM | 12 of 27 answers | 3/5 | 3/5 | 2/5 | 1/3 | 2/5 | 1/4 |", self.read("report.md"))
        self.assertIn("| Pinewell | 21 of 28 answers |", self.read("report.md"))

    def test_out_of_credits_keeps_what_was_captured(self):
        api = self.api(BRAND_FIXTURES, balance=400)  # pays for two checks, not the third
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertIn("Out of MentionsAPI credits (125 left, 165 needed).", err)
        self.assertIn("The account ran out of credits part-way.", err)
        d = self.data()
        self.assertFalse(d["complete"])
        self.assertEqual((d["headline"]["named"], d["headline"]["answered"], d["headline"]["not_run"]), (6, 10, 18))
        self.assertEqual({c["state"] for c in d["questions"][2]["cells"].values()}, {"not_run"})
        md = self.read("report.md")
        self.assertIn("This report is incomplete: 18 engine answers were not run.", md)
        self.assertIn("| crm with built in invoicing for freelancers | not run | not run | not run | not run | "
                      "not run | not run | - |", md)
        self.assertEqual(d["act"]["no_presence"], [])  # a question that was not run is not a blind spot
        self.assertNotIn("mentionsapi", md.lower())

        # After a top-up the same command only runs what is missing.
        api.balance = 1000
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 6)  # 3 from the first run (one refused) + 3 now
        self.assertTrue(self.data()["complete"])
        self.assertEqual(self.data()["headline"]["answered"], 27)

    def test_nothing_captured_writes_no_report(self):
        api = self.api(balance=100)
        code, out, err = self.go(api)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("Out of MentionsAPI credits (100 left, 165 needed).", err)
        self.assertIn("No answer was captured, so no report was written.", err)
        self.assertFalse(os.path.exists(os.path.join(self.root, "2026-12-23", "report.md")))

    def test_previous_report_comparison(self):
        def earlier(body):  # last month: ChatGPT and Google AI Mode did not name the brand on question 1,
            if body["query"] == QUESTIONS[0]:  # and Perplexity did
                for slot in ("chatgpt", "ai_mode"):
                    body["providers"][slot].update(mentioned=False, rank=None, context="")
                body["providers"]["perplexity"].update(mentioned=True, rank=5, context="Larkfield CRM is an option.")
            return body
        code, _, err = self.go(self.api(BRAND_FIXTURES, change=earlier), "--full", "--max-credits", "825",
                               date="2026-11-24")
        self.assertEqual(code, 0, err)
        self.assertIsNone(self.data("2026-11-24")["changes"])
        self.assertNotIn("What changed", self.read("report.md", "2026-11-24"))

        code, _, err = self.go(self.api(BRAND_FIXTURES), "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        ch = self.data()["changes"]
        self.assertEqual(ch["previous_date"], "2026-11-24")
        self.assertEqual((ch["comparable"], ch["named_now"], ch["named_then"]), (27, 12, 11))
        self.assertEqual(ch["gained"], [{"question": QUESTIONS[0], "engine": "ChatGPT"},
                                        {"question": QUESTIONS[0], "engine": "Google AI Mode"}])
        self.assertEqual(ch["lost"], [{"question": QUESTIONS[0], "engine": "Perplexity"}])
        md = self.read("report.md")
        self.assertIn("## What changed since 2026-11-24", md)
        self.assertIn("On the 27 answers both reports captured, Larkfield CRM is named in 12, up from 11 on "
                      "2026-11-24.", md)
        self.assertIn("Now named:\n\n- ChatGPT, \"best crm for a ten person sales team\"", md)
        self.assertIn("No longer named:\n\n- Perplexity, \"best crm for a ten person sales team\"", md)
        self.assertIn("What changed since 2026-11-24", self.read("report.html"))

    def test_previous_can_be_named_and_another_brand_is_ignored(self):
        self.go(self.api(BRAND_FIXTURES), "--full", "--max-credits", "825", date="2026-11-24")
        old = os.path.join(self.root, "2026-11-24", "report.json")
        other = os.path.join(self.tmp.name, "elsewhere")
        with fakeapi.offline(m, self.api(BRAND_FIXTURES)), mock.patch.object(a, "today", lambda: "2026-12-23"):
            code, _, err = fakeapi.run_main(report.main, ["--brand", BRAND, "--questions", self.qfile, "--out", other,
                                                          "--full", "--max-credits", "825", "--previous", old])
        self.assertEqual(code, 0, err)
        with open(os.path.join(other, "2026-12-23", "report.md"), encoding="utf-8") as f:
            self.assertIn("is named in 12, the same as 12 on 2026-11-24.", f.read())

        with open(old, encoding="utf-8") as f:
            prev = json.load(f)
        prev["brand"] = "Pinewell"
        with open(old, "w", encoding="utf-8") as f:
            json.dump(prev, f)
        code, _, err = self.go(self.api(BRAND_FIXTURES), "--full", "--max-credits", "825")
        self.assertIn("skipping the comparison", err)
        self.assertIsNone(self.data()["changes"])

    def test_everything_typed_by_the_user_is_escaped(self):
        nasty = 'Lark<field> & "Sons" CRM'
        question = "best <b>crm</b> for a team | with \"quotes\" & <script>alert(1)</script>"
        body = fx("q1_full.json")
        body.update(query=question, brand=nasty)
        body["providers"]["chatgpt"]["context"] = "Try <img src=x onerror=alert(1)> Lark<field> & \"Sons\" CRM."
        body["providers"]["chatgpt"]["brand_entities"].append({"name": "<script>alert('x')</script>"})
        body["providers"]["gemini"]["citations"] = [
            {"url": "javascript:alert(1)", "title": "bad link"},
            {"url": "https://quote.example/a?b=\"1\"", "title": "quoted link"},
            {"url": "https://ok.example/a?b=1&c=2", "title": "<i>Title</i> & more"}]
        api = fakeapi.FakeAPI([body])
        code, _, err = self.go(api, "-q", question, "--agency", "Bright<script>alert(2)</script>Side",
                               "--client", "<h1>Client</h1>", "--domain", "lark.example", brand=nasty, questions=False)
        self.assertEqual(code, 0, err)
        page = self.read("report.html")
        c = fakeapi.check_html(self, page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("<img", page.lower())
        self.assertNotIn("<h1>Client", page)
        self.assertNotIn("javascript:", page)
        self.assertIn("Lark&lt;field&gt; &amp; &quot;Sons&quot; CRM", page)
        self.assertIn("Bright&lt;script&gt;alert(2)&lt;/script&gt;Side", page)
        self.assertIn("&lt;i&gt;Title&lt;/i&gt; &amp; more", page)
        self.assertIn("href=\"https://ok.example/a?b=1&amp;c=2\"", page)
        self.assertIn("https://ok.example/a?b=1&c=2", c.hrefs)
        self.assertNotIn("quote.example", page)  # a link that could break out of its attribute is dropped
        md = self.read("report.md")
        self.assertNotIn("<script", md)
        self.assertNotIn("javascript:", md)
        self.assertIn("best &lt;b&gt;crm&lt;/b&gt; for a team \\| with", md)
        for line in md.splitlines():  # a pipe typed by the user never adds a table column
            if line.startswith("| best"):
                self.assertEqual(len([x for x in line.replace("\\|", "").split("|")]), 10)


if __name__ == "__main__":
    unittest.main()
