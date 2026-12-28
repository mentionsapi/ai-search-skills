"""
mentions-check skill handler — AI brand-visibility checks via the MentionsAPI REST API.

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


def _is_running(result):
    return result.get("status") == "running" and bool(result.get("check_id"))


def get_check_result(check_id, wait_seconds=50):
    """
    Collect a check that was still running. Free: the check was billed once, when it started.

    Returns the finished result, or {"status": "running", "check_id": ...} if it needs longer.
    """
    if not check_id:
        return {"error": "invalid_argument", "detail": "check_id is required."}
    path = "/v1/check/" + urllib.parse.quote(str(check_id), safe="")
    running = {"status": "running", "check_id": check_id}
    deadline = time.monotonic() + max(0, wait_seconds)
    while True:
        left = max(0, int(deadline - time.monotonic()))
        asked_at = time.monotonic()
        result = _request("GET", path, params={"wait": min(50, left)}, timeout=75)
        if _is_running(result):
            running = result
            pause = 0 if time.monotonic() - asked_at > 2 else 5
        elif result.get("error") in ("network", "rate_limit_exceeded") and not result.get("check_id"):
            pause = result.get("retry_after_seconds", 5)  # the request failed, not the check
        else:
            return result
        if time.monotonic() + pause >= deadline:
            running["next_step"] = (
                "Still running and already paid for. Call get_check_result with this check_id (free). "
                "Do not run check_mentions again: that starts and bills a new check."
            )
            return running
        time.sleep(pause)


def check_mentions(
    query,
    brand,
    mode="quick",
    providers=None,
    runs=None,
    region=None,
    domain=None,
    include=None,
    city=None,
    models=None,
    wait_seconds=90,
):
    """
    Check whether `brand` is mentioned across AI search surfaces for `query`.

    query:        natural-language question to test (e.g. "best CRM for startups")
    brand:        brand name to look for (e.g. "HubSpot")
    mode:         one of SHIPPABLE_MODES (default "quick")
    providers:    subset of ["chatgpt","claude","gemini","perplexity"] (mode:quick only)
    runs:         ask 1-7 times to measure volatility (each run costs the price of the mode)
    region:       two-letter country code (e.g. "us", "gb")
    domain:       your website (e.g. "example.com"): adds cited and cited_urls per engine
    include:      any of "raw" (full answer), "sentiment" (tone, and every brand named),
                  "branding" (logo and site name of cited pages). No extra charge.
    city:         localise ChatGPT and Claude to a city (mode:quick only)
    models:       {"chatgpt": "...", ...} to ask an exact model (mode:quick only)
    wait_seconds: how long to wait here for a slow check (default 90)

    Returns the API response dict, or {"error": "...", "detail": "..."} on failure. A check that
    needs longer returns {"status": "running", "check_id": ...}: pass the id to get_check_result.
    """
    if not query or not brand:
        return {"error": "invalid_argument", "detail": "Both query and brand are required."}
    started = time.monotonic()
    result = _post(
        "/v1/check",
        {
            "query": query,
            "brand": brand,
            "mode": mode,
            "providers": providers,
            "runs": runs,
            "region": region,
            "domain": domain,
            "include": include,
            "city": city,
            "models": models,
        },
        headers={"Prefer": "respond-async, wait=" + str(max(0, min(50, int(wait_seconds))))},
    )
    if _is_running(result):
        return get_check_result(result["check_id"], wait_seconds - (time.monotonic() - started))
    return result
