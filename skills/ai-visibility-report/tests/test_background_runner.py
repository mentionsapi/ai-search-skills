"""Tests for the background-check runner in the shared client (scripts/_mentionsapi.py).

Nothing here touches the network: urllib.request.urlopen is replaced by a scripted fake and
time.sleep is recorded instead of slept.
"""
import argparse
import contextlib
import email.message
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)

import _mentionsapi as m  # noqa: E402

SKILL = "ai-visibility-report"
ENGINES = ["chatgpt", "gemini", "perplexity", "ai_overview", "ai_mode", "bing_copilot"]


def answer(query="best crm for a ten person sales team", brand="Northwind CRM", answered=6, cost=None,
           balance=135, check_id="chk_aaaaaaaaaaaaaaaaaaaaaaaaaa"):
    """A /v1/check all_live body: `answered` engines returned an answer, the rest are under errors."""
    providers = {e: {"mentioned": i % 2 == 0, "rank": (i + 1 if i % 2 == 0 else None), "context": "",
                     "citations": [], "retrieved": [], "fan_out": []}
                 for i, e in enumerate(ENGINES[:answered])}
    errors = {e: {"error": "upstream_unavailable", "message": "The engine did not return an answer."}
              for e in ENGINES[answered:]}
    cost = round(165 * answered / 6) if cost is None else cost
    return {"id": check_id, "mode": "all_live", "query": query, "brand": brand, "providers": providers,
            "errors": errors, "created_at": "2026-12-01T09:00:00.000Z", "duration_ms": 91000,
            "cost_cents": cost, "balance_after_cents": balance, "cost_credits": cost,
            "balance_credits": balance}


def running(check_id):
    return {"status": "running", "check_id": check_id, "mode": "all_live", "retry_after_seconds": 10,
            "result_url": f"/v1/check/{check_id}", "message": "The check is still running."}


class _Resp:
    def __init__(self, status, body, headers):
        self.status, self._body, self.headers = status, body, headers

    def read(self):
        return json.dumps(self._body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeAPI:
    """Scripted stand-in for urllib.request.urlopen.

    post: list of replies used in order (the last one repeats). get: {check_id: [replies]}.
    A reply is (status, body) or (status, body, {header: value}); "down" raises a network error.
    """

    def __init__(self, post=(), get=None):
        self.post, self.get = list(post), {k: list(v) for k, v in (get or {}).items()}
        self.calls = []
        self.events = []  # "started" for each POST that got a check going, "answered" for each result
        self.on_call = None

    def _next(self, replies):
        return replies.pop(0) if len(replies) > 1 else replies[0]

    def __call__(self, req, timeout=None):
        method, url = req.get_method(), req.full_url
        if not url.startswith("http://127.0.0.1:9/"):
            raise AssertionError(f"test tried to reach {url}")
        path = url[len("http://127.0.0.1:9"):]
        headers = {k.lower(): v for k, v in req.header_items()}
        body = json.loads(req.data.decode()) if req.data else None
        self.calls.append({"method": method, "path": path, "headers": headers, "body": body})
        if self.on_call:
            self.on_call(self.calls[-1])
        if method == "POST":
            reply = self._next(self.post)
        else:
            check_id = path.split("/v1/check/")[1].split("?")[0]
            if check_id not in self.get:
                reply = (404, {"error": {"code": "not_found", "message": "No check with that id."}})
            else:
                reply = self._next(self.get[check_id])
        if reply == "down":
            raise urllib.error.URLError("connection refused")
        status, payload = reply[0], reply[1]
        if status in (200, 202) and method == "POST":
            self.events.append("started")
        if status == 200 and "providers" in payload:
            self.events.append("answered")
        msg = email.message.Message()
        for k, v in (reply[2] if len(reply) > 2 else {}).items():
            msg[k] = str(v)
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "error", msg, io.BytesIO(json.dumps(payload).encode()))
        return _Resp(status, payload, msg)

    def count(self, method):
        return sum(1 for c in self.calls if c["method"] == method)


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "run")
        self.sleeps = []
        self._patches = [
            mock.patch.object(m, "API", "http://127.0.0.1:9"),
            mock.patch.object(m.time, "sleep", self.sleeps.append),
            mock.patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test_not_a_real_key"}),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.tmp.cleanup()

    def args(self, **kw):
        base = {"dry_run": False, "max_credits": 300, "region": "us", "no_cache": False}
        base.update(kw)
        return argparse.Namespace(**base)

    def calls(self, n=1, brand="Northwind CRM"):
        qs = ["best crm for a ten person sales team", "which crm is easiest to set up for a small agency",
              "crm with built in invoicing for freelancers", "top rated crm for real estate teams"]
        return [m.make_call(q, brand, "all_live", tag=SKILL) for q in qs[:n]]

    def run_plan(self, api, calls, **kw):
        err = io.StringIO()
        args = kw.pop("args", None) or self.args()
        with mock.patch.object(m.urllib.request, "urlopen", api), contextlib.redirect_stderr(err):
            res = m.run_plan_background(calls, args, SKILL, self.out, **kw)
        return res, err.getvalue()

    def state(self):
        path = os.path.join(self.out, ".mentionsapi-cache", "checks.json")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def saved_files(self):
        d = os.path.join(self.out, ".mentionsapi-cache")
        return sorted(f for f in os.listdir(d) if f != "checks.json") if os.path.isdir(d) else []


class TestBackgroundRunner(RunnerCase):
    def test_answer_ready_at_once(self):
        api = FakeAPI(post=[(200, answer())])
        res, err = self.run_plan(api, self.calls(1))
        self.assertEqual((api.count("POST"), api.count("GET")), (1, 0))
        self.assertEqual(res.spent, 165)
        self.assertEqual(res.balance, 135)
        self.assertEqual(len(res), 1)
        self.assertEqual(len(dict(m.slots(res[0][1]))), 6)
        self.assertEqual(len(self.saved_files()), 1)
        self.assertEqual(self.state(), {})
        self.assertIn("Credits charged this run: 165. Balance: 135.", err)
        sent = api.calls[0]
        self.assertEqual(sent["headers"]["prefer"], "respond-async, wait=0")
        self.assertTrue(sent["headers"]["idempotency-key"].startswith("skill-ai-visibility-report-"))
        self.assertLessEqual(len(sent["headers"]["idempotency-key"]), 200)
        self.assertEqual(sent["headers"]["x-mentionsapi-client"], "skill/ai-visibility-report")
        self.assertEqual(sent["body"]["mode"], "all_live")
        self.assertEqual(sent["body"]["region"], "us")
        with open(os.path.join(self.out, "mentionsapi_raw.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_running_then_collected(self):
        cid = "chk_bbbbbbbbbbbbbbbbbbbbbbbbbb"
        api = FakeAPI(post=[(202, running(cid), {"Retry-After": "10"})],
                      get={cid: [(202, running(cid)), (200, answer(check_id=cid))]})
        seen = []

        def on_call(call):  # the id must be on disk before the first GET goes out
            if call["method"] == "GET":
                seen.append(dict(self.state()))
        api.on_call = on_call
        res, err = self.run_plan(api, self.calls(1))
        self.assertEqual((api.count("POST"), api.count("GET")), (1, 2))
        self.assertEqual([v["check_id"] for v in seen[0].values()], [cid])
        self.assertIn(f"/v1/check/{cid}?wait=", api.calls[1]["path"])
        self.assertEqual(res.spent, 165)
        self.assertEqual(self.state(), {})  # cleared once the answer is saved
        self.assertEqual(len(self.saved_files()), 1)
        self.assertNotIn("still running", err)

    def test_interrupted_run_is_collected_not_bought_again(self):
        cid = "chk_cccccccccccccccccccccccccc"
        first = FakeAPI(post=[(202, running(cid))], get={cid: [(202, running(cid))]})
        res, err = self.run_plan(first, self.calls(1), patience=-1)
        self.assertEqual(res[0][1]["_state"], "running")
        self.assertEqual(res.still_running, 1)
        self.assertEqual(res.spent, 0)
        self.assertIn("1 check(s) are still running", err)
        self.assertIn("Re-run the same command to collect them; that costs nothing extra.", err)
        self.assertEqual([v["check_id"] for v in self.state().values()], [cid])

        second = FakeAPI(post=[(500, {"error": "the test must not start a new check"})],
                         get={cid: [(200, answer(check_id=cid))]})
        res, err = self.run_plan(second, self.calls(1))
        self.assertEqual(second.count("POST"), 0)
        self.assertEqual(second.count("GET"), 1)
        self.assertEqual((res.collected, res.spent, res.still_running), (1, 0, 0))
        self.assertIn("1 was started by an earlier run and will be collected, not bought again.", err)
        self.assertEqual(len(dict(m.slots(res[0][1]))), 6)
        self.assertEqual(self.state(), {})

    def test_out_of_credits_arrives_as_the_check_result(self):
        c1, c2 = "chk_dddddddddddddddddddddddddd", "chk_eeeeeeeeeeeeeeeeeeeeeeeeee"
        broke = {"error": "insufficient_balance", "message": "Not enough credits.", "balance_cents": 135,
                 "required_cents": 165, "balance_credits": 135, "required_credits": 165,
                 "top_up_url": "https://mentionsapi.com/app/billing", "check_id": c2}
        api = FakeAPI(post=[(202, running(c1)), (202, running(c2))],
                      get={c1: [(200, answer(check_id=c1))], c2: [(402, broke)]})
        res, err = self.run_plan(api, self.calls(3), parallel=1, args=self.args(max_credits=495))
        self.assertEqual(api.count("POST"), 2)  # the third check is never started
        self.assertEqual(len(dict(m.slots(res[0][1]))), 6)
        self.assertEqual(res[1][1]["_state"], "out_of_credits")
        self.assertEqual(res[2][1]["_state"], "not_run")
        self.assertEqual(res.out_of_credits, {"balance": 135, "required": 165})
        self.assertEqual(res.spent, 165)
        self.assertIn("Out of MentionsAPI credits (135 left, 165 needed).", err)
        self.assertIn("https://mentionsapi.com/app/billing", err)
        self.assertEqual(len(self.saved_files()), 1)  # what was captured is kept

        # After a top-up the same command starts the refused check as a new one (a new key).
        again = FakeAPI(post=[(200, answer())])
        res, _ = self.run_plan(again, self.calls(3), parallel=1, args=self.args(max_credits=495))
        self.assertEqual(again.count("POST"), 2)
        self.assertEqual(res.reused, 1)
        refused_key = api.calls[2]["headers"]["idempotency-key"]
        self.assertNotIn(refused_key, [c["headers"]["idempotency-key"] for c in again.calls])

    def test_out_of_credits_reads_the_older_field_names(self):
        cid = "chk_ffffffffffffffffffffffffff"
        broke = {"error": "insufficient_balance", "balance_cents": 20, "required_cents": 165, "check_id": cid}
        api = FakeAPI(post=[(202, running(cid))], get={cid: [(402, broke)]})
        res, err = self.run_plan(api, self.calls(1))
        self.assertEqual(res.out_of_credits, {"balance": 20, "required": 165})
        self.assertIn("(20 left, 165 needed)", err)

    def test_throttled_request_waits_and_keeps_the_same_check(self):
        cid = "chk_gggggggggggggggggggggggggg"
        limit = {"error": {"code": "rate_limited", "message": "Rate limit exceeded. Retry in 7s."}}
        api = FakeAPI(post=[(429, limit, {"Retry-After": "7"}), (202, running(cid))],
                      get={cid: [(200, answer(check_id=cid))]})
        res, err = self.run_plan(api, self.calls(1))
        self.assertEqual(api.count("POST"), 2)
        keys = [c["headers"]["idempotency-key"] for c in api.calls if c["method"] == "POST"]
        self.assertEqual(keys[0], keys[1])
        self.assertTrue(any(6 < s <= 7 for s in self.sleeps), self.sleeps)
        self.assertEqual(res.spent, 165)

    def test_check_refused_by_the_rate_limit_is_started_again_as_a_new_check(self):
        c1, c2 = "chk_hhhhhhhhhhhhhhhhhhhhhhhhhh", "chk_iiiiiiiiiiiiiiiiiiiiiiiiii"
        limited = {"error": {"code": "rate_limited",
                             "message": "Rate limit exceeded for mode 'all_live'. Retry in 12s."},
                   "check_id": c1}
        api = FakeAPI(post=[(202, running(c1)), (202, running(c2))],
                      get={c1: [(429, limited)], c2: [(200, answer(check_id=c2))]})
        res, err = self.run_plan(api, self.calls(1))
        keys = [c["headers"]["idempotency-key"] for c in api.calls if c["method"] == "POST"]
        self.assertEqual(len(keys), 2)
        self.assertNotEqual(keys[0], keys[1])
        self.assertTrue(any(11 < s <= 12 for s in self.sleeps), self.sleeps)
        self.assertEqual(res.spent, 165)
        self.assertEqual(len(dict(m.slots(res[0][1]))), 6)

    def test_network_failure_on_start_resends_with_the_same_key(self):
        cid = "chk_jjjjjjjjjjjjjjjjjjjjjjjjjj"
        api = FakeAPI(post=["down", (202, running(cid))], get={cid: [(200, answer(check_id=cid))]})
        res, _ = self.run_plan(api, self.calls(1))
        keys = [c["headers"]["idempotency-key"] for c in api.calls if c["method"] == "POST"]
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(res.spent, 165)

    def test_network_failure_while_collecting_keeps_the_check(self):
        cid = "chk_kkkkkkkkkkkkkkkkkkkkkkkkkk"
        api = FakeAPI(post=[(202, running(cid))], get={cid: ["down", "down", (200, answer(check_id=cid))]})
        res, _ = self.run_plan(api, self.calls(1))
        self.assertEqual(api.count("POST"), 1)
        self.assertEqual(res.spent, 165)

    def test_a_refused_check_says_why_and_the_run_carries_on(self):
        refused = (400, {"error": {"code": "region_not_supported_for_mode",
                                   "message": "mode:grok_live is not available for region 'is'."}})
        cid = "chk_rrrrrrrrrrrrrrrrrrrrrrrrrr"
        api = FakeAPI(post=[refused, (202, running(cid))], get={cid: [(200, answer(check_id=cid))]})
        res, err = self.run_plan(api, self.calls(2), args=self.args(max_credits=330))
        self.assertIn("1/2 no answer: HTTP 400 region_not_supported_for_mode", err)
        self.assertIn("not available for region 'is'", err)
        self.assertEqual(res[0][1]["_state"], "failed")
        self.assertIn("providers", res[1][1])
        self.assertEqual(res.spent, 165)

    def test_bad_key_stops_the_run(self):
        api = FakeAPI(post=[(401, {"error": {"code": "unauthorized", "message": "Invalid API key."}})])
        res, err = self.run_plan(api, self.calls(2), args=self.args(max_credits=330))
        self.assertEqual(api.count("POST"), 1)
        self.assertIn("rejected the key (401)", res.stopped)
        self.assertIn("rejected the key (401)", err)
        self.assertEqual([r["_state"] for _, r in res], ["not_run", "not_run"])
        self.assertEqual(self.saved_files(), [])

    def test_partial_answer_is_charged_in_proportion(self):
        api = FakeAPI(post=[(200, answer(answered=4))])
        res, err = self.run_plan(api, self.calls(1))
        self.assertEqual(res.spent, 110)
        self.assertEqual(sorted(m.slot_errors(res[0][1])), ["ai_mode", "bing_copilot"])
        self.assertIn("4 engine(s) answered, 2 gave no answer (110 credits).", err)

    def test_cost_falls_back_to_the_older_field(self):
        body = answer()
        del body["cost_credits"], body["balance_credits"]
        res, _ = self.run_plan(FakeAPI(post=[(200, body)]), self.calls(1))
        self.assertEqual((res.spent, res.balance), (165, 135))

    def test_no_engine_answered_is_not_saved_and_is_asked_again(self):
        api = FakeAPI(post=[(200, answer(answered=0))])
        res, _ = self.run_plan(api, self.calls(1))
        self.assertEqual(res.spent, 0)
        self.assertEqual(self.saved_files(), [])
        again = FakeAPI(post=[(200, answer())])
        res, _ = self.run_plan(again, self.calls(1))
        self.assertEqual(again.count("POST"), 1)
        self.assertNotEqual(api.calls[0]["headers"]["idempotency-key"],
                            again.calls[0]["headers"]["idempotency-key"])
        self.assertEqual(res.spent, 165)

    def test_saved_result_is_reused(self):
        self.run_plan(FakeAPI(post=[(200, answer())]), self.calls(1))
        quiet = FakeAPI(post=[(500, {"error": "the test must not call the API"})])
        res, err = self.run_plan(quiet, self.calls(1))
        self.assertEqual(quiet.calls, [])
        self.assertEqual((res.reused, res.spent), (1, 0))
        self.assertTrue(res[0][1]["_from_local_cache"])
        self.assertIn("1 of these already has a saved result in this folder and won't be charged again", err)

    def test_no_cache_starts_a_new_check_with_a_new_key(self):
        first = FakeAPI(post=[(200, answer())])
        self.run_plan(first, self.calls(1))
        fresh = FakeAPI(post=[(200, answer())])
        res, _ = self.run_plan(fresh, self.calls(1), args=self.args(no_cache=True))
        self.assertEqual(fresh.count("POST"), 1)
        self.assertEqual(res.spent, 165)
        self.assertNotEqual(first.calls[0]["headers"]["idempotency-key"],
                            fresh.calls[0]["headers"]["idempotency-key"])

    def test_idempotency_key_is_stable_per_folder_and_request(self):
        payload = m.check_payload(self.calls(1)[0], "us")
        a = m.idempotency_key(SKILL, self.out, payload)
        self.assertEqual(a, m.idempotency_key(SKILL, self.out, dict(payload)))
        self.assertNotEqual(a, m.idempotency_key(SKILL, self.out + "-2027-01-05", payload))
        self.assertNotEqual(a, m.idempotency_key(SKILL, self.out, dict(payload, region="gb")))
        self.assertNotEqual(a, m.idempotency_key(SKILL, self.out, payload, attempt=1))
        self.assertNotEqual(a, m.idempotency_key(SKILL, self.out, payload, nonce="1"))

    def test_region_can_be_set_per_call(self):
        call = dict(self.calls(1)[0], region="gb")
        api = FakeAPI(post=[(200, answer())])
        self.run_plan(api, [call])
        self.assertEqual(api.calls[0]["body"]["region"], "gb")

    def test_dry_run_spends_nothing(self):
        api = FakeAPI(post=[(500, {})])
        res, err = self.run_plan(api, self.calls(2), args=self.args(dry_run=True))
        self.assertIsNone(res)
        self.assertEqual(api.calls, [])
        self.assertIn("2 MentionsAPI call(s), ~330 credits", err)
        self.assertIn("Dry run: nothing spent.", err)
        self.assertFalse(os.path.exists(self.out))

    def test_over_the_cap_exits_3_and_names_the_flag(self):
        api = FakeAPI(post=[(500, {})])
        with self.assertRaises(SystemExit) as cm:
            err = io.StringIO()
            with mock.patch.object(m.urllib.request, "urlopen", api), contextlib.redirect_stderr(err):
                m.run_plan_background(self.calls(2), self.args(), SKILL, self.out)
        self.assertEqual(cm.exception.code, 3)
        self.assertEqual(api.calls, [])
        self.assertIn("over --max-credits 300. To run it, add --max-credits 330.", err.getvalue())

    def test_no_key_exits_2_with_the_signup_link(self):
        api = FakeAPI(post=[(500, {})])
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"MENTIONSAPI_KEY": "", "MENTIONSAPI_API_KEY": ""}), \
                mock.patch.object(m.urllib.request, "urlopen", api), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as cm:
            m.run_plan_background(self.calls(1), self.args(), SKILL, self.out)
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(api.calls, [])
        self.assertIn("utm_campaign=ai-visibility-report", err.getvalue())

    def test_checks_are_sent_in_small_waves(self):
        ids = [f"chk_{c * 26}" for c in "lmno"]
        api = FakeAPI(post=[(202, running(i)) for i in ids],
                      get={i: [(202, running(i)), (200, answer(check_id=i))] for i in ids})
        res, _ = self.run_plan(api, self.calls(4), parallel=2, args=self.args(max_credits=660))
        self.assertEqual(api.count("POST"), 4)
        self.assertEqual(res.spent, 660)
        open_now, most = 0, 0
        for event in api.events:  # never more than two started and not yet collected
            open_now += 1 if event == "started" else -1
            most = max(most, open_now)
        self.assertEqual(most, 2)
        self.assertEqual(open_now, 0)

    def test_new_checks_are_paced_under_the_per_minute_limit(self):
        with mock.patch.object(m.time, "monotonic", lambda: 1000.0):
            pacer = m._Pacer()
            for _ in range(m.PACE_PER_MINUTE["all_live"]):
                pacer.wait("all_live")
            self.assertEqual(self.sleeps, [])
            pacer.wait("all_live")   # one more all_live check inside the same minute has to wait
            self.assertEqual(self.sleeps, [60.0])
            pacer.wait("grok_live")  # another mode has its own allowance
            self.assertEqual(self.sleeps, [60.0])

    def test_ctrl_c_keeps_the_check_so_the_next_run_collects_it(self):
        cid = "chk_" + "p" * 26
        api = FakeAPI(post=[(202, running(cid))], get={cid: [(202, running(cid))]})

        def stop(call):
            if call["method"] == "GET":
                raise KeyboardInterrupt

        api.on_call = stop
        err = io.StringIO()
        with mock.patch.object(m.urllib.request, "urlopen", api), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as cm:
            m.run_plan_background(self.calls(1), self.args(), SKILL, self.out)
        self.assertEqual(cm.exception.code, 130)
        self.assertIn("Interrupted. Nothing is lost", err.getvalue())
        self.assertEqual([v["check_id"] for v in self.state().values()], [cid])

        again = FakeAPI(post=[(500, {})], get={cid: [(200, answer(check_id=cid))]})
        res, err = self.run_plan(again, self.calls(1))
        self.assertEqual((again.count("POST"), again.count("GET")), (0, 1))
        self.assertEqual((res.collected, res.spent), (1, 0))  # paid for by the run that started it
        self.assertEqual(len(dict(m.slots(res[0][1]))), 6)
        self.assertEqual(self.state(), {})


class TestClientBasics(RunnerCase):
    def test_grok_is_priced_and_labelled(self):
        self.assertEqual(m.COST["grok_live"], 35)
        self.assertEqual(m.LABEL["grok_live"], "Grok")
        self.assertEqual(m.SLOT_LABEL["grok"], "Grok")
        call = m.make_call("best crm for a ten person sales team", "Northwind CRM", "grok_live")
        self.assertEqual(m.call_cost(call), 35)
        self.assertEqual(m.plan_cost([call, m.make_call("q", "b", "all_live")]), 200)

    def test_out_of_credits_message_prefers_the_credit_fields(self):
        self.assertIn("(135 left, 165 needed)",
                      m.out_of_credits_message({"balance_credits": 135, "required_credits": 165,
                                                "balance_cents": 1, "required_cents": 2}))
        self.assertIn("(40 left, 165 needed)",
                      m.out_of_credits_message({"balance_cents": 40, "required_cents": 165}))
        self.assertIn("(? left, ? needed)", m.out_of_credits_message({}))

    def test_direct_check_reports_out_of_credits_in_credits(self):
        broke = {"error": "insufficient_balance", "balance_credits": 135, "required_credits": 165}
        api = FakeAPI(post=[(402, broke)])
        with mock.patch.object(m.urllib.request, "urlopen", api), self.assertRaises(m.StopRun) as cm:
            m.check("lvk_test_not_a_real_key", self.calls(1)[0], skill=SKILL)
        self.assertIn("(135 left, 165 needed)", str(cm.exception))

    def test_version(self):
        self.assertEqual(m.CLIENT_VERSION, "1.2.0")


if __name__ == "__main__":
    unittest.main()
