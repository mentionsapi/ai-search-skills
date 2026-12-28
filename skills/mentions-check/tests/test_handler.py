"""Smoke tests for the mentions-check handler. No network — urlopen is mocked."""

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


def _sent_body(mock_urlopen):
    req = mock_urlopen.call_args[0][0]
    return json.loads(req.data.decode("utf-8"))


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
            result = handler.check_mentions(query="best CRM", brand="HubSpot")
        self.assertEqual(result["error"], "auth_required")
        self.assertIn("MENTIONSAPI_KEY", result["detail"])
        self.assertIn("mentionsapi.com/signup", result["detail"])


class TestInputValidation(unittest.TestCase):
    def test_missing_brand_returns_error(self):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.check_mentions(query="best CRM", brand="")
        self.assertEqual(result["error"], "invalid_argument")

    def test_missing_query_returns_error(self):
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.check_mentions(query="", brand="HubSpot")
        self.assertEqual(result["error"], "invalid_argument")


class TestEndpoint(unittest.TestCase):
    @patch("handler.urllib.request.urlopen")
    def test_check_posts_to_v1_check(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b'{"id": "chk_1", "providers": {}}')
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.check_mentions(query="best CRM", brand="HubSpot", mode="perplexity_live")
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.full_url, "https://api.mentionsapi.com/v1/check")
        self.assertEqual(req.get_method(), "POST")
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["query"], "best CRM")
        self.assertEqual(body["brand"], "HubSpot")
        self.assertEqual(body["mode"], "perplexity_live")

    @patch("handler.urllib.request.urlopen")
    def test_none_params_filtered_from_body(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.check_mentions(query="best CRM", brand="HubSpot")
        body = _sent_body(mock_urlopen)
        self.assertNotIn("providers", body)
        self.assertNotIn("runs", body)
        self.assertNotIn("region", body)
        self.assertEqual(body["mode"], "quick")

    @patch("handler.urllib.request.urlopen")
    def test_providers_array_passes_through(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            handler.check_mentions(query="q", brand="b", providers=["chatgpt", "perplexity"])
        body = _sent_body(mock_urlopen)
        self.assertEqual(body["providers"], ["chatgpt", "perplexity"])

    @patch("handler.urllib.request.urlopen")
    def test_authorization_header_is_set(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(b"{}")
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_secret"}):
            handler.check_mentions(query="q", brand="b")
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.headers["Authorization"], "Bearer lvk_secret")
        self.assertIn("ai-search-skills", req.headers["User-agent"])


class TestHttpErrors(unittest.TestCase):
    @patch("handler.urllib.request.urlopen")
    def test_402_maps_to_insufficient_balance(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.mentionsapi.com/v1/check", 402, "Payment Required", None, None
        )
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_test"}):
            result = handler.check_mentions(query="q", brand="b")
        self.assertEqual(result["error"], "insufficient_balance")
        self.assertIn("billing", result["top_up_url"])

    @patch("handler.urllib.request.urlopen")
    def test_401_maps_to_auth_invalid(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            "https://api.mentionsapi.com/v1/check", 401, "Unauthorized", None, None
        )
        with patch.dict(os.environ, {"MENTIONSAPI_KEY": "lvk_bad"}):
            result = handler.check_mentions(query="q", brand="b")
        self.assertEqual(result["error"], "auth_invalid")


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


if __name__ == "__main__":
    unittest.main()
