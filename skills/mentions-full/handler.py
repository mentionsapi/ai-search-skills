"""
mentions-full skill handler — complete AI brand-visibility toolkit over the MentionsAPI REST API.

Checks:   check_mentions, get_check_result, check_history
Research: discover_queries, compare_mentions, share_of_voice, visibility
Watches:  watch_brand, list_watches, watch_runs, update_watch
Account:  get_balance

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


def discover_queries(brand, industry=None, count=50):
    """
    Suggest queries worth tracking for `brand`'s AI visibility (informational,
    commercial, comparison intents). count: 1-100 (default 50).
    """
    if not brand:
        return {"error": "invalid_argument", "detail": "brand is required."}
    return _post("/v1/discover", {"brand": brand, "industry": industry, "count": count})


def compare_mentions(query_a, brand_a, query_b=None, brand_b=None, mode=None):
    """
    Compute the delta between two brands (same query) or two queries (same brand).

    Give brand_b for competitor analysis, or query_b to compare two phrasings.
    The API wants both sides spelled out, so the side you leave out is sent as a
    copy of side A. `mode` is ignored (a comparison has no modes); it stays in the
    signature so older calls that pass it keep working.
    """
    if not query_a or not brand_a:
        return {"error": "invalid_argument", "detail": "query_a and brand_a are required."}
    if not query_b and not brand_b:
        return {
            "error": "invalid_argument",
            "detail": "Give brand_b (two brands on one query) or query_b (one brand on two queries).",
        }
    return _post(
        "/v1/compare",
        {
            "query_a": query_a,
            "query_b": query_b or query_a,
            "brand_a": brand_a,
            "brand_b": brand_b or brand_a,
        },
    )


def watch_brand(
    query,
    brand,
    webhook_url,
    webhook_secret,
    mode="quick",
    interval="daily",
    trigger_on=None,
    region=None,
    domain=None,
    webhook_on=None,
):
    """
    Create a persistent monitor that webhooks you when mentions/rank/citations change.

    webhook_url:    your HTTPS endpoint to receive change events
    webhook_secret: shared secret for HMAC signature verification (>= 16 chars)
    interval:       "hourly" | "daily" | "weekly" (default "daily")
    trigger_on:     subset of ["mention_added","mention_removed","rank_changed","citation_changed",
                    "sentiment_changed","domain_cited_changed"] (default: the first four)
    region:         two-letter country code each run asks from (default "us")
    domain:         your website: each run also records whether it was cited
    webhook_on:     "change" (default) | "every_run"
    Billed per scheduled run (see https://mentionsapi.com/pricing).
    """
    if not query or not brand:
        return {"error": "invalid_argument", "detail": "query and brand are required."}
    if not webhook_url or not webhook_secret:
        return {
            "error": "invalid_argument",
            "detail": "webhook_url and webhook_secret are required.",
        }
    if len(webhook_secret) < 16:
        return {
            "error": "invalid_argument",
            "detail": "webhook_secret must be at least 16 characters.",
        }
    # Not _post: creating a watch takes no Idempotency-Key, so a resend could create a second one.
    return _request(
        "POST",
        "/v1/watch",
        {
            "query": query,
            "brand": brand,
            "mode": mode,
            "interval": interval,
            "webhook_url": webhook_url,
            "webhook_secret": webhook_secret,
            "trigger_on": trigger_on,
            "region": region,
            "domain": domain,
            "webhook_on": webhook_on,
        },
    )


def get_balance():
    """Credits left on the account. Free."""
    return _request("GET", "/v1/balance")


def check_history(brand, query, date_from=None, date_to=None, limit=20, cursor=None):
    """
    Every past check and watch run of one question about one brand, newest first. Free.

    brand and query must match what was checked (case is ignored). Dates are YYYY-MM-DD;
    date_to is not included. limit: 1-50. Pass next_cursor as `cursor` for the next page.
    """
    if not brand or not query:
        return {"error": "invalid_argument", "detail": "Both brand and query are required."}
    return _request(
        "GET",
        "/v1/history",
        params={
            "brand": brand,
            "query": query,
            "from": date_from,
            "to": date_to,
            "limit": limit,
            "cursor": cursor,
        },
    )


def share_of_voice(brands, region="us", window="30d"):
    """
    How often ChatGPT and Google AI Overviews mention each of 1-5 brands, and each one's share of
    the mentions counted for these brands (not of the whole market). 350 credits. Beta.

    Reads a dataset of collected English-language answers, not a live run. window: "30d" | "90d".
    """
    if not isinstance(brands, (list, tuple)) or not 1 <= len(brands) <= 5:
        return {"error": "invalid_argument", "detail": "brands must be a list of 1 to 5 names."}
    return _post("/v1/share-of-voice", {"brands": list(brands), "region": region, "window": window})


# Report -> the optional fields it takes besides brand/targets, platform and region.
VISIBILITY_REPORTS = {
    "history": ("date_from", "date_to"),
    "trend": ("date_from", "date_to", "interval"),
    "top-brands": ("window", "limit"),
    "top-categories": ("window", "limit"),
    "top-pages": ("window", "limit", "links"),
    "top-domains": ("window", "limit", "links"),
    "answers": ("window", "limit", "sort", "cursor"),
}


def visibility(report, brand=None, targets=None, platform=None, region="us", **options):
    """
    Reports over a dataset of real ChatGPT and Google AI Overview answers. The questions are the
    dataset's, not yours: use check_mentions for your own. 300 credits, `trend` 350.

    report:   a key of VISIBILITY_REPORTS
    brand:    a name, or a bare domain to match answers that cite it. Send brand or targets.
    targets:  1-10 dicts for keyword, domain or url targets (see the API docs)
    platform: "chatgpt" | "google" (default both)
    options:  date_from, date_to (YYYY-MM-DD, from 2025-08-01; `trend` needs both),
              interval ("day"|"week"|"month"|"year"), window ("30d"|"90d"), limit,
              links ("cited"|"retrieved"), sort ("ai_search_volume"|"last_seen"), cursor
    """
    if report not in VISIBILITY_REPORTS:
        return {
            "error": "invalid_argument",
            "detail": "report must be one of: " + ", ".join(VISIBILITY_REPORTS) + ".",
        }
    if bool(brand) == bool(targets):
        return {"error": "invalid_argument", "detail": "Send exactly one of brand or targets."}
    unknown = sorted(set(options) - set(VISIBILITY_REPORTS[report]))
    if unknown:
        return {
            "error": "invalid_argument",
            "detail": report + " does not take: " + ", ".join(unknown) + ".",
        }
    if report == "trend" and not (options.get("date_from") and options.get("date_to")):
        return {"error": "invalid_argument", "detail": "trend needs date_from and date_to."}
    payload = {"brand": brand, "targets": targets, "platform": platform, "region": region}
    payload.update(options)
    return _post("/v1/visibility/" + report, payload)


def list_watches(limit=20, cursor=None):
    """Your watches. Free."""
    return _request("GET", "/v1/watch", params={"limit": limit, "cursor": cursor})


def watch_runs(watch_id, limit=20, cursor=None):
    """What each run of a watch found and what changed, newest first. Free. limit: 1-50."""
    if not watch_id:
        return {"error": "invalid_argument", "detail": "watch_id is required."}
    path = "/v1/watch/" + urllib.parse.quote(str(watch_id), safe="") + "/runs"
    return _request("GET", path, params={"limit": limit, "cursor": cursor})


def update_watch(watch_id, status=None, webhook_on=None):
    """Pause or resume a watch, or change when it calls the webhook. The update is free."""
    if not watch_id or not (status or webhook_on):
        return {
            "error": "invalid_argument",
            "detail": "watch_id is required, with status, webhook_on or both.",
        }
    path = "/v1/watch/" + urllib.parse.quote(str(watch_id), safe="")
    return _request("PATCH", path, {"status": status, "webhook_on": webhook_on})
