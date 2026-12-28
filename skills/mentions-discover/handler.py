"""
mentions-discover skill handler — query discovery for AI-visibility tracking
via the MentionsAPI REST API.

Pure standard library. Bearer token in MENTIONSAPI_KEY.
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

# --- core: identical in every mentions-* handler (tests/test_handler.py in mentions-full checks it) ---

API_BASE = "https://api.mentionsapi.com"  # hardcoded: the API key is never sent to any other host
USER_AGENT = "ai-search-skills/1.3.0 (+https://github.com/mentionsapi/ai-search-skills)"
TIMEOUT_SECONDS = 180

SIGNUP_URL = "https://mentionsapi.com/signup"
KEYS_URL = "https://mentionsapi.com/app/keys"
BILLING_URL = "https://mentionsapi.com/app/billing"

SHIPPABLE_MODES = (
    "quick",
    "perplexity_live",
    "chatgpt_live",
    "gemini_live",
    "ai_overview",
    "ai_mode",
    "bing_copilot",
    "grok_live",
    "all_live",
)


def _key():
    k = os.environ.get("MENTIONSAPI_KEY", "").strip()
    if not k:
        raise RuntimeError(
            "MENTIONSAPI_KEY environment variable is not set. "
            "Sign up free (300 credits, no card) at " + SIGNUP_URL + ", "
            "mint a key at " + KEYS_URL + ", then export MENTIONSAPI_KEY=lvk_live_..."
        )
    return k


def _json_object(text):
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _error_code(body):
    """The API's own error code, from {"error": "code"} or {"error": {"code": "code"}}."""
    err = body.get("error")
    if isinstance(err, dict):
        err = err.get("code")
    return err if isinstance(err, str) else ""


def _retry_after(headers, default=5):
    try:
        return max(1, min(int(headers.get("Retry-After")), 30))
    except (AttributeError, TypeError, ValueError):
        return default


def _http_error(e):
    try:
        text = e.read().decode("utf-8")
    except Exception:
        text = ""
    detail = text[:1000]
    body = _json_object(text)
    if e.code == 401:
        return {
            "error": "auth_invalid",
            "detail": "MENTIONSAPI_KEY was rejected. Rotate it at " + KEYS_URL + ".",
            "rotate_url": KEYS_URL,
            "http_status": 401,
        }
    if e.code == 402:
        return {
            "error": "insufficient_balance",
            "detail": "Out of MentionsAPI credits. Subscribe or top up at " + BILLING_URL + ".",
            "top_up_url": BILLING_URL,
            "http_status": 402,
            "body": detail,
        }
    if e.code == 409 and _error_code(body) == "idempotency_in_progress":
        return {
            "error": "in_progress",
            "detail": "The first request is still running. Nothing extra was charged.",
            "http_status": 409,
            "retry_after_seconds": _retry_after(e.headers),
        }
    if e.code == 429:
        limited = {
            "error": "rate_limit_exceeded",
            "detail": "Hit the per-mode rate limit. Back off and retry.",
            "http_status": 429,
            "retry_after_seconds": _retry_after(e.headers),
        }
        if body.get("check_id"):  # a background check ended on the limit, not this request
            limited["check_id"] = body["check_id"]
        return limited
    if e.code == 501 and _error_code(body) == "feature_disabled":
        return {
            "error": "feature_disabled",
            "detail": "This feature is switched off right now. Nothing was charged.",
            "http_status": 501,
            "body": detail,
        }
    if e.code == 501:
        return {
            "error": "mode_roadmap",
            "detail": (
                "That mode is on the roadmap. Available today: "
                + ", ".join(SHIPPABLE_MODES)
                + "."
            ),
            "http_status": 501,
        }
    return {"error": "HTTP " + str(e.code), "detail": detail, "http_status": e.code}


def _request(method, path, payload=None, params=None, headers=None, timeout=TIMEOUT_SECONDS):
    try:
        query = {k: v for k, v in (params or {}).items() if v is not None}
        url = API_BASE + path + ("?" + urllib.parse.urlencode(query) if query else "")
        body = None
        all_headers = {
            "Authorization": "Bearer " + _key(),
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        if payload is not None:
            body = json.dumps({k: v for k, v in payload.items() if v is not None}).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        req = urllib.request.Request(url, data=body, method=method, headers=all_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        return _http_error(e)
    except (OSError, http.client.HTTPException) as e:  # URLError and timeouts are OSErrors
        return {"error": "network", "detail": str(getattr(e, "reason", "") or e)}
    except RuntimeError as e:
        return {"error": "auth_required", "detail": str(e), "signup_url": SIGNUP_URL}
    except Exception as e:
        return {"error": "unexpected", "detail": str(e)}


def _post(path, payload, headers=None):
    """POST a paid call. One Idempotency-Key covers every resend, so it is billed at most once."""
    all_headers = {"Idempotency-Key": str(uuid.uuid4())}
    all_headers.update(headers or {})
    result = _request("POST", path, payload, headers=all_headers)
    for _ in range(3):
        if result.get("error") == "network":
            pause = 2
        elif result.get("error") == "in_progress":
            pause = result["retry_after_seconds"]
        else:
            break
        time.sleep(pause)
        result = _request("POST", path, payload, headers=all_headers)
    return result


# --- end core ---


def discover_queries(brand, industry=None, count=50):
    """
    Suggest queries worth tracking for `brand`'s AI visibility.

    brand:    brand to generate tracking queries for (e.g. "Linear")
    industry: optional context to sharpen suggestions (e.g. "project management")
    count:    how many queries to return, 1-100 (default 50)

    Returns the API response dict (candidate queries with intents),
    or {"error": "...", "detail": "..."} on failure.
    """
    if not brand:
        return {"error": "invalid_argument", "detail": "brand is required."}
    return _post("/v1/discover", {"brand": brand, "industry": industry, "count": count})
