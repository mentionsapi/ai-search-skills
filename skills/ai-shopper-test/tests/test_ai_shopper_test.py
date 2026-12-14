"""Offline tests for ai-shopper-test. Run from the repo root:
python3 -m unittest discover -s skills/ai-shopper-test/tests -t skills/ai-shopper-test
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
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

import _mentionsapi as m  # noqa: E402
import readiness as rd  # noqa: E402
import shop_parse as sp  # noqa: E402
import shopper_run as sr  # noqa: E402


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("MENTIONSAPI_KEY", "MENTIONSAPI_API_KEY")}
    env["MENTIONSAPI_BASE"] = "http://127.0.0.1:9"  # never reach the real API from tests
    env.update(extra)
    return env


def run(script, *args, env=None):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args),
                          capture_output=True, text=True, env=env or clean_env(), timeout=120)


def seed_cache(out, call, response, region="us"):
    """Store a fixture where the client looks for a cached response (same payload as the client builds)."""
    if call.get("endpoint") == "ask":
        payload = {"prompt": call["query"], "providers": call["providers"], "web_search": call["web_search"],
                   "country": region[:2].upper()}
        if call.get("track_brands"):
            payload["track_brands"] = call["track_brands"]
    else:
        payload = {"query": call["query"], "brand": call["brand"], "mode": call["mode"], "region": region,
                   "include": call.get("include") or ["citations"]}
    path = m._cache_path(os.path.join(out, ".mentionsapi-cache"), payload)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(response, f)


class TestPrices(unittest.TestCase):
    def test_price_units_and_currency(self):
        p = sp.prices("Starter $19 per agent per month, billed annually. Pro €29,99 /mo. Team 49 USD per user/month.")
        self.assertEqual([x["amount"] for x in p], [19.0, 29.99, 49.0])
        self.assertEqual([x["currency"] for x in p], ["USD", "EUR", "USD"])
        self.assertTrue(p[0]["seat"])
        self.assertEqual(p[0]["period"], "month")
        self.assertTrue(p[2]["seat"])

    def test_usage_rates_and_decimals(self):
        p = sp.prices("$0.90 / 1,000 emails. $1 / inbox. $0.0015 / run. $20 / mo")
        self.assertTrue(p[0]["usage"] and p[1]["usage"])
        self.assertNotIn(0.0, [x["amount"] for x in p])  # $0.0015 is not misread as $0
        self.assertEqual(sp.budget_for(p), (25, "$", "per month"))

    def test_budget(self):
        self.assertEqual(sp.budget_for(sp.prices("$14 per seat per month, $24 per seat per month")),
                         (20, "$", "per seat per month"))
        self.assertEqual(sp.budget_for([])[0], None)

    def test_schema_prices(self):
        blocks = [{"@type": "SoftwareApplication", "offers": [{"@type": "Offer", "price": "19", "priceCurrency": "USD"}]}]
        types, found = sp.schema_prices(blocks)
        self.assertIn("SoftwareApplication", types)
        self.assertEqual(found[0]["amount"], 19.0)

    def test_audience_and_persona(self):
        phrase, excerpt = sp.audience_sentence("Pipedrive. CRM software sales teams will love. Try it free")
        self.assertEqual(phrase, "sales teams")
        self.assertEqual(sp.persona_for(phrase), "a 10-person sales team")
        phrase, _ = sp.audience_sentence("ONE PLATFORM Built for teams and agents working together PMO Projects")
        self.assertEqual(phrase, "teams and agents working together")

    def test_category(self):
        self.assertEqual(sp.detect_category("Sales CRM & Pipeline Software", "", "", "")[0], "CRM")
        self.assertIsNone(sp.detect_category("Globex", "", "", "data")[0])

    def test_challenge_detection(self):
        self.assertEqual(rd.blocked_response({"status": 403, "text": ""}), "HTTP 403")
        page = "<html><title>Just a moment...</title><div id='cf-chl-widget'></div></html>"
        self.assertEqual(rd.blocked_response({"status": 200, "text": page}), "challenge page")
        self.assertIsNone(rd.blocked_response({"status": 200, "text": "<html><p>Pricing</p></html>"}))


class TestReadinessFromDir(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def audit(self, folder, site):
        r = run("readiness.py", "--brand", "Test", "--site", site, "--from-dir", os.path.join(FIX, folder),
                "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in ("readiness.md", "readiness.json", "tasks.txt"):
            self.assertTrue(os.path.exists(os.path.join(self.out, f)), f)
        data = json.loads(read(os.path.join(self.out, "readiness.json")))
        return data, {k: v["status"] for k, v in data["checks"].items()}

    def test_ready_site(self):
        data, st = self.audit("site_ok", "https://acmedesk.com")
        for cid in ("price_in_html", "currency", "billing_unit", "price_schema", "free_plan", "audience",
                    "sales_gate", "comparison_pages", "page_text"):
            self.assertEqual(st[cid], "pass", cid)
        self.assertEqual(st["robots_ai"], "fail")  # OAI-SearchBot blocked from /pricing
        self.assertEqual(st["reachable"], "unknown")
        self.assertEqual(data["category"], "help desk software")
        self.assertEqual(sorted(p["amount"] for p in data["pricing"]["prices"]), [19.0, 49.0])
        tasks = read(os.path.join(self.out, "tasks.txt")).strip().splitlines()
        self.assertEqual(len(tasks), 4)
        self.assertEqual(tasks[0], "Find me help desk software under $25 per seat per month for a 6-person support team.")
        report = read(os.path.join(self.out, "readiness.md"))
        self.assertIn("## Fix list", report)
        self.assertIn("~290 credits", report)
        self.assertIn("mentionsapi.com/signup", report)

    def test_gated_js_site(self):
        data, st = self.audit("site_gated", "https://globex.io")
        self.assertEqual(st["price_in_html"], "fail")
        self.assertIn("only inside JavaScript", data["checks"]["price_in_html"]["detail"])
        self.assertEqual(st["sales_gate"], "fail")
        self.assertEqual(st["page_text"], "fail")
        self.assertIsNone(data["category"])


class TestShopperAnalysis(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(sr.classify(False, None, "", "X"), "not mentioned")
        self.assertEqual(sr.classify(True, 2, "X is great", "X"), "shortlisted")
        self.assertEqual(sr.classify(True, 25, "a long answer", "X"), "mentioned late (rank 25)")

    def test_ai_mode_real_fixture_integration_mention(self):
        call = m.make_call("best crm for a 10 person marketing agency under $50 per seat", "HubSpot", "ai_mode")
        rows = sr.analyse([(call, load("ai_mode_crm.json"))], "HubSpot", "hubspot.com", ["Pipedrive", "Zoho CRM"])
        r = rows[0]
        self.assertEqual(r["status"], "mentioned in passing")  # named only as an integration
        self.assertFalse(r["shortlisted"])
        for name in ("Pipedrive", "Zoho CRM"):
            self.assertIn(name, r["shortlist"])
        self.assertTrue(any("monday" in n.lower() for n in r["shortlist"]))

    def test_chatgpt_shortlist_and_errors(self):
        t = "Find me a CRM under $20 per seat per month for a 10-person sales team."
        rows = sr.analyse([(m.make_call(t, "Pipedrive", "chatgpt_live"), load("chatgpt_live_crm_shaped.json")),
                           (m.make_call(t, "Pipedrive", "ai_mode"), load("error_upstream_unavailable.json"))],
                          "Pipedrive", "pipedrive.com", ["HubSpot"])
        self.assertEqual(rows[0]["shortlist"][:2], ["HubSpot", "Pipedrive"])
        self.assertEqual(rows[0]["position"], 2)
        self.assertTrue(rows[0]["shortlisted"])
        self.assertTrue(rows[0]["domain_cited"])
        self.assertEqual(rows[1]["error"], "upstream_unavailable")
        self.assertEqual(sr.verdict(rows), ("PASS", 1, 1))

    def test_price_quote_matches_and_mismatches(self):
        call = m.make_ask("How much does Resend cost?", track_brands=["Resend"])
        resp = m._normalise(call, load("ask_resend_pricing.json"))
        rows = sr.analyse([(call, resp)], "Resend", "resend.com", [])
        q = rows[0]["quoted_prices"]
        self.assertIn(20.0, [p["amount"] for p in q])
        self.assertEqual(rows[0]["says_free"], ["plan"])
        site = [{"amount": a} for a in (0, 20, 35, 90, 160, 350, 650, 825, 1150, 0.9, 0.46, 30, 150, 1, 0.0015)]
        bad, _ = sr.compare_prices(q, site)
        self.assertEqual(bad, [])
        bad, _ = sr.compare_prices(q, [{"amount": a} for a in (0, 20, 90)])
        self.assertIn(35.0, [p["amount"] for p in bad])

    def test_brand_lines_stop_at_next_brand(self):
        text = load("ask_crm_pipedrive.json")["providers"][0]["content"]
        lines = sr.brand_lines(text, "Pipedrive", ["Pipedrive", "HubSpot", "Zoho CRM"])
        joined = "\n".join(lines)
        self.assertIn("$14 per seat", joined)
        self.assertNotIn("$15/seat", joined)  # HubSpot's price is not attributed to Pipedrive
        q, _, no_free, _ = sr.quoted_prices(text, "Pipedrive", ["Pipedrive", "HubSpot", "Zoho CRM"],
                                            "Find me a CRM under $20 per seat")
        self.assertEqual(sorted({p["amount"] for p in q}), [14.0, 29.0])
        self.assertTrue(all(p["seat"] for p in q))
        self.assertEqual(no_free, ["plan"])


class TestShopperCLI(unittest.TestCase):
    TASKS = ["Find me a CRM under $20 per seat per month for a 10-person sales team.",
             "What's the best CRM for a 10-person sales team? We need a free plan or free trial.",
             "Compare the top 3 CRM options for a 10-person sales team on price and features.",
             "A fourth task that the default plan skips."]

    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.tasks = os.path.join(self.out, "tasks.txt")
        with open(self.tasks, "w", encoding="utf-8") as f:
            f.write("\n".join(self.TASKS) + "\n")

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_no_key_exits_2_with_signup(self):
        r = run("shopper_run.py", "--brand", "Pipedrive", "--domain", "pipedrive.com", "--tasks", self.tasks)
        self.assertEqual(r.returncode, 2)
        self.assertIn("mentionsapi.com/signup", r.stderr)
        self.assertIn("utm_campaign=ai-shopper-test", r.stderr)

    def test_dry_run_within_free_credits(self):
        r = run("shopper_run.py", "--brand", "Pipedrive", "--domain", "pipedrive.com", "--tasks", self.tasks, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("7 MentionsAPI call(s), ~290 credits", r.stderr)
        self.assertLessEqual(int(r.stderr.split("~")[1].split()[0]), 300)

    def test_end_to_end_from_cache(self):
        shutil.copy(os.path.join(FIX, "readiness_pipedrive.json"), os.path.join(self.out, "readiness.json"))
        calls = sr.build_calls(self.TASKS, "Pipedrive", ["HubSpot"], 3, ["chatgpt_live", "ai_mode"], 1)
        responses = ["chatgpt_live_crm_shaped.json", "ai_mode_crm_pipedrive.json",
                     "chatgpt_live_crm_not_listed.json", "error_upstream_unavailable.json",
                     "chatgpt_live_crm_not_listed.json", "ai_mode_crm_pipedrive.json", "ask_crm_pipedrive.json"]
        for c, name in zip(calls, responses):
            seed_cache(self.out, c, load(name))
        r = run("shopper_run.py", "--brand", "Pipedrive", "--tasks", self.tasks, "--competitor", "HubSpot",
                env=clean_env(MENTIONSAPI_KEY="lvk_test_offline"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Verdict: PARTIAL (Pipedrive shortlisted in 2 of 6 answers)", r.stdout)
        report = read(os.path.join(self.out, "shortlist.md"))
        self.assertIn("## What knocked you out", report)
        self.assertIn("Zoho CRM", report)
        self.assertIn("likely causes, not proven", report)
        self.assertIn("Price mismatch", report)  # $29 isn't on the pricing page
        self.assertIn("no answer captured", report)
        rows = list(csv.DictReader(read(os.path.join(self.out, "shortlist.csv")).splitlines()))
        self.assertEqual(len(rows), 7)
        data = json.loads(read(os.path.join(self.out, "shortlist.json")))
        self.assertEqual(data["verdict"], "PARTIAL")
        self.assertEqual([p["amount"] for p in data["price_check"]["mismatched"]], [29.0])
        self.assertIsNone(data["price_check"]["free_conflict"])  # "no free plan" vs a site with a free trial is fine
        self.assertEqual(data["domain"], "pipedrive.com")


class TestTeamTotals(unittest.TestCase):
    """Seen in a live ChatGPT answer: team totals must not be read as list prices or mismatches."""

    def test_totals_and_units(self):
        t = ("- **Price**: $12 per user/month (billed annually)\n"
             "- **Estimated cost for 10 users**: ~$1,440 per year or $120/month (annual billing).")
        got = [(p["amount"], p["period"], p["total"]) for p in sp.prices(t)]
        self.assertEqual(got, [(12.0, "month", False), (1440.0, "year", True), (120.0, "month", True)])

    def test_totals_are_not_mismatches(self):
        quoted = sp.prices("$12 per user/month. Estimated cost for 10 users: ~$1,440 per year or $120/month.")
        bad, _ = sr.compare_prices(quoted, [{"amount": 12.0}])
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
