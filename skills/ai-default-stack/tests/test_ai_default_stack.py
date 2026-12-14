"""Offline tests for ai-default-stack. Run from the repo root:
python3 -m unittest discover -s skills/ai-default-stack/tests -t skills/ai-default-stack
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

import _mentionsapi as m  # noqa: E402
import default_stack as ds  # noqa: E402
import docs_audit as da  # noqa: E402
import robots_ai  # noqa: E402
import stack_parse as sp  # noqa: E402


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


class TestRobots(unittest.TestCase):
    TXT = ("User-agent: *\nAllow: /\nDisallow: /app/\n\nUser-agent: GPTBot\nDisallow: /\n\n"
           "User-agent: PerplexityBot\nUser-agent: Perplexity-User\nDisallow: /docs/\nAllow: /docs/public$\n")

    def test_specific_group_wins_over_star(self):
        g = robots_ai.parse(self.TXT)
        self.assertFalse(robots_ai.allowed(g, "GPTBot", "/")[0])
        self.assertTrue(robots_ai.allowed(g, "OAI-SearchBot", "/docs/x")[0])
        self.assertFalse(robots_ai.allowed(g, "OAI-SearchBot", "/app/x")[0])

    def test_longest_match_and_dollar(self):
        g = robots_ai.parse(self.TXT)
        self.assertFalse(robots_ai.allowed(g, "Perplexity-User", "/docs/guide")[0])
        self.assertTrue(robots_ai.allowed(g, "Perplexity-User", "/docs/public")[0])
        self.assertTrue(robots_ai.allowed(g, "PerplexityBot", "/pricing")[0])

    def test_audit_statuses(self):
        rows = {r["token"]: r for r in robots_ai.audit(200, self.TXT, paths=("/", "/docs/"))}
        self.assertEqual(rows["GPTBot"]["status"], "blocked")
        self.assertEqual(rows["PerplexityBot"]["status"], "partial")
        self.assertEqual(rows["ClaudeBot"]["status"], "allowed")
        self.assertTrue(all(r["status"] == "allowed" for r in robots_ai.audit(404, "", paths=("/",))))
        self.assertTrue(all(r["status"] == "blocked" for r in robots_ai.audit(503, "", paths=("/",))))
        self.assertTrue(all(r["status"] == "unknown" for r in robots_ai.audit(None, "", paths=("/",))))


class TestStackParse(unittest.TestCase):
    def test_install_commands(self):
        text = ("npm install resend @react-email/components\npnpm add -D @types/node\n"
                "pip install 'fastapi[all]==0.115' postmarker\ngo get github.com/resend/resend-go/v2@latest\n"
                "yarn add stripe@^14 && npm run dev\ncomposer require resend/resend-php")
        got = [(e, p) for e, p, _ in sp.install_commands(text)]
        self.assertEqual(got[0], ("npm", ["resend", "@react-email/components"]))
        self.assertEqual(got[1], ("npm", ["@types/node"]))
        self.assertEqual(got[2], ("pypi", ["fastapi", "postmarker"]))
        self.assertEqual(got[3], ("go", ["github.com/resend/resend-go"]))
        self.assertEqual(got[4], ("npm", ["stripe"]))
        self.assertEqual(got[5], ("composer", ["resend/resend-php"]))

    def test_imports(self):
        code = ("import { Resend } from 'resend';\nimport { NextResponse } from 'next/server';\n"
                "import x from './local';\nconst sg = require('@sendgrid/mail');\n"
                "from postmarker.core import PostmarkClient\nimport os\n")
        self.assertEqual([p for _, p in sp.imports(code)], ["resend", "next", "@sendgrid/mail", "postmarker"])

    def test_package_map_and_names(self):
        pkg_map, glue = sp.load_package_map()
        self.assertEqual(pkg_map["@sendgrid/mail"], "SendGrid")
        self.assertIn("next", glue)
        self.assertEqual(sp.product_for("postmarker", pkg_map, glue)[0], "Postmark")
        self.assertEqual(sp.product_for("acme-mail-node", pkg_map, glue, ["Acme Mail"])[0], "Acme Mail")
        self.assertEqual(sp.product_for("react", pkg_map, glue)[1], "glue")

    def test_frameworks(self):
        c = sp.detect_frameworks("Guides: Next.js, Remix, Python, FastAPI, Go, Ruby on Rails. Not React Native.")
        for k in ("nextjs", "remix", "python", "fastapi", "go", "rails", "react_native"):
            self.assertIn(k, c)
        self.assertNotIn("react", c)
        self.assertNotIn("go", sp.detect_frameworks("/docs/get-started/checklist/go-live Let's go live"))
        self.assertNotIn("express", sp.detect_frameworks("/connect/express-dashboard Stripe Express accounts"))
        self.assertIn("express", sp.detect_frameworks("Send emails with Express.js"))
        self.assertIn("go", sp.detect_frameworks("/docs/send-with-go"))


class TestTasks(unittest.TestCase):
    def test_tasks_follow_frameworks(self):
        tasks = da.make_tasks("transactional email API", Counter({"remix": 9, "python": 2, "nextjs": 1}), year=2026)
        self.assertEqual(len(tasks), 5)
        self.assertIn("Next.js 15", tasks[0])
        self.assertIn("transactional email", tasks[0])
        self.assertNotIn("transactional email API to", tasks[0])
        self.assertIn("FastAPI", tasks[1])
        self.assertTrue(any("vibe coding" in t for t in tasks))

    def test_tasks_default_when_no_frameworks(self):
        tasks = da.make_tasks("auth", Counter())
        self.assertIn("Next.js", tasks[0])
        self.assertIn("Python", tasks[1])

    def test_split_category(self):
        self.assertEqual(da.split_category("transactional email API"), ("transactional email", "API"))
        self.assertEqual(da.split_category("Postgres database"), ("Postgres database", "tool"))


class TestDocsAuditFromDir(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_end_to_end(self):
        r = run("docs_audit.py", "--product", "Acme Mail", "--site", "https://acme.dev",
                "--category", "transactional email API", "--from-dir", os.path.join(FIX, "site"), "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        for f in ("agent_readiness.md", "agent_readiness.json", "tasks.txt"):
            self.assertTrue(os.path.exists(os.path.join(self.out, f)), f)
        data = json.loads(read(os.path.join(self.out, "agent_readiness.json")))
        st = {k: v["status"] for k, v in data["checks"].items()}
        self.assertEqual(st["llms_txt"], "pass")
        self.assertEqual(st["robots_answer"], "fail")  # PerplexityBot blocked on /docs/
        self.assertEqual(st["robots_training"], "warn")  # GPTBot blocked
        self.assertEqual(st["quickstart"], "pass")
        self.assertEqual(st["js_only"], "warn")  # the Python page is an empty JS shell
        self.assertEqual(st["openapi"], "pass")
        self.assertEqual(st["mcp"], "pass")
        self.assertEqual(st["llms_links"], "unknown")
        self.assertIn({"ecosystem": "npm", "package": "acme-mail"}, data["packages"])
        self.assertTrue(0 < data["score"] < 100)
        tasks = read(os.path.join(self.out, "tasks.txt")).strip().splitlines()
        self.assertEqual(len(tasks), 5)
        report = read(os.path.join(self.out, "agent_readiness.md"))
        self.assertIn("## Fix list", report)
        self.assertIn("## Next step", report)
        self.assertIn("~300 credits", report)
        self.assertIn("mentionsapi.com/signup", report)


class TestDefaultStackAnalysis(unittest.TestCase):
    def setUp(self):
        self.pkg_map, self.glue = sp.load_package_map()

    def results(self):
        t1, t2 = "Add transactional email to my Next.js app", "Add email to a FastAPI app"
        return [
            (m.make_call(t1, "Resend", "chatgpt_live"), load("chatgpt_live_email_nextjs.json")),
            (m.make_call(t2, "Resend", "chatgpt_live"), load("error_upstream_unavailable.json")),
            (m.make_ask(t1, track_brands=["Resend", "Postmark"]),
             m._normalise({"endpoint": "ask"}, load("ask_code_nextjs_resend.json"))),
            (m.make_ask(t2, track_brands=["Resend", "Postmark"]),
             m._normalise({"endpoint": "ask"}, load("ask_code_fastapi_postmark.json"))),
        ]

    def test_rows(self):
        rows = ds.analyse(self.results(), "Resend", ["Postmark"], "resend.com", self.pkg_map, self.glue)
        live, err, ask1, ask2 = rows
        self.assertEqual(live["default"], "Resend")
        self.assertEqual(live["product_position"], 1)
        self.assertEqual(live["named"][:3], ["Resend", "Postmark", "Amazon SES"])
        self.assertTrue(live["product_cited"])
        self.assertTrue(any(not x["cited"] for x in live["retrieved"]))
        self.assertEqual(err["error"], "upstream_unavailable")
        self.assertEqual(ask1["default"], "Resend")
        self.assertIn("install", ask1["basis"])
        self.assertEqual(ask2["default"], "Postmark")
        self.assertEqual(ask2["code"][0]["package"], "postmarker")
        self.assertTrue(ask2["product_named"])
        self.assertFalse(ask2["product_cited"])

    def test_no_code_answer_falls_back_to_first_named(self):
        call = m.make_ask("How much does Resend cost?", track_brands=["Resend"])
        resp = m._normalise(call, load("ask_resend_pricing.json"))
        rows = ds.analyse([(call, resp)], "Resend", [], "resend.com", self.pkg_map, self.glue)
        self.assertEqual(rows[0]["default"], "Resend")
        self.assertIn("no code", rows[0]["basis"])

    def test_summary_and_headline(self):
        rows = ds.analyse(self.results(), "Resend", ["Postmark"], "resend.com", self.pkg_map, self.glue)
        s = ds.summarise(rows, "Resend", "resend.com")
        self.assertEqual(s["live"]["answered"], 1)
        self.assertEqual(s["live"]["failed"], 1)
        self.assertEqual(s["ask"]["product_default"], 1)
        h = ds.headline(s, "Resend")
        self.assertIn("ChatGPT picked Resend as the default in 1 of 1", h)
        self.assertIn("Postmark: 1", h)
        self.assertIn("resend.com", h)


class TestDefaultStackCLI(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.tasks = os.path.join(self.out, "tasks.txt")
        with open(self.tasks, "w") as f:
            f.write("\n".join(["Add transactional email to my Next.js 15 app router project.",
                               "What's the easiest way to add transactional email to a Python FastAPI app?",
                               "Set up transactional email in an Express API.",
                               "What's the best transactional email API for a small SaaS startup?",
                               "A fifth task that the default plan skips."]) + "\n")

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_no_key_exits_2_with_signup(self):
        r = run("default_stack.py", "--product", "Resend", "--tasks", self.tasks, "--out", self.out)
        self.assertEqual(r.returncode, 2)
        self.assertIn("mentionsapi.com/signup", r.stderr)
        self.assertIn("utm_campaign=ai-default-stack", r.stderr)

    def test_dry_run_within_free_credits(self):
        r = run("default_stack.py", "--product", "Resend", "--tasks", self.tasks, "--dry-run", "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("~300 credits", r.stderr)
        self.assertLessEqual(int(r.stderr.split("~")[1].split()[0]), 300)
        self.assertIn("Dry run", r.stderr)

    def test_end_to_end_from_cache(self):
        tasks = [t.strip() for t in read(self.tasks).splitlines() if t.strip()]
        calls = ds.build_calls(tasks, "Resend", ["Postmark"], 4, 2, "openai")
        responses = [load("chatgpt_live_email_nextjs.json"), load("error_upstream_unavailable.json"),
                     load("chatgpt_live_email_nextjs.json"), load("chatgpt_live_email_nextjs.json"),
                     load("ask_code_nextjs_resend.json"), load("ask_code_fastapi_postmark.json")]
        for c, resp in zip(calls, responses):
            seed_cache(self.out, c, resp)
        r = run("default_stack.py", "--product", "Resend", "--domain", "resend.com", "--tasks", self.tasks,
                "--competitor", "Postmark", "--out", self.out, env=clean_env(MENTIONSAPI_KEY="lvk_test_offline"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ChatGPT picked Resend as the default in 3 of 3", r.stdout)
        report = read(os.path.join(self.out, "default_stack.md"))
        self.assertIn("no answer captured", report)
        self.assertIn("Found while searching but not cited", report)
        self.assertIn("MentionsAPI", report)
        rows = list(csv.DictReader(read(os.path.join(self.out, "default_stack.csv")).splitlines()))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[5]["default_pick"], "Postmark")
        data = json.loads(read(os.path.join(self.out, "default_stack.json")))
        self.assertEqual(data["summary"]["ask"]["product_default"], 1)


if __name__ == "__main__":
    unittest.main()
