"""Smoke tests for the mentions-full handler. No network — urlopen is mocked."""

import io
import json
import os
import sys
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import handler  # noqa: E402


def _mock_response(body):
    cm = MagicMock()
    cm.__enter__.return_value.read.return_value = body
    return cm


def _req(mock_urlopen):
    return mock_urlopen.call_args[0][0]


def _sent_body(mock_urlopen):
    return json.loads(_req(mock_urlopen).data.decode("utf-8"))


def _http(code, body, headers=None):
    return urllib.error.HTTPError(
        "https://api.mentionsapi.com/v1/x", code, "x", headers or {}, io.BytesIO(json.dumps(body).encode())
    )


def _ok(body):
    return _mock_response(json.dumps(body).encode("utf-8"))


RUNNING = {"status": "running", "check_id": "chk_1", "retry_after_seconds": 10}
DONE = {"id": "chk_1", "providers": {"chatgpt": {"mentioned": True}}}


class Clock:
    """Stands in for handler.time: sleeping moves the clock, nothing really waits."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Offline(unittest.TestCase):
    """Runs a call against scripted answers and records every request."""

    def call(self, fn, answers, *args, **kwargs):
        self.clock = Clock()
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}), patch.object(
            handler, "time", self.clock
        ), patch.object(handler.urllib.request, "urlopen", side_effect=answers) as mock:
            result = fn(*args, **kwargs)
        self.requests = [c[0][0] for c in mock.call_args_list]
        self.methods = [r.get_method() for r in self.requests]
        return result

    def body(self):
        return json.loads(self.requests[0].data.decode("utf-8"))


class TestAuth(unittest.TestCase):
    def test_missing_key_returns_auth_required(self):
        with patch.dict(os.environ, {}, clear=True):
            result = handler.check_mentions(query="q", brand="b")
        self.assertEqual(result["error"], "auth_required")
        self.assertIn("MENTIONSAPI_KEY", result["detail"])
        self.assertEqual(result["signup_url"], "https://mentionsapi.com/signup")


class TestInputValidation(unittest.TestCase):
    def test_check_requires_query_and_brand(self):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            self.assertEqual(handler.check_mentions(query="", brand="b")["error"], "invalid_argument")

    def test_compare_requires_query_a_and_brand_a(self):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            self.assertEqual(
                handler.compare_mentions(query_a="", brand_a="b")["error"], "invalid_argument"
            )

    @patch("handler.urllib.request.urlopen")
    def test_compare_needs_a_second_brand_or_query(self, mock_urlopen):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.compare_mentions(query_a="best CRM", brand_a="HubSpot")
        self.assertEqual(result["error"], "invalid_argument")
        self.assertIn("brand_b", result["detail"])
        mock_urlopen.assert_not_called()

    def test_watch_requires_long_secret(self):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.watch_brand(
                query="q", brand="b", webhook_url="https://x.com/h", webhook_secret="short"
            )
        self.assertEqual(result["error"], "invalid_argument")
        self.assertIn("16 characters", result["detail"])


class TestEndpoints(unittest.TestCase):
    @patch("handler.urllib.request.urlopen")
    def test_check_posts_to_v1_check(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.check_mentions(query="best CRM", brand="HubSpot", mode="all_live")
        self.assertEqual(_req(mock_urlopen).full_url, "https://api.mentionsapi.com/v1/check")
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["mode"], "all_live")
        self.assertNotIn("providers", body)

    @patch("handler.urllib.request.urlopen")
    def test_discover_posts_to_v1_discover(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.discover_queries(brand="Linear")
        self.assertEqual(_req(mock_urlopen).full_url, "https://api.mentionsapi.com/v1/discover")
        self.assertEqual(_sent_body(mock_urlopen)["count"], 50)

    @patch("handler.urllib.request.urlopen")
    def test_compare_posts_to_v1_compare(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.compare_mentions(query_a="best CRM", brand_a="HubSpot", brand_b="Salesforce")
        self.assertEqual(_req(mock_urlopen).full_url, "https://api.mentionsapi.com/v1/compare")
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["brand_a"], "HubSpot")
        self.assertEqual(body["brand_b"], "Salesforce")
        # The API needs both sides: two brands are compared on the same query.
        self.assertEqual(body["query_a"], "best CRM")
        self.assertEqual(body["query_b"], "best CRM")
        self.assertNotIn("mode", body)

    @patch("handler.urllib.request.urlopen")
    def test_compare_two_queries_keeps_one_brand(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.compare_mentions(
                query_a="best CRM", brand_a="HubSpot", query_b="best CRM for startups", mode="quick"
            )
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["query_a"], "best CRM")
        self.assertEqual(body["query_b"], "best CRM for startups")
        self.assertEqual(body["brand_a"], "HubSpot")
        self.assertEqual(body["brand_b"], "HubSpot")
        self.assertNotIn("mode", body)

    @patch("handler.urllib.request.urlopen")
    def test_watch_posts_to_v1_watch(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.watch_brand(
                query="best CRM",
                brand="HubSpot",
                webhook_url="https://example.com/hook",
                webhook_secret="0123456789abcdef0123",
                interval="hourly",
            )
        self.assertEqual(_req(mock_urlopen).full_url, "https://api.mentionsapi.com/v1/watch")
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["interval"], "hourly")
        self.assertEqual(body["webhook_url"], "https://example.com/hook")

    @patch("handler.urllib.request.urlopen")
    def test_authorization_header_is_set(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_secret"}):
            handler.check_mentions(query="q", brand="b")
        req = _req(mock_urlopen)
        self.assertEqual(req.headers["Authorization"], "Bearer lvk_secret")
        self.assertIn("ai-search-skills", req.headers["User-agent"])


class TestHttpErrors(unittest.TestCase):
    @patch("handler.urllib.request.urlopen")
    def test_501_maps_to_mode_roadmap(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.mentionsapi.com/v1/check", 501, "Not Implemented", None, None
        )
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.check_mentions(query="q", brand="b", mode="deep")
        self.assertEqual(result["error"], "mode_roadmap")
        self.assertIn("quick", result["detail"])

    @patch("handler.urllib.request.urlopen")
    def test_429_maps_to_rate_limit(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.mentionsapi.com/v1/check", 429, "Too Many Requests", None, None
        )
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.check_mentions(query="q", brand="b")
        self.assertEqual(result["error"], "rate_limit_exceeded")


class TestSlowChecks(Offline):
    def test_a_running_check_is_collected_not_bought_again(self):
        result = self.call(
            handler.check_mentions, [_ok(RUNNING), _ok(RUNNING), _ok(DONE)], query="q", brand="b", runs=3
        )
        self.assertEqual(result, DONE)
        self.assertEqual(self.methods, ["POST", "GET", "GET"])
        self.assertIn("/v1/check/chk_1?wait=", self.requests[1].full_url)
        self.assertIn("respond-async", self.requests[0].headers["Prefer"])

    def test_out_of_time_returns_the_check_id(self):
        result = self.call(
            handler.check_mentions, [_ok(RUNNING)] * 50, query="q", brand="b", runs=7, wait_seconds=30
        )
        self.assertEqual((result["status"], result["check_id"]), ("running", "chk_1"))
        self.assertIn("get_check_result", result["next_step"])
        self.assertEqual(self.methods.count("POST"), 1)
        self.assertLessEqual(self.clock.now, 30)

    def test_get_check_result_never_posts(self):
        self.assertEqual(self.call(handler.get_check_result, [_ok(DONE)], "chk_1"), DONE)
        self.assertEqual(self.methods, ["GET"])

    def test_collecting_survives_network_errors_and_rate_limits(self):
        answers = [urllib.error.URLError("down"), _http(429, {"error": "rate_limited"}), _ok(DONE)]
        self.assertEqual(self.call(handler.get_check_result, answers, "chk_1"), DONE)

    def test_a_check_that_failed_on_the_rate_limit_is_not_reported_as_running(self):
        failed = _http(429, {"error": {"code": "rate_limited"}, "check_id": "chk_1"})
        result = self.call(handler.get_check_result, [failed], "chk_1")
        self.assertEqual(result["error"], "rate_limit_exceeded")
        self.assertNotIn("next_step", result)

    def test_new_fields_are_sent(self):
        self.call(
            handler.check_mentions, [_ok(DONE)], query="q", brand="b", domain="b.com", include=["sentiment"]
        )
        self.assertEqual(self.body()["domain"], "b.com")
        self.assertEqual(self.body()["include"], ["sentiment"])
        self.assertNotIn("city", self.body())


class TestSafeRetries(Offline):
    def test_a_resend_reuses_the_idempotency_key(self):
        busy = _http(409, {"error": "idempotency_in_progress"}, {"Retry-After": "3"})
        result = self.call(handler.check_mentions, [TimeoutError("timed out"), busy, _ok(DONE)], query="q", brand="b")
        self.assertEqual(result, DONE)
        self.assertEqual(len({r.headers["Idempotency-key"] for r in self.requests}), 1)

    def test_http_errors_are_not_resent(self):
        result = self.call(handler.check_mentions, [_http(500, {"error": "x"})], query="q", brand="b")
        self.assertEqual(result["error"], "HTTP 500")
        self.assertEqual(len(self.requests), 1)

    def test_feature_disabled_is_not_called_a_roadmap_mode(self):
        for body in ({"error": "feature_disabled"}, {"error": {"code": "feature_disabled"}}):
            result = self.call(handler.check_mentions, [_http(501, body)], query="q", brand="b")
            self.assertEqual(result["error"], "feature_disabled")


class TestMoreEndpoints(Offline):
    def test_free_reads(self):
        cases = [
            (handler.get_balance, {}, "/v1/balance"),
            (handler.list_watches, {}, "/v1/watch?limit=20"),
            (handler.watch_runs, {"watch_id": "w1"}, "/v1/watch/w1/runs?limit=20"),
            (
                handler.check_history,
                {"brand": "A&B", "query": "best crm", "date_from": "2026-12-01"},
                "/v1/history?brand=A%26B&query=best+crm&from=2026-12-01&limit=20",
            ),
        ]
        for fn, kwargs, path in cases:
            self.call(fn, [_ok({})], **kwargs)
            self.assertEqual(self.requests[0].full_url, "https://api.mentionsapi.com" + path)
            self.assertEqual(self.methods, ["GET"])
            self.assertIsNone(self.requests[0].data)

    def test_update_watch(self):
        self.call(handler.update_watch, [_ok({})], "w1", status="paused")
        self.assertEqual(self.methods, ["PATCH"])
        self.assertEqual(self.body(), {"status": "paused"})
        self.assertEqual(self.call(handler.update_watch, [], "w1")["error"], "invalid_argument")

    def test_watch_is_never_created_twice(self):
        result = self.call(
            handler.watch_brand,
            [urllib.error.URLError("down")],
            query="q",
            brand="b",
            webhook_url="https://example.com/hook",
            webhook_secret="0123456789abcdef",
            region="gb",
            webhook_on="every_run",
        )
        self.assertEqual(result["error"], "network")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.body()["region"], "gb")
        self.assertEqual(self.body()["webhook_on"], "every_run")

    def test_share_of_voice(self):
        self.call(handler.share_of_voice, [_ok({})], ["HubSpot", "Salesforce"])
        self.assertTrue(self.requests[0].full_url.endswith("/v1/share-of-voice"))
        self.assertEqual(self.body()["brands"], ["HubSpot", "Salesforce"])
        for bad in ([], ["a"] * 6, "HubSpot"):
            self.assertEqual(self.call(handler.share_of_voice, [], bad)["error"], "invalid_argument")

    def test_visibility(self):
        self.call(handler.visibility, [_ok({})], "top-pages", brand="crm", links="cited")
        self.assertTrue(self.requests[0].full_url.endswith("/v1/visibility/top-pages"))
        self.assertEqual(self.body(), {"brand": "crm", "region": "us", "links": "cited"})

    def test_visibility_rejects_bad_input_before_any_charge(self):
        bad = [
            ("nope", {"brand": "crm"}),
            ("history", {}),
            ("history", {"brand": "crm", "targets": [{"type": "keyword", "value": "crm"}]}),
            ("history", {"brand": "crm", "window": "30d"}),
            ("trend", {"brand": "crm"}),
        ]
        for report, kwargs in bad:
            result = self.call(handler.visibility, [], report, **kwargs)
            self.assertEqual(result["error"], "invalid_argument", (report, kwargs))
            self.assertEqual(self.requests, [])


class TestSharedCore(unittest.TestCase):
    def test_the_three_handlers_carry_the_same_core(self):
        skills = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
        cores = set()
        for name in ("mentions-full", "mentions-check", "mentions-discover"):
            with open(os.path.join(skills, name, "handler.py"), encoding="utf-8") as f:
                cores.add(f.read().split("# --- core")[1].split("# --- end core")[0])
        self.assertEqual(len(cores), 1)


if __name__ == "__main__":
    unittest.main()
