"""Offline tests for client-roster-check. Run from the repo root:
python3 tools/run_tests.py client-roster-check

Nothing reaches the network: the API is replaced by tests/fakeapi.py and answers come from the
constructed fixtures in tests/fixtures (made-up businesses).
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
import _roster as roster  # noqa: E402
import fakeapi  # noqa: E402
import init_roster  # noqa: E402
import roster_check  # noqa: E402

HEADER = "client,brand,domain,question,region"
ROWS = [
    "Larkspur Dental,Larkspur Dental,larkspurdental.example,best dentist for nervous patients in Leeds,gb",
    "Copperline Plumbing,Copperline Plumbing,copperlineplumbing.example,emergency plumber open on sundays in Austin,",
    "Juniper & Vine,Juniper & Vine Florist,juniperandvine.example,best florist for wedding flowers in Harrogate,gb",
    "Juniper & Vine,Juniper & Vine Florist,juniperandvine.example,same day flower delivery in Harrogate,gb",
    "Marlow & Finch Accounting,Marlow & Finch Accounting,,accountant for contractors in Bristol,gb",
]
NOW = ["larkspur_dental.json", "copperline_plumbing.json", "juniper_wedding.json", "juniper_delivery.json",
       "marlow_finch.json"]


def fx(name):
    return fakeapi.fixture(FIX, name)


def clean_env():
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    return env


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args),
                          capture_output=True, text=True, env=clean_env(), timeout=60)


class RosterCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "out")
        self.file = self.write("clients.csv", ROWS)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, rows, header=HEADER):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write("\n".join([header] + list(rows)) + "\n")
        return path

    def twenty(self):
        return self.write("twenty.csv", [f"Client {i:02d} Bakery,Client {i:02d} Bakery,,best bakery for birthday "
                                         f"cakes in district {i},us" for i in range(1, 21)])

    def api(self, names=NOW, balance=None, change=None):
        bodies = [fx(n) for n in names]
        if change:
            bodies = [change(copy.deepcopy(b)) for b in bodies]
        return fakeapi.FakeAPI(bodies, balance=balance)

    def go(self, api, *extra, date="2026-12-23", file=None):
        argv = ["--roster", file or self.file, "--out", self.root] + list(extra)
        with fakeapi.offline(m, api), mock.patch.object(a, "today", lambda: date):
            return fakeapi.run_main(roster_check.main, argv)

    def read(self, name, date="2026-12-23"):
        with open(os.path.join(self.root, date, name), encoding="utf-8") as f:
            return f.read()

    def data(self, date="2026-12-23"):
        return json.loads(self.read("roster.json", date))

    def history(self):
        with open(os.path.join(self.root, "history.json"), encoding="utf-8") as f:
            return json.load(f)


class TestInitRoster(RosterCase):
    def test_writes_a_starter_file_with_made_up_examples(self):
        path = os.path.join(self.tmp.name, "new", "clients.csv")
        r = run("init_roster.py", "--out", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), path)
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], HEADER)
        self.assertEqual(len(lines), 4)
        for row in csv.DictReader(lines):
            self.assertTrue(row["client"].startswith("Example "))
            self.assertTrue(row["domain"].endswith(".example"))
            self.assertGreaterEqual(len(row["question"].split()), 6)
        self.assertIn("stays on this machine", r.stderr)

    def test_does_not_overwrite_without_force(self):
        r = run("init_roster.py", "--out", self.file)
        self.assertEqual(r.returncode, 1)
        self.assertIn("already exists", r.stderr)
        with open(self.file, encoding="utf-8") as f:
            self.assertIn("Larkspur Dental", f.read())
        self.assertEqual(run("init_roster.py", "--out", self.file, "--force").returncode, 0)

    def test_needs_no_key_and_no_network(self):
        r = run("init_roster.py", "--check", self.file)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("5 rows, 4 clients: the file is ready.", r.stderr)
        self.assertIn("The full roster: 5 checks, 825 credits.", r.stderr)
        self.assertIn("825 credits: covered by the $5 Monthly plan (1,000 credits a month).", r.stderr)

    def test_check_prices_twenty_clients(self):
        r = run("init_roster.py", "--check", self.twenty())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("The full roster: 20 checks, 3,300 credits.", r.stderr)
        self.assertIn("3,300 credits: the $5 Monthly plan (1,000 credits a month) plus 3 top-up packs of 1,000 "
                      "credits at $4 each ($17 in all), or the $54 Annual plan (12,000 credits up front).", r.stderr)

    def test_check_reports_rows_to_fix_with_line_numbers(self):
        path = self.write("bad.csv", ["Acme,,,,", ",,,best pizza near the harbour for a family,us",
                                      "Birch & Co,Birch,,where to buy a standing desk in Leeds,uk",
                                      "Cedar,Cedar,,best joiner for sash windows in York,england"])
        r = run("init_roster.py", "--check", path)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Fix: line 2: no question.", r.stderr)
        self.assertIn("Fix: line 3: no client or brand.", r.stderr)
        self.assertIn("Fix: line 4: region uk is not a country code; use gb for the United Kingdom.", r.stderr)
        self.assertIn("Fix: line 5: region 'england' is not a two-letter country code", r.stderr)

    def test_a_file_that_is_still_the_template_is_not_ready(self):
        path = os.path.join(self.tmp.name, "t.csv")
        run("init_roster.py", "--out", path)
        r = run("init_roster.py", "--check", path)
        self.assertEqual(r.returncode, 1)
        self.assertIn("3 rows are still the template's examples", r.stderr)
        self.assertIn("No client rows yet.", r.stderr)

    def test_one_of_out_or_check_is_required(self):
        self.assertEqual(run("init_roster.py").returncode, 2)
        self.assertEqual(fakeapi.run_main(init_roster.main, ["--check", os.path.join(self.tmp.name, "nope.csv")])[0], 1)


class TestRosterFile(RosterCase):
    def test_brand_defaults_to_the_client_and_region_to_the_flag(self):
        got = roster.read(self.write("r.csv", ["Acme Bikes,,acmebikes.example,best bike shop for commuters in Leeds,"]))
        self.assertEqual(got["problems"], [])
        self.assertEqual(got["rows"], [{"line": 2, "client": "Acme Bikes", "brand": "Acme Bikes",
                                        "domain": "acmebikes.example",
                                        "question": "best bike shop for commuters in Leeds", "region": ""}])

    def test_semicolons_a_bom_and_extra_columns(self):
        path = os.path.join(self.tmp.name, "excel.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("Client;Brand;Owner;Question;Region;Notes\r\n"
                    "Acme Bikes;Acme;Sam;best bike shop for commuters in Leeds;GB;renewal in March\r\n\r\n")
        got = roster.read(path)
        self.assertEqual(got["problems"], [])
        self.assertEqual(got["ignored"], ["Owner", "Notes"])
        self.assertEqual((got["rows"][0]["client"], got["rows"][0]["brand"], got["rows"][0]["region"]),
                         ("Acme Bikes", "Acme", "gb"))
        self.assertNotIn("Sam", json.dumps(got["rows"]))  # unused columns are never read into a row

    def test_repeats_are_skipped_and_noted(self):
        got = roster.read(self.write("r.csv", [ROWS[0], ROWS[0], ROWS[1]]))
        self.assertEqual(len(got["rows"]), 2)
        self.assertIn("line 3: same brand, question and region as line 2; skipped.", got["notes"])

    def test_a_question_that_names_the_brand_is_noted(self):
        got = roster.read(self.write("r.csv", ["Acme,Acme,,is Acme a good bike shop in Leeds,gb"]))
        self.assertEqual(len(got["rows"]), 1)
        self.assertIn("names the brand", got["notes"][0])

    def test_limits(self):
        long_q = "best " + "very " * 100 + "good plumber in Austin"
        got = roster.read(self.write("r.csv", [f"Acme,Acme,,{long_q},us", f"{'B' * 101},,,best shop for boots in Leeds,gb"]))
        self.assertIn("the question is", got["problems"][0])
        self.assertIn("the limit is 480", got["problems"][0])
        self.assertIn("the brand is 101 characters; the limit is 100", got["problems"][1])
        many = self.write("many.csv", [f"Client {i},Client {i},,best bakery for cakes in district {i},us"
                                       for i in range(201)])
        self.assertIn("The roster has 201 rows; one run takes up to 200.", roster.read(many)["problems"][0])

    def test_wrong_header_and_empty_file(self):
        got = roster.read(self.write("r.csv", ["Acme,best bike shop"], header="name,prompt"))
        self.assertIn("The first row must be the header client,brand,domain,question,region.", got["problems"][0])
        empty = os.path.join(self.tmp.name, "empty.csv")
        open(empty, "w").close()
        self.assertIn("The file is empty.", roster.read(empty)["problems"][0])

    def test_verdict_bands(self):
        v = roster_check.verdict
        self.assertEqual([v(n, 6) for n in range(7)],
                         ["Invisible", "Slipping", "Slipping", "Holding", "Holding", "Strong", "Strong"])
        # An engine that gave no answer is not a "no": the same proportions apply to the rest.
        self.assertEqual([v(n, 5) for n in range(6)],
                         ["Invisible", "Slipping", "Slipping", "Holding", "Holding", "Strong"])
        self.assertEqual([v(n, 3) for n in range(4)], ["Invisible", "Slipping", "Holding", "Strong"])
        self.assertEqual([v(2, 2), v(0, 2), v(0, 0)], ["", "", ""])


class TestCommandLine(RosterCase):
    def test_no_key_exits_2_with_tagged_signup_link(self):
        r = run("roster_check.py", "--roster", self.file, "--out", self.root)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("utm_campaign=client-roster-check", r.stderr)
        self.assertIn("export MENTIONSAPI_KEY", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_default_dry_run_is_a_one_row_preview_with_the_full_cost(self):
        r = run("roster_check.py", "--roster", self.twenty(), "--out", self.root, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Preview (the default run): row 1 of 20 (Client 01 Bakery) on six AI engines, one check.", r.stderr)
        self.assertIn("1 MentionsAPI call(s), ~165 credits", r.stderr)
        self.assertIn("  - All live engines                165  Client 01 Bakery: best bakery for birthday cakes", r.stderr)
        self.assertIn("Dry run: nothing spent.", r.stderr)
        self.assertIn("The full roster (20 rows, 20 clients): 20 checks, 3,300 credits.", r.stderr)
        self.assertIn("plus 3 top-up packs of 1,000 credits at $4 each ($17 in all), or the $54 Annual plan", r.stderr)
        self.assertIn("Free accounts get 300 credits once and cannot buy top-ups.", r.stderr)
        self.assertIn("To run it: add --full --max-credits 3300", r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertFalse(os.path.exists(self.root))

    def test_full_dry_run_prices_every_row(self):
        r = run("roster_check.py", "--roster", self.twenty(), "--out", self.root, "--full", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("20 MentionsAPI call(s), ~3300 credits", r.stderr)
        self.assertEqual(r.stderr.count("  - All live engines "), 20)
        self.assertIn("To run it: drop --dry-run and add --max-credits 3300", r.stderr)

    def test_over_the_cap_exits_3_and_names_the_flag(self):
        r = run("roster_check.py", "--roster", self.twenty(), "--out", self.root, "--full")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("over --max-credits 300. To run it, add --max-credits 3300.", r.stderr)

    def test_a_roster_with_problems_runs_nothing(self):
        bad = self.write("bad.csv", [ROWS[0], "Acme,Acme,,,us"])
        r = run("roster_check.py", "--roster", bad, "--out", self.root, "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Fix: line 3: no question.", r.stderr)
        self.assertIn("Nothing was run and nothing was spent.", r.stderr)
        r = run("roster_check.py", "--roster", os.path.join(self.tmp.name, "missing.csv"), "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Can't read", r.stderr)

    def test_template_rows_are_never_checked(self):
        path = os.path.join(self.tmp.name, "t.csv")
        run("init_roster.py", "--out", path)
        r = run("roster_check.py", "--roster", path, "--out", self.root, "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Skipping 3 example rows left over from the template.", r.stderr)
        self.assertIn("The roster has no client rows yet.", r.stderr)
        with open(path, "a", encoding="utf-8") as f:
            f.write(ROWS[0] + "\n")
        r = run("roster_check.py", "--roster", path, "--out", self.root, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 MentionsAPI call(s), ~165 credits", r.stderr)
        self.assertNotIn("Example", r.stderr.split("template.")[1])


class TestPreview(RosterCase):
    def test_preview_checks_the_first_row_and_writes_the_real_files(self):
        api = self.api(balance=300)
        code, out, err = self.go(api, "--agency", "Brightside Search")
        self.assertEqual(code, 0, err)
        self.assertEqual(api.asked(), [("best dentist for nervous patients in Leeds", "Larkspur Dental", "all_live")])
        self.assertEqual(api.balance, 135)
        d = self.data()
        self.assertTrue(d["preview"])
        self.assertEqual((d["rows_checked"], d["rows_total"], d["clients_checked"], d["clients_total"]), (1, 5, 1, 4))
        md = self.read("roster.md")
        self.assertIn("> **Preview: row 1 of 5 (Larkspur Dental). The full check covers all 5 rows, 4 clients.**", md)
        self.assertIn("**Larkspur Dental: Strong, named on 6 of 6 engines.**", md)
        self.assertIn("Nobody to call first", md)
        self.assertIn("## Method and limits", md)
        fakeapi.check_html(self, self.read("roster.html"))
        for name in ("roster.md", "roster.html", "roster.json", "roster.csv"):
            self.assertTrue(os.path.exists(os.path.join(self.root, "2026-12-23", name)), name)
        self.assertEqual(out.strip(), os.path.join(self.root, "2026-12-23", "roster.md"))
        self.assertEqual(list(self.history()["runs"][0]["clients"]), ["larkspur dental"])
        self.assertIn("Larkspur Dental: Strong, named on 6 of 6 engines (preview: row 1 of 5).", err)
        self.assertIn("The full roster (5 rows, 4 clients): 5 checks, 825 credits.", err)
        self.assertIn("(165 credits), so 660 are still to be charged.", err)
        self.assertIn("To run it: add --full --max-credits 825", err)

    def test_full_run_after_the_preview_reuses_its_check(self):
        api = self.api(balance=1000)
        self.go(api)
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 5)
        self.assertIn("Credits charged this run: 632.", err)  # 165 + 165 + 165 + 137 for the four new checks
        self.assertEqual(len(self.history()["runs"]), 1)
        self.assertEqual(len(self.history()["runs"][0]["clients"]), 4)

    def test_a_one_row_roster_is_not_a_preview(self):
        one = self.write("one.csv", ROWS[:1])
        r = run("roster_check.py", "--roster", one, "--out", self.root, "--dry-run")
        self.assertNotIn("Preview", r.stderr)
        self.assertIn("165 credits: fits in the 300 free credits a new account gets.", r.stderr)


class TestFullRoster(RosterCase):
    def setUp(self):
        super().setUp()
        self.api_used = self.api(balance=2000)
        self.code, self.out, self.err = self.go(self.api_used, "--agency", "Brightside Search", "--full",
                                                "--max-credits", "825")
        self.assertEqual(self.code, 0, self.err)
        self.md, self.page, self.d = self.read("roster.md"), self.read("roster.html"), self.data()
        self.by = {c["client"]: c for c in self.d["clients"]}

    def test_one_line_per_client_with_a_verdict(self):
        self.assertEqual([(c["client"], c["verdict"], c["engines_named"], c["engines_answered"])
                          for c in self.d["clients"]],
                         [("Larkspur Dental", "Strong", 6, 6), ("Copperline Plumbing", "Holding", 3, 6),
                          ("Juniper & Vine", "Slipping", 2, 6), ("Marlow & Finch Accounting", "Invisible", 0, 5)])
        self.assertEqual(self.d["summary"], {"Strong": 1, "Holding": 1, "Slipping": 1, "Invisible": 1, "not_judged": 0})
        self.assertIn("**4 clients: 1 Strong, 1 Holding, 1 Slipping, 1 Invisible.**", self.md)
        self.assertIn("| Larkspur Dental | Strong | 6 of 6 engines | #1 on ChatGPT | First check | Calder Street Dental |",
                      self.md)
        self.assertIn("| Marlow & Finch Accounting | Invisible | 0 of 5 engines | - | First check | "
                      "Harbourside Accounts, Ledgerly, Tallybrook |", self.md)
        self.assertIn("4 clients: 1 Strong, 1 Holding, 1 Slipping, 1 Invisible.", self.err)

    def test_call_first_is_invisible_then_slipping(self):
        self.assertEqual([x["client"] for x in self.d["call_first"]], ["Marlow & Finch Accounting", "Juniper & Vine"])
        self.assertIn("1. **Marlow & Finch Accounting**. Invisible: named on 0 of 5 engines that answered.", self.md)
        self.assertIn("2. **Juniper & Vine**. Slipping: named on 2 of 6 engines.", self.md)
        self.assertIn("Call first: Marlow & Finch Accounting and Juniper & Vine.", self.err)
        self.assertLess(self.md.index("## Call first"), self.md.index("## The roster"))
        self.assertLess(self.page.index("Call first"), self.page.index("The roster"))

    def test_missing_answers_stay_out_of_the_totals(self):
        t = self.d["answers"]
        self.assertEqual((t["named"], t["answered"], t["failed"], t["no_answer"]), (12, 28, 1, 1))
        self.assertIn("5 questions, each asked once on six AI engines. 28 answers were captured. Not in the totals: "
                      "1 could not be captured and 1 showed no AI answer for the question.", self.md)
        marlow = self.by["Marlow & Finch Accounting"]
        self.assertEqual(marlow["engines"]["ai_overview"]["state"], "no_answer")
        self.assertIn("| Marlow & Finch Accounting | not named | not named | not named | no AI answer shown | "
                      "not named | not named |", self.md)
        self.assertIn("| Juniper & Vine | same day flower delivery in Harrogate | GB | 1 of 5 |", self.md)
        self.assertIn("<span class=\"c none\">No AI answer shown</span>", self.page)

    def test_several_rows_for_one_client_roll_up(self):
        juniper = self.by["Juniper & Vine"]
        self.assertEqual(len(juniper["rows"]), 2)
        self.assertEqual({s: (e["state"], e["named"], e["answered"]) for s, e in juniper["engines"].items()},
                         {"chatgpt": ("named", 1, 2), "gemini": ("absent", 0, 2), "perplexity": ("named", 2, 2),
                          "ai_overview": ("absent", 0, 2), "ai_mode": ("absent", 0, 2),
                          "bing_copilot": ("absent", 0, 1)})
        self.assertEqual(juniper["best_position"], {"rank": 2, "engine": "Perplexity"})
        self.assertEqual(juniper["others_named"], ["Petal & Stem", "Bloom Direct", "The Harrogate Flower Room"])
        self.assertIn("| Juniper & Vine | 1 of 2 | 0 of 2 | 2 of 2 | 0 of 2 | 0 of 2 | 0 of 1 |", self.md)

    def test_only_the_question_and_the_brand_leave_the_machine(self):
        self.assertEqual([p["region"] for p in self.api_used.posts], ["gb", "us", "gb", "gb", "gb"])
        for p in self.api_used.posts:
            self.assertEqual(set(p), {"query", "brand", "mode", "region", "include"})
        sent = json.dumps(self.api_used.posts)
        self.assertNotIn("juniperandvine.example", sent)   # domains are compared locally
        self.assertNotIn("\"Juniper & Vine\"", sent)       # the client label is not the brand that is asked about
        self.assertNotIn("Brightside", sent)

    def test_files_are_white_label_and_end_with_the_method_note(self):
        for text in (self.md, self.page, self.read("roster.csv")):
            self.assertNotIn("mentionsapi", text.lower())
            self.assertNotIn("skill", text.lower())
        self.assertIn("Prepared by Brightside Search · 2026-12-23 · Region GB, US", self.md)
        last = self.md.strip().split("## ")[-1]
        self.assertTrue(last.startswith("Method and limits"))
        self.assertIn("Asked on 2026-12-23, regions GB and US.", last)
        self.assertIn("Strong is named on 5 or 6, Holding on 3 or 4, Slipping on 1 or 2, Invisible on none.", last)
        self.assertIn("Not measured:", last)
        self.assertEqual(self.d["data_source"], "MentionsAPI")

    def test_html_is_one_self_contained_page(self):
        c = fakeapi.check_html(self, self.page)
        self.assertIn("style", c.tags)
        self.assertEqual(c.hrefs, [])
        for cls in ("strong", "holding", "slipping", "invisible"):
            self.assertIn(f"<span class=\"tag {cls}\">", self.page)

    def test_csv_has_one_row_per_client(self):
        rows = list(csv.DictReader(self.read("roster.csv").splitlines()))
        self.assertEqual([(r["client"], r["verdict"], r["call_first"]) for r in rows],
                         [("Larkspur Dental", "Strong", "no"), ("Copperline Plumbing", "Holding", "no"),
                          ("Juniper & Vine", "Slipping", "yes"), ("Marlow & Finch Accounting", "Invisible", "yes")])
        self.assertEqual(rows[3]["ai_overview"], "no_ai_answer_shown")
        self.assertEqual((rows[2]["brand"], rows[2]["questions"], rows[2]["best_position"]),
                         ("Juniper & Vine Florist", "2", "2"))

    def test_history_records_each_client(self):
        h = self.history()
        self.assertEqual([r["date"] for r in h["runs"]], ["2026-12-23"])
        entry = h["runs"][0]["clients"]["copperline plumbing"]
        self.assertEqual((entry["verdict"], entry["named"], entry["answered"]), ("Holding", 3, 6))
        self.assertEqual(entry["engines"]["gemini"], "absent")
        self.assertIsNone(h["runs"][0]["clients"]["marlow & finch accounting"]["engines"]["ai_overview"])


class TestOverTime(RosterCase):
    def last_week(self):
        names = [n for n in NOW if n != "copperline_plumbing.json"] + ["copperline_plumbing_earlier.json"]
        code, _, err = self.go(self.api(names), "--full", "--max-credits", "825", date="2026-12-16")
        self.assertEqual(code, 0, err)

    def test_losing_two_engines_puts_a_client_on_the_call_first_list(self):
        self.last_week()
        self.assertEqual(self.data("2026-12-16")["clients"][1]["verdict"], "Strong")
        code, _, err = self.go(self.api(), "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        d = self.data()
        copper = d["clients"][1]
        self.assertEqual(copper["change"]["since"], "2026-12-16")
        self.assertEqual(copper["change"]["lost"], ["Gemini", "Microsoft Copilot"])
        self.assertEqual((copper["change"]["gained"], copper["change"]["previous_verdict"]), ([], "Strong"))
        self.assertEqual([x["client"] for x in d["call_first"]],
                         ["Marlow & Finch Accounting", "Copperline Plumbing", "Juniper & Vine"])
        md = self.read("roster.md")
        self.assertIn("2. **Copperline Plumbing**. Holding: named on 3 of 6 engines. Lost Gemini and Microsoft "
                      "Copilot since 2026-12-16.", md)
        self.assertIn("| Copperline Plumbing | Holding | 3 of 6 engines | #1 on Google AI Mode | Lost Gemini and "
                      "Microsoft Copilot |", md)
        self.assertIn("| Larkspur Dental | Strong | 6 of 6 engines | #1 on ChatGPT | No change |", md)
        self.assertIn("Changes are since the check of 2026-12-16.", md)
        self.assertIn("Lost Gemini and Microsoft Copilot since 2026-12-16.", self.read("roster.html"))
        rows = list(csv.DictReader(self.read("roster.csv").splitlines()))
        self.assertEqual((rows[1]["engines_lost"], rows[1]["call_first"], rows[1]["previous_check"]),
                         ("Gemini; Microsoft Copilot", "yes", "2026-12-16"))
        self.assertEqual([r["date"] for r in self.history()["runs"]], ["2026-12-16", "2026-12-23"])

    def test_gains_are_shown_and_an_engine_with_no_answer_is_not_a_loss(self):
        def earlier(body):
            if body["brand"] == "Marlow & Finch Accounting":   # named by one engine last week; another failed
                body["providers"]["chatgpt"].update(mentioned=True, rank=4)
            if body["brand"] == "Larkspur Dental":
                body["providers"].pop("gemini")
                body["errors"] = {"gemini": {"error": "upstream_unavailable"}}
            return body
        self.go(self.api(change=earlier), "--full", "--max-credits", "825", date="2026-12-16")

        def now(body):
            if body["brand"] == "Copperline Plumbing":
                body["providers"]["gemini"].update(mentioned=True, rank=2)
            return body
        code, _, err = self.go(self.api(change=now), "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        by = {c["client"]: c for c in self.data()["clients"]}
        self.assertEqual(by["Copperline Plumbing"]["change"]["gained"], ["Gemini"])
        self.assertEqual(by["Marlow & Finch Accounting"]["change"]["lost"], ["ChatGPT"])
        self.assertEqual((by["Larkspur Dental"]["change"]["lost"], by["Larkspur Dental"]["change"]["gained"],
                          by["Larkspur Dental"]["change"]["comparable"]), ([], [], 5))
        md = self.read("roster.md")
        self.assertIn("| Gained Gemini |", md)
        self.assertIn("1. **Marlow & Finch Accounting**. Invisible: named on 0 of 5 engines that answered. "
                      "Lost ChatGPT since 2026-12-16.", md)

    def test_a_second_run_on_the_same_day_updates_that_days_entry(self):
        self.go(self.api(), "--full", "--max-credits", "825")
        self.go(self.api(), "--full", "--max-credits", "825")
        self.assertEqual(len(self.history()["runs"]), 1)
        self.assertEqual(self.data()["clients"][0]["change"], None)


class TestStops(RosterCase):
    def test_out_of_credits_keeps_what_was_captured(self):
        api = self.api(balance=400)  # pays for two checks, not the third
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertIn("Out of MentionsAPI credits (70 left, 165 needed).", err)
        self.assertEqual(len(api.posts), 5)
        self.assertEqual(api.balance, 70)  # only the two checks that ran were charged
        self.assertIn("The account ran out of credits part-way.", err)
        d = self.data()
        self.assertFalse(d["complete"])
        self.assertEqual([c["verdict"] for c in d["clients"]], ["Strong", "Holding", "Not run", "Not run"])
        self.assertEqual(d["call_first"], [])
        md = self.read("roster.md")
        self.assertIn("This roster is incomplete: 3 checks were not run.", md)
        self.assertIn("- Juniper & Vine: no verdict, its check was not run.", md)
        self.assertIn("| Juniper & Vine | not run | not run | not run | not run | not run | not run |", md)
        self.assertEqual(sorted(self.history()["runs"][0]["clients"]), ["copperline plumbing", "larkspur dental"])
        self.assertNotIn("mentionsapi", md.lower())

        api.balance = 1000  # after a top-up the same command only runs what is missing
        code, _, err = self.go(api, "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(api.posts), 8)  # 5 started by the first run (3 refused, not charged) + 3 now
        self.assertEqual(api.balance, 1000 - 165 - 137 - 165)
        self.assertTrue(self.data()["complete"])
        self.assertEqual(len(self.history()["runs"][0]["clients"]), 4)

    def test_nothing_captured_writes_no_roster(self):
        code, out, err = self.go(self.api(balance=100))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("No answer was captured, so no roster was written.", err)
        self.assertFalse(os.path.exists(os.path.join(self.root, "2026-12-23", "roster.md")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "history.json")))

    def test_too_few_engines_answering_gives_no_verdict(self):
        def thin(body):
            if body["brand"] == "Marlow & Finch Accounting":
                for slot in ("perplexity", "ai_overview", "ai_mode", "bing_copilot"):
                    body["providers"].pop(slot)
                body["errors"] = {s: {"error": "upstream_unavailable"} for s in
                                  ("perplexity", "ai_overview", "ai_mode", "bing_copilot")}
            return body
        code, _, err = self.go(self.api(change=thin), "--full", "--max-credits", "825")
        self.assertEqual(code, 0, err)
        d = self.data()
        marlow = d["clients"][3]
        self.assertEqual((marlow["verdict"], marlow["judged"], marlow["call_first"]), ("No verdict", False, False))
        self.assertEqual([x["client"] for x in d["call_first"]], ["Juniper & Vine"])
        self.assertIn("- Marlow & Finch Accounting: no verdict, only 2 engines answered.", self.read("roster.md"))
        self.assertIn("<span class=\"tag unknown\">No verdict</span>", self.read("roster.html"))

    def test_everything_typed_by_the_user_is_escaped(self):
        rows = ['"<b>Bold</b> & Sons","Bold<script>alert(1)</script>",bold.example,'
                '"best <i>joiner</i> for sash windows | in ""York"" & beyond",gb']
        path = self.write("nasty.csv", rows)
        body = fx("larkspur_dental.json")
        body.update(query='best <i>joiner</i> for sash windows | in "York" & beyond',
                    brand="Bold<script>alert(1)</script>")
        body["providers"]["chatgpt"]["brand_entities"] = [{"name": "<img src=x onerror=alert(2)>"}]
        code, _, err = self.go(fakeapi.FakeAPI([body]), "--agency", "A<script>alert(3)</script>B", file=path)
        self.assertEqual(code, 0, err)
        page = self.read("roster.html")
        fakeapi.check_html(self, page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("<img", page.lower())
        self.assertNotIn("<b>Bold", page)
        self.assertIn("&lt;b&gt;Bold&lt;/b&gt; &amp; Sons", page)
        self.assertIn("A&lt;script&gt;alert(3)&lt;/script&gt;B", page)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", page)
        md = self.read("roster.md")
        self.assertNotIn("<script", md)
        self.assertIn("best &lt;i&gt;joiner&lt;/i&gt; for sash windows \\| in \"York\" & beyond", md)
        for line in md.splitlines():  # a pipe typed by the user never adds a table column
            if line.startswith("| &lt;b&gt;Bold") and "sash" in line:
                self.assertEqual(len(line.replace("\\|", "").split("|")), 6)


if __name__ == "__main__":
    unittest.main()
